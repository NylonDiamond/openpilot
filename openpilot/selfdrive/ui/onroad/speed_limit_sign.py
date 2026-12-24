"""The speed limit, as a road sign beside the MAX box.

A sign the camera read counts before the map, since the map is often blank or out of date. The small
word under the number says which of the two it came from. Neither one changes how the car drives.
"""

import raylib_nb as rl

from openpilot.common.constants import CV
from openpilot.selfdrive.ui.onroad.hud_renderer import UI_CONFIG
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget

# right of the MAX box and just as tall, see HudRenderer._draw_set_speed. under it is where the
# steering only badge goes
SIGN_X = 60 + UI_CONFIG.set_speed_width_imperial + 32
SIGN_Y = 45
SIGN_WIDTH = 168
SIGN_HEIGHT = UI_CONFIG.set_speed_height

MIN_LIMIT = 1.0  # m/s

SIGN_COLOR = rl.Color(245, 245, 245, 235)
INK = rl.Color(20, 20, 20, 255)
SOURCE_COLOR = rl.Color(100, 100, 100, 255)


def current_limit() -> tuple[float, str] | None:
  """The limit in m/s and where it came from, or None without one."""
  sm = ui_state.sm
  for enabled, service, source in ((ui_state.speed_limit_camera, 'speedLimitCamera', "CAMERA"),
                                   (ui_state.speed_limit_maps, 'speedLimitMap', "MAP")):
    if enabled and sm.alive[service] and ui_state.received_since_started(service) and sm[service].speedLimit >= MIN_LIMIT:
      return sm[service].speedLimit, source
  return None


class SpeedLimitSign(Widget):
  def __init__(self):
    super().__init__()
    self._font = gui_app.font(FontWeight.BOLD)

  def render_in(self, road_rect: rl.Rectangle) -> None:
    self.render(rl.Rectangle(road_rect.x + SIGN_X, road_rect.y + SIGN_Y, SIGN_WIDTH, SIGN_HEIGHT))

  def _render(self, rect: rl.Rectangle) -> None:
    if (limit := current_limit()) is None:
      return
    speed, source = limit
    number = str(round(speed * (CV.MS_TO_KPH if ui_state.is_metric else CV.MS_TO_MPH)))

    rl.draw_rectangle_rounded(rect, 0.16, 10, SIGN_COLOR)
    inner = rl.Rectangle(rect.x + 7, rect.y + 7, rect.width - 14, rect.height - 14)
    rl.draw_rectangle_rounded_lines_ex(inner, 0.14, 10, 4, INK)
    for text, size, center, color in (("SPEED", 34, 36, INK), ("LIMIT", 34, 66, INK),
                                      (number, 88 if len(number) < 3 else 72, 121, INK), (source, 22, 176, SOURCE_COLOR)):
      measured = measure_text_cached(self._font, text, size)
      rl.draw_text_ex(self._font, text, rl.Vector2(rect.x + (rect.width - measured.x) / 2, rect.y + center - measured.y / 2), size, 0, color)
