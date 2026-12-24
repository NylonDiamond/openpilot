import io
import math
import os
import shutil
import tarfile
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.selfdrive.speed_limit import map_tiles
from openpilot.selfdrive.speed_limit.map_tiles import KEEP_AGE, MAX_AGE, MapStore, area_of, areas_around, tile_name
from openpilot.selfdrive.speed_limit.mapd import MapD
from openpilot.selfdrive.speed_limit.road_matcher import METERS_PER_DEGREE, SWITCH_COUNT, RoadMatcher, Tile

# in the ocean, off the coast of nowhere
LAT, LON = 10.1, -30.1
MPH = 0.44704


def at(north, east):
  """A position in meters from the test origin."""
  return LAT + north / METERS_PER_DEGREE, LON + east / (METERS_PER_DEGREE * math.cos(math.radians(LAT)))


def tile_bytes(roads):
  offline = map_tiles._schema().Offline.new_message()
  offline.minLat, offline.minLon = (math.floor(x * 4) / 4 for x in (LAT, LON))
  offline.maxLat, offline.maxLon = offline.minLat + 0.25, offline.minLon + 0.25
  ways = offline.init('ways', len(roads))
  for i, (way, (points, fields)) in enumerate(zip(ways, roads, strict=True)):
    nodes = [at(*p) for p in points]
    way.id = i + 1
    way.nodes = [{"latitude": lat, "longitude": lon} for lat, lon in nodes]
    way.minLat, way.maxLat = min(n[0] for n in nodes), max(n[0] for n in nodes)
    way.minLon, way.maxLon = min(n[1] for n in nodes), max(n[1] for n in nodes)
    for name, value in fields.items():
      setattr(way, name, value)
  return offline.to_bytes_packed()


def make_tile(roads):
  return Tile(map_tiles._schema().Offline.from_bytes_packed(tile_bytes(roads)))


NORTH_ROAD = ([(-1000, 0), (0, 0), (1000, 0)], {"name": "Main Street", "maxSpeed": 40 * MPH, "lanes": 2, "highwayClass": "primary"})


class TestRoadMatcher(unittest.TestCase):
  def _drive(self, tile, points, matcher=None, bearing=0.0, accuracy=1.0, speed=15.0):
    matcher = matcher or RoadMatcher()
    for p in points:
      matcher.update(tile, *at(*p), bearing, accuracy, speed)
    return matcher

  def test_road_and_limit(self):
    match = self._drive(make_tile([NORTH_ROAD]), [(0, 4)]).match
    self.assertEqual("Main Street", match.road.name)
    self.assertAlmostEqual(40 * MPH, match.limit)

  def test_too_far_away(self):
    for east in (20, 60):
      self.assertIsNone(self._drive(make_tile([NORTH_ROAD]), [(0, east)]).match)

  def test_crossing_road_is_not_taken(self):
    crossing = ([(0, -500), (0, 500)], {"name": "Side Street", "maxSpeed": 25 * MPH})
    match = self._drive(make_tile([crossing, NORTH_ROAD]), [(-30, 3), (-15, 3), (0, 3), (15, 3)]).match
    self.assertEqual("Main Street", match.road.name)
    self.assertIsNone(self._drive(make_tile([crossing]), [(0, 3)]).match)

  def test_wrong_way_on_a_one_way_road(self):
    points, fields = NORTH_ROAD
    tile = make_tile([(points, fields | {"oneWay": True})])
    self.assertIsNotNone(self._drive(tile, [(0, 0)]).match)
    self.assertIsNone(self._drive(tile, [(0, 0)], bearing=180.0).match)

  def test_limit_by_direction(self):
    points, fields = NORTH_ROAD
    tile = make_tile([(points, fields | {"maxSpeedForward": 30 * MPH, "maxSpeedBackward": 50 * MPH})])
    self.assertAlmostEqual(30 * MPH, self._drive(tile, [(0, 0)], bearing=358.0).match.limit)
    self.assertAlmostEqual(50 * MPH, self._drive(tile, [(0, 0)], bearing=181.0).match.limit)

  def test_nonsense_limits(self):
    points, fields = NORTH_ROAD
    for speed in (0.0, 0.5, 200.0, float('inf'), float('nan')):
      self.assertEqual(0.0, self._drive(make_tile([(points, fields | {"maxSpeed": speed})]), [(0, 0)]).match.limit)

  def test_stays_on_the_road_beside_another(self):
    beside = ([(-1000, 14), (1000, 14)], {"name": "Frontage Road", "maxSpeed": 25 * MPH, "lanes": 2})
    tile = make_tile([beside, NORTH_ROAD])
    matcher = self._drive(tile, [(-200, 2)])
    # GPS wandering to just past the middle
    self._drive(tile, [(-200 + i * 7, 8) for i in range(40)], matcher)
    self.assertEqual("Main Street", matcher.match.road.name)

  def test_new_road_has_to_win_a_few_times(self):
    beside = ([(-1000, 14), (1000, 14)], {"name": "Frontage Road", "maxSpeed": 25 * MPH, "lanes": 2})
    tile = make_tile([beside, NORTH_ROAD])
    matcher = self._drive(tile, [(-200, 0)])
    self._drive(tile, [(0, 10)] * (SWITCH_COUNT - 1), matcher)
    self.assertEqual("Main Street", matcher.match.road.name)
    self._drive(tile, [(0, 0)], matcher)  # and in a row
    self._drive(tile, [(0, 10)] * (SWITCH_COUNT - 1), matcher)
    self.assertEqual("Main Street", matcher.match.road.name)
    self._drive(tile, [(0, 10)], matcher)
    self.assertEqual("Frontage Road", matcher.match.road.name)

  def test_two_roads_taking_turns_do_not_add_up(self):
    sides = [([(-1000, east), (1000, east)], {"name": name, "lanes": 2}) for east, name in ((14, "Frontage Road"), (-14, "Railroad Avenue"))]
    tile = make_tile([*sides, NORTH_ROAD])
    matcher = self._drive(tile, [(-200, 0)])
    self._drive(tile, [(0, 10), (0, -10)] * SWITCH_COUNT, matcher)
    self.assertEqual("Main Street", matcher.match.road.name)

  def test_turn_onto_another_road(self):
    side = ([(0, 0), (0, 500)], {"name": "Side Street", "maxSpeed": 25 * MPH})
    tile = make_tile([NORTH_ROAD, side])
    matcher = self._drive(tile, [(-50, 0), (-10, 0)])
    self._drive(tile, [(0, 40)], matcher, bearing=90.0)
    self.assertEqual("Side Street", matcher.match.road.name)

  def test_waiting_at_a_light_keeps_the_road(self):
    tile = make_tile([NORTH_ROAD])
    matcher = self._drive(tile, [(0, 0)])
    self._drive(tile, [(0, 0)] * 20, matcher, bearing=90.0, speed=0.3)
    self.assertEqual("Main Street", matcher.match.road.name)

  def test_empty_tile(self):
    self.assertIsNone(self._drive(make_tile([]), [(0, 0)]).match)

  def test_only_the_motorway_itself_is_the_freeway(self):
    points, fields = NORTH_ROAD
    for highway_class, freeway in (("motorway", True), ("motorwayLink", False), ("trunk", False)):
      match = self._drive(make_tile([(points, fields | {"highwayClass": highway_class})]), [(0, 0)]).match
      self.assertEqual(freeway, match.on_freeway)


class TestAreas(unittest.TestCase):
  def test_names(self):
    self.assertEqual((32, -118), area_of(32.75, -117.19))
    self.assertEqual("32.750000_-117.250000_33.000000_-117.000000", tile_name(32.75, -117.19))
    self.assertEqual("-0.250000_-0.250000_0.000000_0.000000", tile_name(-0.1, -0.1))

  def test_reaches_the_radius_every_way(self):
    for position in ((32.75, -117.19), (47.0, 7.0), (-33.9, 151.2), (64.1, -21.9)):
      areas = areas_around(*position)
      self.assertEqual(area_of(*position), areas[0])
      self.assertEqual(len(areas), len(set(areas)))
      for north, east in ((1, 0), (-1, 0), (0, 1), (0, -1), (0.7, 0.7), (-0.7, -0.7)):
        lat = position[0] + north * 159_000 / METERS_PER_DEGREE
        lon = position[1] + east * 159_000 / (METERS_PER_DEGREE * math.cos(math.radians(position[0])))
        self.assertLessEqual({area_of(lat, lon)}, set(areas))

  def test_date_line(self):
    self.assertTrue(all(-180 <= lon < 180 for _, lon in areas_around(-17.0, 179.5)))


class Server:
  def __init__(self):
    self.files = {}
    outer = self

    class Handler(BaseHTTPRequestHandler):
      def do_GET(self):
        status, body, size = outer.files.get(self.path, (404, b"", 0))
        self.send_response(status)
        self.send_header("Content-Length", str(size))
        self.end_headers()
        self.wfile.write(body)

      def log_message(self, format, *args):  # noqa: A002
        pass

    self.http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=self.http.serve_forever, args=(0.01,), daemon=True).start()
    self.url = f"http://127.0.0.1:{self.http.server_port}"

  def put(self, area, body, status=200, size=None):
    self.files[f"/{area[0]}/{area[1]}.tar.gz"] = (status, body, len(body) if size is None else size)

  def close(self):
    self.http.shutdown()
    self.http.server_close()


def archive(files, kind=tarfile.REGTYPE):
  out = io.BytesIO()
  with tarfile.open(fileobj=out, mode="w:gz") as tar:
    for name, data in files.items():
      info = tarfile.TarInfo(name)
      info.type, info.size = kind, len(data)
      info.linkname = "/etc/hosts"
      tar.addfile(info, io.BytesIO(data))
  return out.getvalue()


class MapTest(unittest.TestCase):
  def setUp(self):
    self.dir = Path(tempfile.mkdtemp())
    self.addCleanup(shutil.rmtree, self.dir)
    self.store = MapStore(self.dir / "maps")
    self.server = Server()
    self.addCleanup(self.server.close)
    p = patch.object(map_tiles, "BASE_URL", self.server.url)
    p.start()
    self.addCleanup(p.stop)
    self.area = area_of(LAT, LON)
    self.good = archive({f"offline/{self.area[0]}/{self.area[1]}/{tile_name(LAT, LON)}": tile_bytes([NORTH_ROAD])})

  def _download(self, canceled=lambda: False):
    return self.store.download(self.area, canceled)

  def _assert_good_map(self):
    self.assertEqual("Main Street", self.store.load(LAT, LON).ways[0].name)
    self.assertFalse(list(self.store.root.glob("*.tmp")))


class TestMapStore(MapTest):
  def test_download_and_load(self):
    self.assertIsNone(self.store.load(LAT, LON))
    self.assertEqual([self.area], self.store.missing([self.area]))
    self.server.put(self.area, self.good)
    self.assertTrue(self._download())
    self.assertEqual([], self.store.missing([self.area]))
    self._assert_good_map()

  def test_bad_downloads_keep_the_old_map(self):
    self.server.put(self.area, self.good)
    self._download()
    bad = {
      "cut off": {'body': self.good[:len(self.good) // 2]},
      "cut off, honest size missing": {'body': self.good[:len(self.good) // 2], 'size': 0},
      "connection lost": {'body': self.good[:100], 'size': len(self.good)},
      "not an archive": {'body': b"<html>sign in to the hotel wifi</html>"},
      "no tiles": {'body': archive({"readme.txt": b"hello"})},
      "server error": {'body': b"", 'status': 500},
    }
    for name, response in bad.items():
      with self.subTest(name):
        self.server.put(self.area, **response)
        self.assertFalse(self._download())
        self._assert_good_map()

  def test_canceled(self):
    self.server.put(self.area, self.good)
    self.assertFalse(self._download(canceled=lambda: True))
    self.assertFalse(self.store.has(self.area))
    with patch.object(self.store, "_extract") as extract:
      self._download(canceled=lambda: True)
      extract.assert_not_called()

  def test_a_short_download_is_not_opened(self):
    self.server.put(self.area, self.good, size=len(self.good) + 1)
    with patch.object(self.store, "_extract") as extract:
      self.assertFalse(self._download())
      extract.assert_not_called()

  def test_archive_cannot_write_elsewhere(self):
    name = tile_name(LAT, LON)
    self.server.put(self.area, archive({f"../../{name}": b"a", "../evil": b"b", "/tmp/evil": b"c"}))
    self.assertTrue(self._download())
    self.assertEqual([name], os.listdir(self.store._dir(self.area)))
    self.assertEqual(["maps"], os.listdir(self.dir))

  def test_links_are_ignored(self):
    self.server.put(self.area, archive({tile_name(LAT, LON): b""}, kind=tarfile.SYMTYPE))
    self.assertFalse(self._download())

  def test_nothing_on_the_server_counts_as_done(self):
    self.assertTrue(self._download())
    self.assertEqual([], self.store.missing([self.area]))
    self.assertIsNone(self.store.load(LAT, LON))

  def test_area_gone_from_the_server_keeps_the_old_map(self):
    self.server.put(self.area, self.good)
    self._download()
    self.server.files.clear()
    self.assertTrue(self._download())
    self._assert_good_map()

  def test_full_disk(self):
    self.server.put(self.area, self.good)
    with patch.object(shutil, "disk_usage", return_value=SimpleNamespace(free=0)):
      self.assertFalse(self._download())

  def _age(self, area, age):
    then = time.time() - age  # noqa: TID251
    os.utime(self.store._dir(area), (then, then))

  def test_refresh_after_a_week_with_new_areas_first(self):
    other = (self.area[0], self.area[1] + 2)
    self.server.put(self.area, self.good)
    self._download()
    self._age(self.area, 6 * 24 * 3600)
    self.assertEqual([other], self.store.missing([self.area, other]))
    self._age(self.area, MAX_AGE + 60)
    self.assertEqual([other, self.area], self.store.missing([self.area, other]))
    with patch.object(map_tiles, "system_time_valid", return_value=False):
      self.assertEqual([other], self.store.missing([self.area, other]))

  def test_prune(self):
    self.server.put(self.area, self.good)
    self._download()
    self.store.save_position(LAT, LON)
    self._age(self.area, KEEP_AGE - 60)
    self.store.prune([])
    self._age(self.area, KEEP_AGE + 60)
    self.store.prune([self.area])
    self.assertTrue(self.store.has(self.area))
    self.store.prune([])
    self.assertFalse(self.store.has(self.area))
    self.assertEqual((LAT, LON), self.store.load_position())

  def test_broken_position_file(self):
    self.store.root.mkdir()
    for text in ("", "{}", "[1]", "[null, 2]", "[NaN, 2]"):
      (self.store.root / "position.json").write_text(text)
      self.assertIsNone(self.store.load_position())


class TestMapD(MapTest):
  def setUp(self):
    super().setUp()
    self.sm = messaging.SubMaster(['deviceState', 'gpsLocation', 'gpsLocationExternal'])
    self.now = 1000.0
    p = patch.object(time, "monotonic", lambda: self.now)
    p.start()
    self.addCleanup(p.stop)
    self._device()

  def _device(self, started=False, metered=False, network="wifi"):
    msg = messaging.new_message('deviceState', valid=True)
    msg.deviceState.started, msg.deviceState.networkMetered, msg.deviceState.networkType = started, metered, network
    self.sm.data['deviceState'] = msg.as_reader().deviceState
    self.sm.alive['deviceState'] = True

  def _gps(self, north, east=0.0, bearing=0.0, speed=15.0):
    msg = messaging.new_message('gpsLocation', valid=True)
    gps = msg.gpsLocation
    gps.latitude, gps.longitude = at(north, east)
    gps.bearingDeg, gps.speed, gps.hasFix = bearing, speed, True
    self.sm.data['gpsLocation'] = msg.as_reader().gpsLocation
    self.sm.valid['gpsLocation'] = True
    self.sm.recv_time['gpsLocation'] = self.now

  def _mapd(self):
    return MapD(self.store, Params())

  def test_only_downloads_parked_on_free_wifi(self):
    self.server.put(self.area, self.good)
    self.store.save_position(LAT, LON)
    for state in ({'started': True}, {'metered': True}, {'network': "none"}):
      self._device(**state)
      mapd = self._mapd()
      with patch.object(self.sm, "update"):
        mapd.park(self.sm, lambda: None)
      self.assertEqual(0, mapd.ready)
    self._device()
    mapd = self._mapd()
    with patch.object(self.sm, "update"):
      for _ in range(mapd.needed):
        mapd.park(self.sm, lambda: None)
    self.assertEqual((mapd.needed, True), (mapd.ready, self.store.has(self.area)))

  def test_waits_after_a_failure(self):
    self.store.save_position(LAT, LON)
    mapd = self._mapd()
    with patch.object(self.store, "download", return_value=False) as download:
      for rounds in (1, 2):
        for _ in range(100):
          mapd.park(self.sm, lambda: None)
        self.assertEqual(rounds * mapd.needed, download.call_count)
        self.now += 301

  def test_an_area_that_always_fails_does_not_hold_up_the_others(self):
    self.store.save_position(LAT, LON)
    self.server.put(self.area, b"", status=403)
    mapd = self._mapd()
    with patch.object(self.sm, "update"):
      for _ in range(mapd.needed):
        mapd.park(self.sm, lambda: None)
    self.assertEqual(mapd.needed - 1, mapd.ready)

  def test_an_error_does_not_end_it(self):
    self.server.put(self.area, self.good)
    self._download()
    self._device(started=True)
    mapd = self._mapd()
    self._gps(0)
    with patch.object(mapd.matcher, "update", side_effect=ValueError):
      mapd.step(self.sm, lambda: None)
    self.assertFalse(mapd.message().speedLimitMap.tileLoaded)
    self._gps(-900)
    mapd.step(self.sm, lambda: None)
    self.assertFalse(mapd.message().speedLimitMap.tileLoaded)
    self._gps(1200)  # far enough from the bad spot to try again
    mapd.step(self.sm, lambda: None)
    self.assertTrue(mapd.message().speedLimitMap.tileLoaded)

  def test_nothing_to_do_without_a_position(self):
    Params().remove("LastGPSPosition")
    mapd = self._mapd()
    mapd.park(self.sm, lambda: None)
    self.assertEqual(0, mapd.message().speedLimitMap.areasNeeded)

  def test_first_position_comes_from_openpilot(self):
    msg = messaging.new_message('gpsLocationExternal')
    msg.gpsLocationExternal.latitude, msg.gpsLocationExternal.longitude = LAT, LON
    Params().put("LastGPSPosition", msg.to_bytes(), block=True)
    self.addCleanup(Params().remove, "LastGPSPosition")
    self.assertEqual((LAT, LON), self._mapd().position)

  def test_drive(self):
    self.server.put(self.area, self.good)
    self._download()
    mapd = self._mapd()
    self._gps(0)
    mapd.drive(self.sm)
    out = mapd.message().speedLimitMap
    self.assertEqual((True, True, "Main Street", False), (out.onRoad, out.tileLoaded, out.roadName, out.onFreeway))
    self.assertAlmostEqual(40 * MPH, out.speedLimit, places=4)
    self.assertEqual(at(0, 0), self.store.load_position())

    # a short tunnel, then a long one
    self.now += 8
    mapd.drive(self.sm)
    self.assertTrue(mapd.message().speedLimitMap.onRoad)
    self.now += 8
    mapd.drive(self.sm)
    self.assertFalse(mapd.message().speedLimitMap.onRoad)

  def test_drive_without_a_map(self):
    mapd = self._mapd()
    with patch.object(self.store, "load", wraps=self.store.load) as load:
      for i in range(10):
        self._gps(i * 7)
        mapd.drive(self.sm)
      self.assertEqual(1, load.call_count)
      self._gps(3000)
      mapd.drive(self.sm)
      self.assertEqual(2, load.call_count)
    out = mapd.message().speedLimitMap
    self.assertEqual((False, False, 0.0), (out.onRoad, out.tileLoaded, out.speedLimit))

  def test_broken_tile(self):
    self.server.put(self.area, archive({tile_name(LAT, LON): os.urandom(500)}))
    self._download()
    mapd = self._mapd()
    self._gps(0)
    mapd.drive(self.sm)
    self.assertFalse(mapd.message().speedLimitMap.tileLoaded)


if __name__ == "__main__":
  unittest.main()
