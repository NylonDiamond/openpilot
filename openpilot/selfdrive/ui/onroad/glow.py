"""Two soft glows on the driving screen: one inside the border while openpilot is engaged, and one on
the lane next to the car while the blind spot monitor sees something there.

The comma draws all of this on one processor core, with most of each frame already spoken for. So the border
glow is worked out once and pasted from then on, and the lane glow is a few flat strips. Shading them with
triangles looks the same and took 40 ms of a 50 ms frame.
"""

import numpy as np
import raylib_nb as rl

from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.ui.onroad.car_indicators import COLORS as INDICATOR_COLORS, MIN_VISIBLE_ALPHA
from openpilot.selfdrive.ui.ui_state import UIStatus, ui_state
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.polygon import Gradient, draw_polygon

# the border's own green is too dark to look lit, so it brightens along with the glow
ENGAGED_COLOR = rl.Color(30, 215, 110, 255)
BORDER_ALPHA = 105
BORDER_DEPTH = 75  # px
BORDER_FALLOFF = 1.8
CORNER_GROWTH = 0.4  # the glow's corners get this much rounder per pixel inward

BLIND_SPOT_ALPHA = 190
BLIND_SPOT_FALLOFF = 1.3
BLIND_SPOT_WIDTH = 1.0  # m, outward from the lane line
BLIND_SPOT_STRIPS = 14
BLIND_SPOT_REACH = 0.55  # how far up the screen it fades out, about where the horizon is
NEAR, FAR = 2.5, 50.0  # m


def border_patches(width: int, height: int, radius: float) -> list[tuple[int, int, np.ndarray]]:
  """The border glow's strength, 0 to 255, as the four sides and four corners it is not blank in, with where each goes."""
  def strength(depth: np.ndarray) -> np.ndarray:
    return np.rint(255 * np.clip(1 - depth / BORDER_DEPTH, 0, 1) ** BORDER_FALLOFF).astype(np.uint8)

  # how deep into the glow each pixel of the top left corner is. the outline at a depth is the border's,
  # moved in by that much, with a corner that got rounder on the way
  size = int(np.ceil(radius + (1 + CORNER_GROWTH) * BORDER_DEPTH))
  x, y = np.meshgrid(np.arange(size) + 0.5, np.arange(size) + 0.5)
  grow = 1 + CORNER_GROWTH
  a = 2 * grow ** 2 - CORNER_GROWTH ** 2
  b = 2 * grow * (2 * radius - x - y) - 2 * CORNER_GROWTH * radius
  c = (radius - x) ** 2 + (radius - y) ** 2 - radius ** 2
  curve = (-b + np.sqrt(np.maximum(b ** 2 - 4 * a * c, 0))) / (2 * a)
  side = np.minimum(x, y)
  corner = strength(np.maximum(np.where(np.maximum(x, y) >= radius + grow * side, side, curve), 0))

  fade = strength(np.arange(BORDER_DEPTH) + 0.5)
  top = np.repeat(fade[:, None], width - 2 * size, axis=1)
  left = np.repeat(fade[None, :], height - 2 * size, axis=0)
  right_x, bottom_y = width - size, height - size
  patches = [
    (0, 0, corner), (right_x, 0, corner[:, ::-1]), (0, bottom_y, corner[::-1]), (right_x, bottom_y, corner[::-1, ::-1]),
    (size, 0, top), (size, height - BORDER_DEPTH, top[::-1]),
    (0, size, left), (width - BORDER_DEPTH, size, left[:, ::-1]),
  ]
  return [(px, py, np.ascontiguousarray(patch)) for px, py, patch in patches]


class BorderGlow:
  def __init__(self):
    self._level = FirstOrderFilter(0.0, 0.15, 1 / gui_app.target_fps)
    self._key: tuple[int, int, float] | None = None
    self._patches: list[tuple[int, int, np.ndarray]] = []

  def border_color(self, stock: rl.Color) -> rl.Color:
    if ui_state.status != UIStatus.ENGAGED:
      return stock
    t = self._level.x
    r, g, b = (round(a + (c - a) * t) for a, c in ((stock.r, ENGAGED_COLOR.r), (stock.g, ENGAGED_COLOR.g), (stock.b, ENGAGED_COLOR.b)))
    return rl.Color(r, g, b, stock.a)

  def draw(self, rect: rl.Rectangle, radius: float) -> None:
    # call once per frame, off too, so it fades rather than jumps
    level = self._level.update(float(ui_state.show_border_glow and ui_state.status == UIStatus.ENGAGED))
    if level < MIN_VISIBLE_ALPHA:
      return
    key = (int(rect.width), int(rect.height), radius)
    if key != self._key:
      self._key, self._patches = key, border_patches(*key)
    self._paste(rect, rl.Color(ENGAGED_COLOR.r, ENGAGED_COLOR.g, ENGAGED_COLOR.b, round(BORDER_ALPHA * level)))

  def _paste(self, rect: rl.Rectangle, color: rl.Color) -> None:
    rl.cpu.target_raylib()
    for x, y, patch in self._patches:
      h, w = patch.shape
      rl.cpu.blit(patch, w, h, w, True, rl.Rectangle(0, 0, w, h), rl.Rectangle(rect.x + x, rect.y + y, w, h), rl.Vector2(0, 0), 0.0, color, False)


def lane_strips(line: np.ndarray, side: int, transform: np.ndarray) -> list[np.ndarray]:
  """The road beside a lane line as strips on the screen, from the line outward. `side` is -1 for left, 1 for right."""
  x = np.geomspace(NEAR, min(FAR, float(line[-1, 0])), 16)
  y, z = np.interp(x, line[:, 0], line[:, 1]), np.interp(x, line[:, 0], line[:, 2])
  across = y + side * np.linspace(0, BLIND_SPOT_WIDTH, BLIND_SPOT_STRIPS + 1)[:, None]
  road = np.stack([np.broadcast_to(x, across.shape), across, np.broadcast_to(z, across.shape)], axis=-1)
  projected = road @ transform.T
  points = (projected[..., :2] / np.maximum(projected[..., 2:], 1e-3)).astype(np.float32)
  return [np.concatenate([points[i], points[i + 1][::-1]]) for i in range(BLIND_SPOT_STRIPS)]


class BlindSpotGlow:
  def __init__(self):
    self._left = FirstOrderFilter(0.0, 0.10, 1 / gui_app.target_fps)
    self._right = FirstOrderFilter(0.0, 0.10, 1 / gui_app.target_fps)

  def draw(self, rect: rl.Rectangle, left_line: np.ndarray, right_line: np.ndarray, transform: np.ndarray) -> None:
    """The lines are the ones on either side of the car, in the road's coordinates."""
    car_state = ui_state.sm['carState']
    on = ui_state.show_blind_spot_glow
    c = INDICATOR_COLORS.BSM
    for level, seen, line, side in ((self._left, car_state.leftBlindspot, left_line, -1),
                                    (self._right, car_state.rightBlindspot, right_line, 1)):
      alpha = level.update(float(on and seen))
      if alpha < MIN_VISIBLE_ALPHA or len(line) == 0 or line[-1, 0] <= NEAR:
        continue
      for i, strip in enumerate(lane_strips(line, side, transform)):
        strength = BLIND_SPOT_ALPHA * alpha * (1 - i / BLIND_SPOT_STRIPS) ** BLIND_SPOT_FALLOFF
        draw_polygon(rect, strip, gradient=Gradient(start=(0.0, 1.0), end=(0.0, 0.0), stops=[0.0, BLIND_SPOT_REACH],
                                                    colors=[rl.Color(c.r, c.g, c.b, round(strength)), rl.Color(c.r, c.g, c.b, 0)]))
