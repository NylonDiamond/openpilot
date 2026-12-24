import signal
import unittest
from types import SimpleNamespace
from unittest.mock import call, patch

import numpy as np

import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.selfdrive.speed_limit.sign_reader import FRAME_RESET, SignReader
from openpilot.selfdrive.speed_limit.signd import GPS_SERVICES, SignD, reader_values
from openpilot.system.manager.process import PythonProcess
from openpilot.system.manager.process_config import managed_processes

NUMBERS = ["livePose.orientationNED.z", "gpsLocation.age", "mapdOut.wayId", "frogpilotCarState.vEgo"]
OUTPUTS = ["frameId", "mode", "nextFrameId", "nextMode", "signAgreement", "signSpeedLimit", "speedLimit", "heldSignConfidence"]
BUF = SimpleNamespace(width=4, height=2, stride=4, uv_offset=8, data=memoryview(bytes(12)))


class FakeReader:
  def __init__(self, **outputs):
    self.outputs = outputs
    self.calls = []

  def __call__(self, mode, frame, text, context):
    assert isinstance(frame, np.ndarray) and frame.size == 12  # camera buffers are plain memory
    self.calls.append((mode, bytes(text), context))
    return np.array([self.outputs.get(name, 0) for name in OUTPUTS], np.float32)


def make(numbers=NUMBERS, **outputs):
  forward = FakeReader(**outputs)
  return SignReader({"numbers": numbers, "text": ["mapdOut.roadName", "mapdOut.wayRef"], "outputs": OUTPUTS}, forward), forward


class TestSignD(unittest.TestCase):
  def setUp(self):
    self.sm = messaging.SubMaster(['deviceMotion', 'carState', 'speedLimitMap', *GPS_SERVICES])

  def _receive(self, service, alive=True, **fields):
    msg = messaging.new_message(service, valid=True)
    for name, value in fields.items():
      setattr(getattr(msg, service), name, value)
    self.sm.data[service] = getattr(msg.as_reader(), service)
    self.sm.alive[service] = alive

  def test_context_and_state_round_trip(self):
    self._receive('carState', vEgo=12.0)
    self._receive('speedLimitMap', onRoad=True, tileLoaded=True, roadName="Main Street", roadRef="US 36", roadId=1234)
    reader, forward = make(nextFrameId=50, nextMode=1, speedLimit=20.0)
    signd = SignD(reader)
    signd.look(10, BUF, self.sm)
    mode, text, context = forward.calls[0]
    self.assertEqual((0, b"Main Street\0US 36"), (mode, text))
    self.assertEqual([10, 4, 2, 4, 8], context[:5].tolist())
    self.assertEqual([1234, 12], context[7:9].tolist())
    self.assertFalse(context[9:].any())

    signd.look(49, BUF, self.sm)  # not one it asked for
    self.assertEqual(1, len(forward.calls))
    signd.look(50, BUF, self.sm)
    self.assertEqual(1, forward.calls[1][0])
    np.testing.assert_array_equal(reader.state, forward.calls[1][2][9:])

  def test_frame_counter_starting_over(self):
    reader, _ = make(nextFrameId=5000)
    self.assertTrue(reader.wants(4000))
    reader.run(4000, BUF, *reader_values(self.sm))
    self.assertFalse(reader.wants(4001))
    self.assertFalse(reader.wants(4001 - FRAME_RESET))
    self.assertTrue(reader.wants(3))

  def test_a_stale_map_is_not_used(self):
    self._receive('speedLimitMap', alive=False, onRoad=True, tileLoaded=True, roadName="Main Street", roadId=1234)
    values, text = reader_values(self.sm)
    self.assertEqual((False, False, 0, ""), (values["mapdOut.alive"], values["mapdOut.tileLoaded"], values["mapdOut.wayId"], text["mapdOut.roadName"]))

  def test_message(self):
    reader, _ = make(speedLimit=20.0, signSpeedLimit=20.0, heldSignConfidence=0.9, signAgreement=0.95)
    signd = SignD(reader)
    signd.look(1, BUF, self.sm)
    out = signd.message(self.sm, 0.5).speedLimitCamera
    self.assertEqual((True, True, 20.0, 20.0), (out.available, out.signInView, out.speedLimit, out.readerLimit))

  def test_another_sign_in_view_does_not_confirm_the_old_limit(self):
    reader, _ = make(speedLimit=20.0, signSpeedLimit=11.0, heldSignConfidence=0.9)
    reader.run(1, BUF, *reader_values(self.sm))
    self.assertFalse(reader.sign_in_view)

  def test_without_a_reader(self):
    out = SignD(None).message(self.sm, 0.5).speedLimitCamera
    self.assertEqual((False, 0.0), (out.available, out.speedLimit))

  def test_reader_that_wants_something_unknown_only_stops_itself(self):
    signd = SignD(make(numbers=["someday.newField"])[0])
    signd.look(1, BUF, self.sm)
    self.assertFalse(signd.message(self.sm, 0.5).speedLimitCamera.available)


class TestProcesses(unittest.TestCase):
  def _runs(self, name, started):
    return managed_processes[name].should_run(started, Params(), None)

  def test_off_by_default_and_not_running(self):
    params = Params()
    for param, name in (("SpeedLimitCamera", "speedlimitsignd"), ("SpeedLimitMaps", "speedlimitmapd")):
      self.assertIs(False, params.get_default_value(param))
      params.put_bool(param, False, block=True)
      self.assertFalse(self._runs(name, True) or self._runs(name, False))
      params.put_bool(param, True, block=True)
      self.assertTrue(self._runs(name, True))
      params.remove(param)

  def test_camera_only_runs_while_driving(self):
    Params().put_bool("SpeedLimitCamera", True, block=True)
    self.assertFalse(self._runs("speedlimitsignd", False))
    Params().remove("SpeedLimitCamera")

  def test_a_crash_does_not_keep_the_car_from_engaging(self):
    for name, reported in (("speedlimitsignd", False), ("speedlimitmapd", False), ("plannerd", True)):
      process = managed_processes[name]
      setattr(process, "proc", SimpleNamespace(is_alive=lambda: False, pid=1, exitcode=-11))  # noqa: B010
      try:
        state = process.get_process_state_msg()
      finally:
        process.proc = None
      self.assertEqual((False, reported), (state.running, state.shouldBeRunning))

  def test_the_manager_never_waits_for_one_that_hangs(self):
    process = PythonProcess("hangs", "", lambda *args: True, optional=True)
    proc = SimpleNamespace(is_alive=lambda: True, pid=1, exitcode=None)
    setattr(process, "proc", proc)  # noqa: B010
    clock = [0.0]
    with patch.object(process, "signal") as sent, patch("time.monotonic", lambda: clock[0]), patch("time.sleep", side_effect=AssertionError):
      process.stop(block=False)
      for clock[0] in (1.0, 2.0):
        process.stop(block=False)
        process.start()  # toggled on again
      self.assertEqual([call(signal.SIGINT)], sent.mock_calls)
      clock[0] = 6.0
      process.stop(block=False)
      self.assertEqual(call(signal.SIGKILL), sent.mock_calls[-1])
      proc.exitcode = -9
      process.stop(block=False)
    self.assertIsNone(process.proc)
    self.assertFalse(process.shutting_down)


if __name__ == "__main__":
  unittest.main()
