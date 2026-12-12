"""How hard openpilot is steering, as an arc along the bottom of the driving screen.

The comma four draws this already (mici/onroad/torque_bar.py). Its estimate is reused as is: for an
angle car like this one it is the lateral acceleration being asked for, with the road's tilt taken
out and the gap between asked for and achieved added in, as a share of the car's limit. Only the
drawing is redone, since the four's is sized for a screen a quarter of the width of this one.

The arc grows from the middle toward the side the car is being steered to, and turns orange past
three quarters of the limit, where a curve is close to more than openpilot is allowed to ask for.
"""
import numpy as np
import raylib_nb as rl

from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.ui.mici.onroad import blend_colors
from openpilot.selfdrive.ui.mici.onroad.torque_bar import TorqueBar, arc_bar_pts
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.lib.polygon import draw_polygon, Gradient

# a wide, shallow arc: the radius is far larger than the screen so it reads as a gentle curve
ARC_RADIUS = 3000
# degrees of arc either side of center at full scale. 2 * 3000 * sin(8.5 deg) is about 890 px
ARC_HALF_SPAN = 8.5
# px, thickness of the bar, growing once the steering passes half the limit
ARC_HEIGHT = (16, 44)
# px from the bottom of the view to the top of the bar's middle. the ends sit lower than the middle
# by R(1 - cos(span)), about 33 px here, and they have to clear the bottom edge at full thickness
ARC_BOTTOM_GAP = 90
ARC_CAP_RADIUS = 10
CENTER_DOT_RADIUS = 7

WHITE = rl.Color(255, 255, 255, 255)
ORANGE = rl.Color(255, 115, 0, 255)
YELLOW = rl.Color(255, 200, 0, 255)


def _with_alpha(color: rl.Color, alpha: float) -> rl.Color:
  return rl.Color(color.r, color.g, color.b, int(np.clip(alpha, 0.0, 1.0) * 255))


class SteeringArc(TorqueBar):
  def __init__(self):
    super().__init__()
    # fades in and out with steering, so it is not a fixture on the screen while nothing steers
    self._visible = FirstOrderFilter(0.0, 0.15, 1 / gui_app.target_fps)

  def _render(self, rect: rl.Rectangle) -> None:
    alpha = self._visible.update(float(ui_state.sm['carControl'].latActive))
    if alpha < 0.01:
      return

    # positive is a left turn, the way openpilot signs curvature. the four draws that to the right;
    # here the arc grows toward the side the car is turning, so screen angles run the other way
    torque = float(self._torque_filter.x)
    toward = -torque
    height = float(np.interp(abs(torque), [0.5, 1.0], ARC_HEIGHT))
    mid_r = ARC_RADIUS + height / 2

    cx = rect.x + rect.width / 2
    cy = rect.y + rect.height + ARC_RADIUS - ARC_BOTTOM_GAP
    offset = np.array([cx, cy], dtype=np.float32)

    # the track
    bg_alpha = float(np.interp(abs(torque), [0.5, 1.0], [0.25, 0.5]))
    bg_pts = arc_bar_pts(mid_r, height, -90 - ARC_HALF_SPAN, -90 + ARC_HALF_SPAN, cap_radius=ARC_CAP_RADIUS) + offset
    draw_polygon(rect, bg_pts, color=_with_alpha(WHITE, bg_alpha * alpha))

    # the fill, from the middle out toward the side being steered to
    if abs(torque) > 0.01:
      fill_pts = arc_bar_pts(mid_r, height, -90, -90 + ARC_HALF_SPAN * toward, cap_radius=ARC_CAP_RADIUS) + offset

      edge_x = min(bg_pts[:, 0]) if toward < 0 else max(bg_pts[:, 0])
      start = (cx - rect.x) / rect.width
      end = (cx * 0.35 + edge_x * 0.65 - rect.x) / rect.width

      warn = max(0.0, abs(torque) - 0.75) * 4
      start_color = blend_colors(_with_alpha(WHITE, 0.9 * alpha), _with_alpha(ORANGE, alpha), warn)
      end_color = blend_colors(_with_alpha(WHITE, 0.9 * alpha), _with_alpha(YELLOW, alpha), warn)
      draw_polygon(rect, fill_pts, gradient=Gradient(start=(start, 0), end=(end, 0), colors=[start_color, end_color], stops=[0.0, 1.0]))

    # a dot marks straight ahead while there is little steering to show
    if abs(torque) < 0.5:
      dot_y = cy - mid_r
      rl.draw_circle(int(cx), int(dot_y), CENTER_DOT_RADIUS, _with_alpha(rl.Color(182, 182, 182, 255), 0.9 * alpha))
