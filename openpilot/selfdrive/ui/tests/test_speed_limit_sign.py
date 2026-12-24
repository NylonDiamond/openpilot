import unittest
from unittest.mock import patch

import openpilot.cereal.messaging as messaging
from openpilot.selfdrive.ui.onroad.speed_limit_sign import current_limit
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


if __name__ == "__main__":
  unittest.main()
