"""How many seconds the car is behind the one ahead, as a box in line with the MAX box.

The distance is the driving model's, since this car has no radar openpilot could read. It is good to
about a tenth of a second from one moment to the next, and it only informs, EyeSight keeps its own.
"""

import time

import raylib_nb as rl

from openpilot.selfdrive.ui.onroad import gauge
from openpilot.selfdrive.ui.onroad.hud_renderer import COLORS, UI_CONFIG
from openpilot.selfdrive.ui.onroad.speed_limit_sign import SIGN_WIDTH, SIGN_X, SIGN_Y
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget

# to the right of the speed limit sign, whether or not that has a number to show, so it never moves
# narrow, because with the sidebar open the left turn arrow is right beside it
GAP_X = SIGN_X + SIGN_WIDTH + 16
GAP_WIDTH = 140
GAP_HEIGHT = UI_CONFIG.set_speed_height

MIN_SPEED = 4.5  # m/s (10 mph), below this the time to a car that is right there says nothing
MAX_GAP = 9.9  # s, further than anybody follows
SMOOTHING_TIME = 0.6  # s
HOLD_TIME = 0.6  # s, the model loses sight of a car for a moment now and then
NEW_LEAD = 1.0  # s, a jump this big is another car, not noise

CLOSE = 1.5  # s
TOO_CLOSE = 1.0  # s
CLOSE_COLOR = rl.Color(255, 176, 32, 255)
TOO_CLOSE_COLOR = rl.Color(255, 84, 70, 255)


class GapFilter:
  def __init__(self):
    self.gap: float | None = None
    self._updated_at = 0.0

  def update(self, distance: float | None, v_ego: float, now: float) -> float | None:
    """The gap in seconds to show, or None. `distance` in meters, None without a car ahead."""
    raw = max(distance, 0.0) / v_ego if distance is not None and v_ego >= MIN_SPEED else None
    if raw is None or raw > MAX_GAP:
      if v_ego < MIN_SPEED or now - self._updated_at > HOLD_TIME:
        self.gap = None
      return self.gap

    dt = now - self._updated_at
    if self.gap is None or abs(raw - self.gap) > NEW_LEAD:
      self.gap = raw
    else:
      self.gap += (raw - self.gap) * dt / (SMOOTHING_TIME + dt)
    self._updated_at = now
    return self.gap


def gap_color(gap: float) -> rl.Color:
  # by the number as shown, so 1.0 is never both colors
  shown = round(gap, 1)
  return TOO_CLOSE_COLOR if shown < TOO_CLOSE else CLOSE_COLOR if shown < CLOSE else COLORS.WHITE


class FollowingGap(Widget):
  def __init__(self):
    super().__init__()
    self._font_semi_bold = gui_app.font(FontWeight.SEMI_BOLD)
    self._font_bold = gui_app.font(FontWeight.BOLD)
    self._filter = GapFilter()

  def render_in(self, road_rect: rl.Rectangle) -> None:
    x, y = (gauge.BESIDE_X, gauge.CENTER_Y - GAP_HEIGHT / 2) if ui_state.show_speed_gauge else (GAP_X, SIGN_Y)
    self.render(rl.Rectangle(road_rect.x + x, road_rect.y + y, GAP_WIDTH, GAP_HEIGHT))

  def _update_state(self) -> None:
    sm = ui_state.sm
    usable = sm.alive['radarState'] and sm.valid['radarState'] and ui_state.received_since_started('radarState')
    lead = sm['radarState'].leadOne
    self._filter.update(lead.dRel if usable and lead.present else None, sm['carState'].vEgo, time.monotonic())

  def _render(self, rect: rl.Rectangle) -> None:
    if (gap := self._filter.gap) is None:
      return
    rl.draw_rectangle_rounded(rect, 0.35, 10, COLORS.BLACK_TRANSLUCENT)
    rl.draw_rectangle_rounded_lines_ex(rect, 0.35, 10, 6, COLORS.BORDER_TRANSLUCENT)
    for font, text, size, top, color in ((self._font_semi_bold, tr("GAP"), 36, 29, COLORS.GREY),
                                         (self._font_bold, f"{gap:.1f}", 72, 73, gap_color(gap)),
                                         (self._font_semi_bold, tr("sec"), 32, 151, COLORS.GREY)):
      width = measure_text_cached(font, text, size).x
      rl.draw_text_ex(font, text, rl.Vector2(rect.x + (rect.width - width) / 2, rect.y + top), size, 0, color)
