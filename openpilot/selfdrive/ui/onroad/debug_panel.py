"""On-screen settings panel for the driving view.

The grid itself is shared with the home screen. This adds the parts specific to putting it over
a live camera: a button to open it, a scrim so the road does not read through it, and the touch
handling that keeps a tap on the panel from reaching the road view underneath.
"""

import math
from collections.abc import Callable

import raylib_nb as rl

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.selfdrive.ui.widgets.settings_grid import ALL_PARAMS, SettingsGrid
from openpilot.system.ui.lib.application import FontWeight, MousePos, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget

# everything except what does nothing once the car is moving. the car is only asked for hold and
# start-stop at the start of a drive. the glows and the gauge are left out for room: another row and
# the switches overlap, and the settings menu still has them
NOT_WHILE_DRIVING = ("ShowHomeStatus", "AutoInstallUpdates", "AutoVehicleHold", "DisableStopStart",
                     "ShowBlindSpotGlow", "ShowBorderGlow", "ShowSpeedGauge")
PANEL_PARAMS = tuple(p for p in ALL_PARAMS if p not in NOT_WHILE_DRIVING)

# the panel is full width and the screen is short, so settings spread sideways and the row count
# follows. the +1 is the slot the button sits in, which has to stay free.
PANEL_COLUMNS = 3
ROWS_PER_COLUMN = math.ceil((len(PANEL_PARAMS) + 1) / PANEL_COLUMNS)
HEADER_HEIGHT = 66
PANEL_PADDING = 28
PANEL_INSET = 30
# the tallest a row gets. past ten rows that no longer fits the screen, so rows shrink to fit
# rather than the panel running off the bottom
ROW_HEIGHT = 92

BUTTON_RADIUS = 46

HEADER_FONT_SIZE = 44
HINT_FONT_SIZE = 30

PANEL_BG = rl.Color(18, 18, 20, 242)
PANEL_BORDER = rl.Color(255, 255, 255, 60)
SCRIM = rl.Color(0, 0, 0, 140)
HEADER_COLOR = rl.Color(255, 255, 255, 255)
HINT_COLOR = rl.Color(140, 140, 140, 255)
READOUT_COLOR = rl.Color(0, 200, 255, 255)
BUTTON_BG = rl.Color(0, 0, 0, 166)
BUTTON_GLYPH = rl.Color(255, 255, 255, 255)


class DebugButton(Widget):
  """The floating handle that opens and closes the panel."""

  def __init__(self, on_click: Callable[[], None]):
    super().__init__()
    self._on_click = on_click
    self._open = False

  def set_open(self, is_open: bool) -> None:
    self._open = is_open

  def _render(self, _: rl.Rectangle) -> None:
    cx = int(self._rect.x + self._rect.width / 2)
    cy = int(self._rect.y + self._rect.height / 2)
    rl.draw_circle(cx, cy, BUTTON_RADIUS, BUTTON_BG)
    rl.draw_ring(rl.Vector2(cx, cy), BUTTON_RADIUS - 1, BUTTON_RADIUS, 0, 360, 64, PANEL_BORDER)

    glyph = rl.Color(BUTTON_GLYPH.r, BUTTON_GLYPH.g, BUTTON_GLYPH.b, 180 if self.is_pressed else 255)
    if self._open:
      # a cross, so an open panel offers an obvious way back out
      for dx, dy in ((-1, -1), (-1, 1)):
        rl.draw_line_ex(rl.Vector2(cx + dx * 16, cy + dy * 16), rl.Vector2(cx - dx * 16, cy - dy * 16), 5, glyph)
    else:
      # three sliders, the usual shorthand for settings
      for i, knob_dx in enumerate((-8, 10, -2)):
        y = cy - 16 + i * 16
        rl.draw_line_ex(rl.Vector2(cx - 24, y), rl.Vector2(cx + 24, y), 4, glyph)
        rl.draw_circle(cx + knob_dx, y, 7, glyph)

  def _handle_mouse_release(self, _: MousePos) -> None:
    self._on_click()


class DebugPanel(Widget):
  """A button on the driving view that opens an overlay of the fork's settings."""

  def __init__(self):
    super().__init__()
    self._open = False
    # a press the panel handled itself, so the road view does not also treat it as a tap
    self._consumed_press = False

    self._font_medium = gui_app.font(FontWeight.MEDIUM)
    self._font_bold = gui_app.font(FontWeight.BOLD)

    self._panel_rect = rl.Rectangle(0, 0, 0, 0)
    self._grid_rect = rl.Rectangle(0, 0, 0, 0)
    self._button = DebugButton(self._toggle_open)
    self._grid = SettingsGrid(PANEL_PARAMS, ROWS_PER_COLUMN, ROW_HEIGHT)

    # an open option list covers whatever is under it, the button included, so the tap that
    # picks a value must not also reach the button and shut the panel
    self._button.set_touch_valid_callback(lambda: not self._grid.is_popup_open)

    # the button parks in the bottom right slot, so the grid has to leave that one empty. the
    # column count follows from how many settings there are, and the panel is full width, so
    # a new setting spills into another column rather than off the bottom of the screen
    assert len(PANEL_PARAMS) < self._grid.columns * ROWS_PER_COLUMN, "the last slot has to stay free for the button"

  @property
  def is_open(self) -> bool:
    return self._open

  def user_interacting(self) -> bool:
    """True when the road view should ignore the current touch."""
    if not ui_state.show_debug_panel:
      return False
    return self._open or self._consumed_press or self._button.is_pressed

  def _toggle_open(self) -> None:
    self._open = not self._open
    if self._open:
      self._grid.refresh()
    else:
      self._grid.close_popup()

  def _update_layout_rects(self) -> None:
    room = self._rect.height - 2 * PANEL_INSET - HEADER_HEIGHT - 2 * PANEL_PADDING
    row_height = min(ROW_HEIGHT, room / ROWS_PER_COLUMN)
    self._grid.set_row_height(row_height)
    height = ROWS_PER_COLUMN * row_height + HEADER_HEIGHT + 2 * PANEL_PADDING
    self._panel_rect = rl.Rectangle(
      self._rect.x + PANEL_INSET,
      self._rect.y + (self._rect.height - height) / 2,
      self._rect.width - 2 * PANEL_INSET,
      height,
    )
    self._grid_rect = rl.Rectangle(
      self._panel_rect.x + PANEL_PADDING,
      self._panel_rect.y + PANEL_PADDING + HEADER_HEIGHT,
      self._panel_rect.width - 2 * PANEL_PADDING,
      self._grid.height_hint(),
    )

    # the button parks in the empty last slot of the right column, so it never moves when the
    # panel opens and a second tap in the same place closes it again
    row_center_y = self._grid_rect.y + (ROWS_PER_COLUMN - 1) * row_height + row_height / 2
    self._button.set_rect(rl.Rectangle(
      self._grid_rect.x + self._grid_rect.width - 2 * BUTTON_RADIUS,
      row_center_y - BUTTON_RADIUS,
      2 * BUTTON_RADIUS,
      2 * BUTTON_RADIUS,
    ))

  def _update_state(self) -> None:
    # turning the toggle off mid-drive has to close the panel too, or it stays on screen with
    # nothing left to dismiss it
    if not ui_state.show_debug_panel:
      self._open = False

    if not self._open:
      self._grid.close_popup()

    self._button.set_open(self._open)

  def _render(self, rect: rl.Rectangle) -> None:
    self._consumed_press = False
    if not ui_state.show_debug_panel:
      return

    if self._open:
      rl.draw_rectangle_rec(rect, SCRIM)
      rl.draw_rectangle_rounded(self._panel_rect, 0.03, 20, PANEL_BG)
      rl.draw_rectangle_rounded_lines_ex(self._panel_rect, 0.03, 20, 2, PANEL_BORDER)
      self._draw_header()
      # the button goes down before the grid, so an option list opened near it draws over it
      # rather than under it
      self._button.render()
      self._grid.render(self._grid_rect)
    else:
      self._button.render()

  def _draw_header(self) -> None:
    x = self._panel_rect.x + PANEL_PADDING
    y = self._panel_rect.y + PANEL_PADDING
    rl.draw_text_ex(self._font_bold, "DEBUG", rl.Vector2(x, y), HEADER_FONT_SIZE, 0, HEADER_COLOR)

    # what the lane centering pull is doing right now, to judge it against the road under it
    readout = self._center_pull_readout()
    if readout:
      readout_x = x + measure_text_cached(self._font_bold, "DEBUG", HEADER_FONT_SIZE).x + 48
      rl.draw_text_ex(self._font_medium, readout, rl.Vector2(readout_x, y + 12), HINT_FONT_SIZE, 0, READOUT_COLOR)

    hint = "changes apply live, MADS needs a restart"
    hint_width = measure_text_cached(self._font_medium, hint, HINT_FONT_SIZE).x
    hint_x = self._panel_rect.x + self._panel_rect.width - PANEL_PADDING - hint_width
    rl.draw_text_ex(self._font_medium, hint, rl.Vector2(hint_x, y + 12), HINT_FONT_SIZE, 0, HINT_COLOR)

  @staticmethod
  def _center_pull_readout() -> str:
    lane_assist = ui_state.sm['laneAssist']
    if not lane_assist.blendfulEnabled:
      return ""
    # the added curvature as the sideways acceleration it asks for, which is what a driver feels
    v_ego = ui_state.sm['carState'].vEgo
    # in g, which keeps the text to characters every font here has. positive curvature is right, like the lane lines
    pull = lane_assist.blendfulCurvature * v_ego ** 2 / 9.81
    side = "right" if pull > 0.0005 else "left" if pull < -0.0005 else ""
    text = f"center pull  trust {lane_assist.blendfulTrust:.0%}  {abs(pull):.3f} g {side}".rstrip()
    if lane_assist.blendfulGoingAround:
      text += "  yielding"
    return text

  def _handle_mouse_press(self, mouse_pos: MousePos) -> None:
    if self._open:
      self._consumed_press = True
      # an option list may hang outside the panel, so while one is up a press out there is
      # aimed at the list and closing the whole panel would be the wrong answer
      if not self._grid.is_popup_open and not rl.check_collision_point_rec(rl.Vector2(mouse_pos.x, mouse_pos.y), self._panel_rect):
        self._open = False
