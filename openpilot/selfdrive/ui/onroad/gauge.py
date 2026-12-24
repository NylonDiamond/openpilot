"""The speed gauge: your speed, the speed limit and the cruise speed together at the top left.

The rear view mirror hides the top right of the screen from the driver's seat, and the usual layout
spreads these three across the top. With the gauge on, the driver icon goes to the top right instead,
smaller, and the few other things that lived around the old speed line up beside or under the gauge.

The dial is one small picture, pasted once per frame. When the speed moves, only the bit of the ring it
moved across is worked out again. Raylib's own circles and rings are triangles underneath, which have rough
edges and take the comma's one drawing core several times as long.
"""

import time
from collections.abc import Callable, Sequence

import numpy as np
import raylib_nb as rl

from openpilot.common.constants import CV
from openpilot.selfdrive.ui.onroad.driver_state import DriverStateRenderer
from openpilot.selfdrive.ui.onroad.hud_renderer import HudRenderer
from openpilot.selfdrive.ui.onroad.speed_limit_sign import OverLimit, current_limit
from openpilot.selfdrive.ui.ui_state import UIStatus, ui_state
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.text_measure import measure_text_cached

# px from the top left of the road view
CENTER_X = 218
CENTER_Y = 218
DISC_RADIUS = 176
RING_RADIUS = 164
RING_WIDTH = 15
# the ring is open at the bottom. degrees, clockwise from the right
RING_START = 135.0
RING_END = 405.0
MARK_INNER = RING_RADIUS - 24  # the limit's mark sticks out of the ring on both sides
MARK_OUTER = RING_RADIUS + 5
MARK_WIDTH = 7.0
TOP_SPEED_MPH = 90
TOP_SPEED_KPH = 140

SIGN_X = CENTER_X + RING_RADIUS + 34
SIGN_Y = CENTER_Y - 72
SIGN_WIDTH = 118
SIGN_HEIGHT = 144

# where the next thing right of the sign goes. it stays there with no limit to show, so nothing jumps
BESIDE_X = SIGN_X + SIGN_WIDTH + 26
# and the next thing under the gauge
BELOW_Y = CENTER_Y + DISC_RADIUS + 16

DRIVER_INSET_X = 104  # from the right, in line with the buttons at the bottom
DRIVER_Y = 104
DRIVER_SCALE = 0.62

DISC_COLOR = rl.Color(12, 14, 18, 150)
TRACK_COLOR = rl.Color(255, 255, 255, 46)
ENGAGED_COLOR = rl.Color(38, 222, 118, 255)
IDLE_COLOR = rl.Color(235, 235, 235, 255)
OVER_COLOR = rl.Color(255, 84, 70, 255)
WHITE = rl.Color(255, 255, 255, 255)
UNIT_COLOR = rl.Color(255, 255, 255, 165)
CRUISE_COLOR = rl.Color(110, 232, 160, 255)
CRUISE_IDLE_COLOR = rl.Color(185, 187, 190, 255)
SIGN_COLOR = rl.Color(248, 248, 248, 255)
SIGN_OVER_COLOR = rl.Color(214, 40, 44, 255)
SIGN_INK = rl.Color(18, 18, 20, 255)

MASK_SAMPLES = 4  # each way, per pixel


type RingPart = tuple[float, float, rl.Color]  # from and to where on the ring, in degrees, and its color


class Dial:
  """The gauge without its numbers, as an RGBA picture. The colors are multiplied by their alpha, as blit expects."""

  def __init__(self):
    self.size = 2 * DISC_RADIUS + 2
    offset = np.arange(self.size) + 0.5 - self.size / 2
    x, y = np.meshgrid(offset, offset)
    radius = np.hypot(x, y)
    disc = np.array([DISC_COLOR.r, DISC_COLOR.g, DISC_COLOR.b, 255], np.float32) * (DISC_COLOR.a / 255)
    self.image = np.rint(disc * np.clip(DISC_RADIUS + 0.5 - radius, 0, 1)[..., None]).astype(np.uint8)

    # the pixels the ring and the mark can touch, in order along the ring, and how much of each the ring covers
    pixels = np.flatnonzero((radius > MARK_INNER - 1) & (radius < MARK_OUTER + 1))
    angle = (np.degrees(np.arctan2(y, x)).ravel()[pixels] - 90) % 360 + 90
    order = np.argsort(angle)
    self._pixels, self._angle = pixels[order], angle[order].astype(np.float32)
    radius = radius.ravel()[self._pixels].astype(np.float32)
    self._per_degree = np.radians(radius)  # px
    self._in_ring = self._between(radius, RING_RADIUS - RING_WIDTH, RING_RADIUS)
    self._in_mark = self._between(radius, MARK_INNER, MARK_OUTER)
    everything = slice(0, len(pixels))
    self._empty = self._paint(np.tile(disc, (len(pixels), 1)), everything, (RING_START, RING_END, TRACK_COLOR))
    self._write(everything, self._empty)
    self._drawn: tuple[list[float], tuple] | None = None

  @staticmethod
  def _between(value: np.ndarray, low: float, high: float) -> np.ndarray:
    """1 inside, 0 outside, and fading over the pixel in between."""
    return np.clip(np.minimum(value - low, high - value) + 0.5, 0, 1)

  def _paint(self, under: np.ndarray, where: slice, part: RingPart, mark: bool = False) -> np.ndarray:
    start, end, color = part
    angle = self._angle[where]
    along = np.clip(np.minimum(angle - start, end - angle) * self._per_degree[where] + 0.5, 0, 1)
    strength = (along * (self._in_mark if mark else self._in_ring)[where] * (color.a / 255))[:, None]
    return under * (1 - strength) + np.array([color.r, color.g, color.b, 255], np.float32) * strength

  def _write(self, where: slice, colors: np.ndarray) -> None:
    self.image.reshape(-1, 4)[self._pixels[where]] = np.rint(colors)

  def update(self, parts: list[RingPart], mark: float | None) -> None:
    """Fill the ring with these parts, and put the limit's mark at `mark` degrees."""
    ends = [end for _, end, _ in parts]
    look = (mark, *((color.r, color.g, color.b) for _, _, color in parts))
    where = slice(0, len(self._pixels))
    if self._drawn is not None and look == self._drawn[1]:
      moved = [angle for old, new in zip(self._drawn[0], ends, strict=True) if old != new for angle in (old, new)]
      if not moved:
        return
      where = slice(*np.searchsorted(self._angle, (min(moved) - 1, max(moved) + 1)))
    self._drawn = ends, look

    colors = self._empty[where]
    for part in parts:
      colors = self._paint(colors, where, part)
    if mark is not None:
      half = np.degrees(MARK_WIDTH / 2 / RING_RADIUS)
      colors = self._paint(colors, where, (mark - half, mark + half, WHITE), mark=True)
    self._write(where, colors)

  def draw(self, x: float, y: float) -> None:
    paste(self.image, x - self.size / 2, y - self.size / 2, WHITE)


def bake(width: int, height: int, inside: Callable[[np.ndarray, np.ndarray], np.ndarray]) -> np.ndarray:
  """How much of each pixel a shape covers, 0 to 255. `inside` says which of some points are in it, in pixels."""
  x, y = np.meshgrid((np.arange(width * MASK_SAMPLES) + 0.5) / MASK_SAMPLES, (np.arange(height * MASK_SAMPLES) + 0.5) / MASK_SAMPLES)
  covered = inside(x, y).reshape(height, MASK_SAMPLES, width, MASK_SAMPLES).mean(axis=(1, 3))
  return np.ascontiguousarray(np.rint(255 * covered).astype(np.uint8))


def rounded_box(x: np.ndarray, y: np.ndarray, width: float, height: float, inset: float, radius: float) -> np.ndarray:
  dx = np.abs(x - width / 2) - (width / 2 - inset - radius)
  dy = np.abs(y - height / 2) - (height / 2 - inset - radius)
  return np.hypot(np.maximum(dx, 0), np.maximum(dy, 0)) + np.minimum(np.maximum(dx, dy), 0) <= radius


def sign_masks() -> tuple[np.ndarray, np.ndarray]:
  """The speed limit sign's face, and the line around the inside of it."""
  w, h = SIGN_WIDTH, SIGN_HEIGHT
  return (bake(w, h, lambda x, y: rounded_box(x, y, w, h, 0, 16)),
          bake(w, h, lambda x, y: rounded_box(x, y, w, h, 7, 11) & ~rounded_box(x, y, w, h, 10, 8)))


def paste(image: np.ndarray, x: float, y: float, color: rl.Color) -> None:
  """An RGBA picture tinted with a color, or a mask filled with it."""
  h, w = image.shape[:2]
  rl.cpu.target_raylib()
  rl.cpu.blit(image, w, h, image.strides[0], image.ndim == 2, rl.Rectangle(0, 0, w, h),
              rl.Rectangle(round(x), round(y), w, h), rl.Vector2(0, 0), 0.0, color, False)


def speed_angle(speed: float) -> float:
  top = TOP_SPEED_KPH if ui_state.is_metric else TOP_SPEED_MPH
  return RING_START + (RING_END - RING_START) * min(max(speed / top, 0.0), 1.0)


def ring_parts(speed: float, limit: int | None, over: bool) -> list[RingPart]:
  now = speed_angle(speed)
  # red from the limit on, by the same rule that turns the sign red
  split = min(now, speed_angle(limit)) if over and limit is not None else now
  color = ENGAGED_COLOR if ui_state.status == UIStatus.ENGAGED else IDLE_COLOR
  return [part for part in ((RING_START, split, color), (split, now, OVER_COLOR)) if part[1] > part[0]]


class SpeedGauge(HudRenderer):
  """Takes the place of the usual speed and MAX box, and is those when the setting is off."""

  def __init__(self):
    super().__init__()
    self._over_limit = OverLimit()
    self._dial = Dial()
    self._sign_face, self._sign_line = sign_masks()

  def _render(self, rect: rl.Rectangle) -> None:
    if not ui_state.show_speed_gauge:
      super()._render(rect)
      return

    limit = current_limit()
    shown_limit = None if limit is None else round(limit[0] * (CV.MS_TO_KPH if ui_state.is_metric else CV.MS_TO_MPH))
    over = self._over_limit.update(round(self.speed), shown_limit, ui_state.speed_limit_warning, time.monotonic())

    x, y = rect.x + CENTER_X, rect.y + CENTER_Y
    self._dial.update(ring_parts(self.speed, shown_limit, over), None if shown_limit is None else speed_angle(shown_limit))
    self._dial.draw(x, y)
    self._draw_numbers(x, y)
    if shown_limit is not None:
      self._draw_sign(rect, shown_limit, over)

  def _draw_numbers(self, x: float, y: float) -> None:
    speed = str(round(self.speed))
    self._draw_text(self._font_bold, speed, 140 if len(speed) < 3 else 116, x, y - 34, WHITE)
    self._draw_text(self._font_medium, tr("km/h") if ui_state.is_metric else tr("mph"), 32, x, y + 42, UNIT_COLOR)
    if not self.is_cruise_set:
      return

    set_speed = str(round(self.set_speed))
    color = CRUISE_COLOR if ui_state.status == UIStatus.ENGAGED else CRUISE_IDLE_COLOR
    self._draw_text(self._font_bold, set_speed, 62, x, y + 108, color)

  def _draw_sign(self, rect: rl.Rectangle, limit: int, over: bool) -> None:
    x, y = rect.x + SIGN_X, rect.y + SIGN_Y
    face, ink = (SIGN_OVER_COLOR, WHITE) if over else (SIGN_COLOR, SIGN_INK)
    paste(self._sign_face, x, y, face)
    paste(self._sign_line, x, y, ink)
    number = str(limit)
    lines: Sequence[tuple[str, int, int]] = (("SPEED", 20, 31), ("LIMIT", 20, 51), (number, 64 if len(number) < 3 else 48, 97))
    for text, size, center in lines:
      self._draw_text(self._font_bold, text, size, x + SIGN_WIDTH / 2, y + center, ink)

  @staticmethod
  def _draw_text(font: rl.Font, text: str, size: int, x: float, y: float, color: rl.Color) -> None:
    measured = measure_text_cached(font, text, size)
    rl.draw_text_ex(font, text, rl.Vector2(x - measured.x / 2, y - measured.y / 2), size, 0, color)


class DriverIcon(DriverStateRenderer):
  """The usual driver icon, which with the gauge on is drawn smaller and at the top right."""

  def _render(self, rect: rl.Rectangle) -> None:
    if not ui_state.show_speed_gauge:
      super()._render(rect)
      return
    rl.rl_push_matrix()
    rl.rl_translatef(rect.x + rect.width - DRIVER_INSET_X, rect.y + DRIVER_Y, 0.0)
    rl.rl_scalef(DRIVER_SCALE, DRIVER_SCALE, 1.0)
    rl.rl_translatef(-self.position_x, -self.position_y, 0.0)
    super()._render(rect)
    rl.rl_pop_matrix()
