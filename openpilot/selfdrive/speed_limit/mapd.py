#!/usr/bin/env python3
"""The speed limit OpenStreetMap has for the road the car is on. Only runs with the SpeedLimitMaps toggle on.

While driving it matches GPS to the downloaded map twice a second. While parked on a connection that is
not metered, it downloads the areas around the last position that are missing or a month old.
"""

import os
import time

import openpilot.cereal.messaging as messaging
from openpilot.cereal import log
from openpilot.common.hardware import PC
from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper, set_core_affinity
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.navigation.helpers import latest_gps_source
from openpilot.selfdrive.speed_limit.map_tiles import Area, MapStore, areas_around
from openpilot.selfdrive.speed_limit.road_matcher import RoadMatcher, Tile

RATE = 2.0  # Hz
GPS_TIMEOUT = 10.0  # s, a bridge or a short tunnel does not change the road
SAVE_POSITION_TIME = 60.0  # s
RETRY_TIME = 300.0  # s, before an area that failed is tried again
CHECK_TIME = 3600.0  # s, once everything is there

NetworkType = log.DeviceState.NetworkType


class MapD:
  def __init__(self, store: MapStore, params: Params):
    self.store = store
    self.params = params
    self.matcher = RoadMatcher()
    self.tile: Tile | None = None
    self.ready = 0
    self.needed = 0
    self._no_tile_at: tuple[float, float] | None = None
    self._fixed_at = float('-inf')
    self._saved_at = float('-inf')
    self._check_at = float('-inf')
    self._retry_at: dict[Area, float] = {}
    self.position = store.load_position() or self._gps_param()
    self.count_areas()

  def _gps_param(self) -> tuple[float, float] | None:
    """The position ubloxd keeps for its own start, for before this has seen a drive."""
    if not (position := self.params.get("LastGPSPosition")):
      return None
    try:
      with log.Event.from_bytes(position) as event:
        return event.gpsLocationExternal.latitude, event.gpsLocationExternal.longitude
    except Exception:
      return None

  def count_areas(self) -> None:
    areas = areas_around(*self.position) if self.position is not None else []
    self.needed = len(areas)
    self.ready = sum(self.store.has(a) for a in areas)

  def _load_tile(self, latitude: float, longitude: float) -> None:
    if self.tile is not None and self.tile.contains(latitude, longitude):
      return
    # a spot without a map is not looked up again until the car has moved on a bit
    if self._no_tile_at is not None and max(abs(latitude - self._no_tile_at[0]), abs(longitude - self._no_tile_at[1])) < 0.01:
      return
    self.tile, self._no_tile_at = None, None
    try:
      if (offline := self.store.load(latitude, longitude)) is not None:
        tile = Tile(offline)
        # one of ours covers where the file name says, whatever is in it
        self.tile = tile if tile.contains(latitude, longitude) else None
    except Exception:
      cloudlog.exception("speed limit maps: unreadable tile")
    if self.tile is None:
      self._no_tile_at = (latitude, longitude)

  def drive(self, sm: messaging.SubMaster) -> None:
    now = time.monotonic()
    source = latest_gps_source(sm)
    if source is not None:
      gps = sm[source]
      self._fixed_at = now
      self.position = (gps.latitude, gps.longitude)
      self._load_tile(gps.latitude, gps.longitude)
      if self.tile is not None:
        self.matcher.update(self.tile, gps.latitude, gps.longitude, gps.bearingDeg, gps.horizontalAccuracy, gps.speed)
      else:
        self.matcher.reset()
      if now - self._saved_at > SAVE_POSITION_TIME:
        self._saved_at = now
        self.count_areas()
        try:
          self.store.save_position(*self.position)
        except OSError:
          cloudlog.exception("speed limit maps: could not save the position")
    elif now - self._fixed_at > GPS_TIMEOUT:
      self.matcher.reset()

  @staticmethod
  def _may_download(sm: messaging.SubMaster) -> bool:
    state = sm['deviceState']
    return sm.alive['deviceState'] and not state.started and not state.networkMetered and state.networkType != NetworkType.none

  def park(self, sm: messaging.SubMaster, publish) -> None:
    """Download what is missing, one area per call. `publish` keeps the messages coming meanwhile."""
    self.matcher.reset()
    self.tile, self._no_tile_at = None, None
    now = time.monotonic()
    if self.position is None or now < self._check_at or not self._may_download(sm):
      return

    areas = areas_around(*self.position)
    missing = self.store.missing(areas)
    due = [a for a in missing if now >= self._retry_at.get(a, 0.0)]
    if not due:
      self.store.prune(areas)
      self._check_at = now + (RETRY_TIME if missing else CHECK_TIME)
      return

    def canceled() -> bool:
      sm.update(0)
      publish()
      return not self._may_download(sm)

    if not self.store.download(due[0], canceled):
      # the others get their turn first
      self._retry_at[due[0]] = time.monotonic() + RETRY_TIME
    self.count_areas()

  def step(self, sm: messaging.SubMaster, publish) -> None:
    """This runs across drives and nothing starts it again, so one bad tile or fix must not end it."""
    try:
      if sm['deviceState'].started:
        self.drive(sm)
      else:
        self.park(sm, publish)
    except Exception:
      cloudlog.exception("speed limit maps: skipped a step")
      self.matcher.reset()
      # not again right here
      self.tile, self._no_tile_at = None, self.position
      self._check_at = time.monotonic() + RETRY_TIME

  def message(self):
    msg = messaging.new_message('speedLimitMap', valid=True)
    out = msg.speedLimitMap
    out.areasReady, out.areasNeeded = self.ready, self.needed
    out.tileLoaded = self.tile is not None
    if (match := self.matcher.match) is not None:
      out.onRoad = True
      out.speedLimit = match.limit
      out.roadName, out.roadRef, out.roadId = match.road.name, match.road.ref, match.road.id
      out.onFreeway = match.on_freeway
    return msg


def main():
  set_core_affinity([0, 1, 2, 3])
  if not PC:
    os.nice(10)

  pm = messaging.PubMaster(['speedLimitMap'])
  sm = messaging.SubMaster(['deviceState', 'gpsLocation', 'gpsLocationExternal'])
  mapd = MapD(MapStore(), Params())
  rk = Ratekeeper(RATE, print_delay_threshold=None)
  published = 0.0

  def publish():
    nonlocal published
    if time.monotonic() - published > 0.9 / RATE:
      published = time.monotonic()
      pm.send('speedLimitMap', mapd.message())

  while True:
    sm.update(0)
    mapd.step(sm, publish)
    publish()
    rk.keep_time()


if __name__ == "__main__":
  main()
