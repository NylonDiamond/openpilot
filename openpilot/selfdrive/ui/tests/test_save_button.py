import unittest
from unittest.mock import patch

import raylib_nb as rl

from openpilot.selfdrive.ui.onroad.save_button import SAVED_TIME, SaveButton
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import MouseEvent, MousePos, gui_app

ROAD = rl.Rectangle(30, 30, 2100, 1020)
ON_BUTTON = (ROAD.x + ROAD.width - 104, ROAD.y + 104)


class TestSaveButton(unittest.TestCase):
  def setUp(self):
    self.now = 100.0
    self.saves = 0
    self.button = SaveButton()
    self.button.set_save_callback(self._save)
    for p in (patch.object(SaveButton, "_render"), patch.object(rl, "get_time", lambda: self.now),
              patch.object(ui_state, "show_save_button", True), patch.object(ui_state, "show_speed_gauge", False)):
      p.start()
      self.addCleanup(p.stop)

  def _save(self):
    self.saves += 1

  def _frame(self, *events):
    """One rendered frame with (x, y, pressed, released) touches in it. True if the road should ignore them."""
    mouse_events = [MouseEvent(pos=MousePos(x, y), slot=0, left_pressed=pressed, left_released=released, left_down=not released, t=self.now)
                    for x, y, pressed, released in events]
    with patch.object(gui_app, "_mouse_events", mouse_events):
      self.button.render_in(ROAD)
    return self.button.user_interacting()

  def test_tap_saves_and_keeps_the_road_view_out_of_it(self):
    self.assertTrue(self._frame((*ON_BUTTON, True, False)))
    self.assertEqual(0, self.saves)
    self._frame((*ON_BUTTON, False, True))
    self.assertEqual(1, self.saves)
    self.assertFalse(self._frame())

  def test_tap_within_one_frame(self):
    self.assertTrue(self._frame((*ON_BUTTON, True, False), (*ON_BUTTON, False, True)))
    self.assertEqual(1, self.saves)

  def test_second_tap_waits_for_the_check_mark_to_go(self):
    tap = ((*ON_BUTTON, True, False), (*ON_BUTTON, False, True))
    self._frame(*tap)
    self._frame(*tap)
    self.assertEqual(1, self.saves)
    self.now += SAVED_TIME
    self._frame(*tap)
    self.assertEqual(2, self.saves)

  def test_touches_elsewhere_reach_the_road(self):
    self.assertFalse(self._frame((900, 500, True, False), (900, 500, False, True)))
    self.assertEqual(0, self.saves)

  def test_moves_down_for_the_speed_gauge(self):
    for ball, x in ((False, ON_BUTTON[0]), (True, ON_BUTTON[0] - 160)):
      with patch.object(ui_state, "show_speed_gauge", True), patch.object(ui_state, "show_confidence_ball", ball):
        self.assertFalse(self._frame((*ON_BUTTON, True, False), (*ON_BUTTON, False, True)))
        there = (x, ROAD.y + ROAD.height - (96 if ball else 228))
        self.now += SAVED_TIME
        self.assertTrue(self._frame((*there, True, False), (*there, False, True)))
    self.assertEqual(2, self.saves)

  def test_dead_under_the_open_settings_panel(self):
    self.button.set_touch_valid_callback(lambda: False)
    self.assertFalse(self._frame((*ON_BUTTON, True, False), (*ON_BUTTON, False, True)))
    self.assertEqual(0, self.saves)


if __name__ == "__main__":
  unittest.main()
