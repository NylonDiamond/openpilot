import unittest
from unittest.mock import patch

import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.selfdrive.ui.onroad.speed_limit_sign import OVER_SETTLE_TIME, OverLimit, current_limit
from openpilot.selfdrive.ui.ui_state import ui_state


class TestSpeedLimitSign(unittest.TestCase):
  def setUp(self):
    self.sm = messaging.SubMaster(['speedLimitCamera', 'speedLimitMap'])
    for target, name, value in ((ui_state, "sm", self.sm), (ui_state, "_started_frame", 10),
                                (ui_state, "speed_limit_camera", True), (ui_state, "speed_limit_maps", True)):
      p = patch.object(target, name, value)
      p.start()
      self.addCleanup(p.stop)

  def _receive(self, service, limit, alive=True, frame=20):
    msg = messaging.new_message(service, valid=True)
    getattr(msg, service).speedLimit = limit
    self.sm.data[service] = getattr(msg.as_reader(), service)
    self.sm.alive[service], self.sm.recv_frame[service] = alive, frame

  def test_nothing_yet(self):
    self.assertIsNone(current_limit())

  def test_camera_before_map(self):
    self._receive('speedLimitMap', 15.0)
    self.assertEqual((15.0, "MAP"), current_limit())
    self._receive('speedLimitCamera', 20.0)
    self.assertEqual((20.0, "CAMERA"), current_limit())
    self._receive('speedLimitCamera', 0.0)
    self.assertEqual((15.0, "MAP"), current_limit())

  def test_each_toggle(self):
    self._receive('speedLimitMap', 15.0)
    self._receive('speedLimitCamera', 20.0)
    with patch.object(ui_state, "speed_limit_camera", False):
      self.assertEqual((15.0, "MAP"), current_limit())
      with patch.object(ui_state, "speed_limit_maps", False):
        self.assertIsNone(current_limit())

  def test_a_dead_process_or_the_last_drive_shows_nothing(self):
    self._receive('speedLimitCamera', 20.0, alive=False)
    self._receive('speedLimitMap', 15.0, frame=5)
    self.assertIsNone(current_limit())


class TestOverLimit(unittest.TestCase):
  def setUp(self):
    self.over_limit = OverLimit()
    self.now = 100.0

  def _drive(self, speed, limit=40, margin=5, seconds=OVER_SETTLE_TIME + 0.2):
    out = None
    for _ in range(round(seconds / 0.05)):
      self.now += 0.05
      out = self.over_limit.update(speed, limit, margin, self.now)
    return out

  def test_margins(self):
    for margin, last_ok in ((0, 40), (5, 44), (10, 49)):
      with self.subTest(margin):
        self.assertFalse(self._drive(last_ok, margin=margin))
        self.assertTrue(self._drive(last_ok + 1, margin=margin))
        self.assertFalse(self._drive(last_ok, margin=margin))

  def test_off(self):
    self.assertTrue(self._drive(90))
    self.assertFalse(self._drive(90, margin=-1, seconds=0.05))

  def test_does_not_blink_on_the_line(self):
    self.assertFalse(self._drive(40))
    for _ in range(20):
      self.assertFalse(self._drive(45, seconds=0.4))
      self.assertFalse(self._drive(44, seconds=0.4))
    self.assertTrue(self._drive(45))
    for _ in range(20):
      self.assertTrue(self._drive(44, seconds=0.4))
      self.assertTrue(self._drive(45, seconds=0.4))

  def test_no_limit_clears_it_at_once(self):
    self.assertTrue(self._drive(60))
    self.assertFalse(self._drive(60, limit=None, seconds=0.05))
    self.assertTrue(self._drive(60, seconds=0.05))

  def test_a_new_limit_counts_at_once(self):
    self.assertTrue(self._drive(50))
    self.assertFalse(self._drive(50, limit=65, seconds=0.05))
    self.assertTrue(self._drive(50, limit=30, seconds=0.05))

  def test_default_is_five_over(self):
    self.assertEqual(5, Params().get_default_value("SpeedLimitWarning"))


if __name__ == "__main__":
  unittest.main()
