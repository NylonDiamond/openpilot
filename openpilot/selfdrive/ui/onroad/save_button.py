"""A small button on the driving screen that keeps the last minute or so of video.

It sends the same bookmark as the flag button in the sidebar, which is one more tap away. loggerd
marks the current one minute segment, and the deleter then keeps that one and the two before it when
the storage fills up. Nothing extra is recorded, so it costs the device nothing.

Parked in the top right corner, above the confidence ball's track and across from the settings
button in the bottom one, so it is never under the speed, the path or an alert. The speed gauge puts
the driver icon in that corner, so with the gauge on it is next to the settings button.
"""

from collections.abc import Callable
from itertools import pairwise

import raylib_nb as rl

from openpilot.selfdrive.ui.onroad.debug_panel import BUTTON_BG, BUTTON_GLYPH, BUTTON_RADIUS, PANEL_BORDER
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.widgets import Widget

# from the corner to the middle of the button. lines up with the settings button below it
BUTTON_INSET = 104
# what answers to a tap. wider than the circle, since it is pressed from the driver's seat
TOUCH_SIZE = 160
# with the speed gauge on, from the right and the bottom to the middle of the button. clear of the settings
# button either way: above it, or beside it when the confidence ball has its track there
ABOVE_SETTINGS = (BUTTON_INSET, 228)
BESIDE_SETTINGS = (264, 96)

# how long the check mark stays. a second tap in that time would mark the same minute again
SAVED_TIME = 2.0
SAVED_COLOR = rl.Color(51, 171, 76, 255)


class SaveButton(Widget):
  def __init__(self):
    super().__init__()
    self._on_save: Callable[[], None] | None = None
    self._saved_until = 0.0
    # a press that started here, so the road view does not also treat it as a tap
    self._consumed_press = False

  def set_save_callback(self, callback: Callable[[], None]) -> None:
    self._on_save = callback

  def render_in(self, road_rect: rl.Rectangle) -> None:
    self._consumed_press = False
    inset, y = BUTTON_INSET, float(BUTTON_INSET)
    if ui_state.show_speed_gauge:
      inset, bottom = BESIDE_SETTINGS if ui_state.show_confidence_ball else ABOVE_SETTINGS
      y = road_rect.height - bottom
    self.render(rl.Rectangle(
      road_rect.x + road_rect.width - inset - TOUCH_SIZE / 2,
      road_rect.y + y - TOUCH_SIZE / 2,
      TOUCH_SIZE,
      TOUCH_SIZE,
    ))

  def user_interacting(self) -> bool:
    """True when the road view should ignore the current touch."""
    return ui_state.show_save_button and (self._consumed_press or self.is_pressed)

  @property
  def _saved(self) -> bool:
    return rl.get_time() < self._saved_until

  def _render(self, rect: rl.Rectangle) -> None:
    cx = int(rect.x + rect.width / 2)
    cy = int(rect.y + rect.height / 2)
    rl.draw_circle(cx, cy, BUTTON_RADIUS, SAVED_COLOR if self._saved else BUTTON_BG)
    rl.draw_ring(rl.Vector2(cx, cy), BUTTON_RADIUS - 1, BUTTON_RADIUS, 0, 360, 64, PANEL_BORDER)

    glyph = rl.Color(BUTTON_GLYPH.r, BUTTON_GLYPH.g, BUTTON_GLYPH.b, 180 if self.is_pressed else 255)
    if self._saved:
      points = ((-18, 1), (-5, 14), (19, -13))
    else:
      # a bookmark ribbon
      points = ((-14, -21), (14, -21), (14, 21), (0, 8), (-14, 21), (-14, -21))
    for (x1, y1), (x2, y2) in pairwise(points):
      rl.draw_line_ex(rl.Vector2(cx + x1, cy + y1), rl.Vector2(cx + x2, cy + y2), 5, glyph)
      rl.draw_circle(cx + x2, cy + y2, 2.5, glyph)

  def _handle_mouse_press(self, _) -> None:
    self._consumed_press = True

  def _handle_mouse_release(self, _) -> None:
    if self._saved or self._on_save is None:
      return
    self._saved_until = rl.get_time() + SAVED_TIME
    self._on_save()
