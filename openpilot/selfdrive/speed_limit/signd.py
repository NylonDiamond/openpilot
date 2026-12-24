#!/usr/bin/env python3
"""Reads speed limit signs with the road camera. Only runs with the SpeedLimitCamera toggle on.

It only ever puts a number on the screen. It shares a core with camerad, plannerd and radard and runs
at the idle priority, so all of them go first and a busy core just means a sign read a bit later.
"""

import os
import time

import openpilot.cereal.messaging as messaging
from msgq.visionipc import VisionIpcClient
from openpilot.cereal.visionipc import VisionStreamType
from openpilot.common.hardware import PC
from openpilot.common.realtime import set_core_affinity
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.speed_limit.sign_hold import MapRoad, SignHold
from openpilot.selfdrive.speed_limit.sign_reader import SignReader

PUBLISH_TIME = 0.5  # s
GPS_SERVICES = ("gpsLocation", "gpsLocationExternal")


def reader_values(sm: messaging.SubMaster) -> tuple[dict[str, float], dict[str, str]]:
  """What the reader knows besides the picture, under the names it asks for them by."""
  now = time.monotonic()
  motion, road = sm['deviceMotion'], sm['speedLimitMap']
  on_road = sm.alive['speedLimitMap'] and road.onRoad
  values = {
    "livePose.orientationNED.z": motion.orientationNED.z,
    "livePose.alive": sm.alive['deviceMotion'],
    "livePose.inputsOK": motion.inputsOK,
    "livePose.sensorsOK": motion.sensorsOK,
    "mapdOut.alive": sm.alive['speedLimitMap'],
    "mapdOut.tileLoaded": sm.alive['speedLimitMap'] and road.tileLoaded,
    "mapdOut.wayId": road.roadId if on_road else 0,
    "frogpilotCarState.vEgo": sm['carState'].vEgo,
  }
  for service in GPS_SERVICES:
    values[f"{service}.hasFix"] = sm[service].hasFix
    values[f"{service}.age"] = now - sm.recv_time[service]
  text = {
    "mapdOut.roadName": road.roadName if on_road else "",
    "mapdOut.wayRef": road.roadRef if on_road else "",
  }
  return values, text


class SignD:
  def __init__(self, reader: SignReader | None):
    self.reader = reader
    self.hold = SignHold()
    self.limit = 0.0
    self._cpu_time = time.process_time()

  def look(self, frame_id: int, buf, sm: messaging.SubMaster) -> None:
    if self.reader is None or not self.reader.wants(frame_id):
      return
    try:
      self.reader.run(frame_id, buf, *reader_values(sm))
    except Exception:
      # it would only fail the same way on every frame
      cloudlog.exception("speed limit sign reader stopped")
      self.reader = None

  def message(self, sm: messaging.SubMaster, dt: float):
    msg = messaging.new_message('speedLimitCamera', valid=True)
    out = msg.speedLimitCamera
    out.available = self.reader is not None

    road = None
    if sm.alive['speedLimitMap'] and sm['speedLimitMap'].onRoad:
      road = MapRoad(sm['speedLimitMap'].speedLimit, sm['speedLimitMap'].onFreeway)
    held = self.reader.limit if self.reader is not None else 0.0
    in_view = self.reader is not None and self.reader.sign_in_view
    self.limit = self.hold.update(held, in_view, sm['carState'].vEgo, dt, road)

    out.speedLimit = self.limit
    if self.reader is not None:
      out.readerLimit = held
      out.signInView = in_view
      out.signSpeedLimit = self.reader.output("signSpeedLimit")
      out.signAgreement = self.reader.output("signAgreement")

    cpu_time = time.process_time()
    out.executionTime = (cpu_time - self._cpu_time) / max(dt, 1e-3)
    self._cpu_time = cpu_time
    return msg


def main():
  set_core_affinity([6])
  if not PC:
    os.sched_setscheduler(0, os.SCHED_IDLE, os.sched_param(0))

  pm = messaging.PubMaster(['speedLimitCamera'])
  sm = messaging.SubMaster(['deviceMotion', 'carState', 'speedLimitMap', *GPS_SERVICES])
  signd = SignD(SignReader.load())
  client = VisionIpcClient("camerad", VisionStreamType.VISION_STREAM_NARROW_ROAD, True)

  published = time.monotonic()
  while True:
    # without a reader there is nothing to look at, but the screen still gets told so
    buf = None
    if signd.reader is None or not (client.is_connected() or client.connect(False)):
      time.sleep(PUBLISH_TIME)
    else:
      buf = client.recv(1000)

    sm.update(0)
    if buf is not None:
      signd.look(client.frame_id, buf, sm)

    now = time.monotonic()
    if now - published >= PUBLISH_TIME:
      pm.send('speedLimitCamera', signd.message(sm, now - published))
      published = now


if __name__ == "__main__":
  main()
