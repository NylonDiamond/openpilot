"""Speed limits from OpenStreetMap, as files on the device.

pfeiferj's mapd project packs the map into areas of 2 x 2 degrees and refreshes them about weekly.
Each area is one archive with 64 tiles of a quarter degree. This keeps the areas around the car on
the device, so driving needs no connection. Only the 2 degree square is ever asked for, which is
all the server learns about where the car is.
"""

import json
import math
import os
import re
import shutil
import tarfile
import time
import zlib
from collections.abc import Callable
from contextlib import suppress
from functools import cache
from pathlib import Path

import capnp
import requests

from openpilot.common.hardware import PC
from openpilot.common.hardware.hw import Paths
from openpilot.common.swaglog import cloudlog
from openpilot.common.time_helpers import system_time_valid

BASE_URL = "https://map-data.pfeifer.dev/offline"
AREA_DEGREES = 2
TILE_DEGREES = 0.25
RADIUS = 160_000.0  # m, how far around the car the map has to reach
METERS_PER_DEGREE = 111_320.0

MAX_AGE = 7 * 24 * 3600  # s, download an area again after this. the server has new ones about as often
KEEP_AGE = 90 * 24 * 3600  # s, how long an area outlives the last time the car was near it
MIN_FREE_BYTES = 5 * 1024 ** 3
MAX_TILE_BYTES = 64 * 1024 ** 2  # the biggest today is 8 MB
CHUNK = 256 * 1024
TIMEOUT = 10  # s

TILE_NAME = re.compile(r"-?\d+\.\d{6}(_-?\d+\.\d{6}){3}")

type Area = tuple[int, int]  # the south west corner


class Canceled(Exception):
  pass


def default_root() -> Path:
  return Path(Paths.comma_home()) / "speed_limit_maps" if PC else Path("/data/media/0/speed_limit_maps")


@cache
def _schema():
  # not through openpilot.cereal, these are files and never messages
  capnp.remove_import_hook()
  return capnp.load(str(Path(__file__).parent / "offline_map.capnp"))


def area_of(latitude: float, longitude: float) -> Area:
  return (math.floor(latitude / AREA_DEGREES) * AREA_DEGREES, math.floor(longitude / AREA_DEGREES) * AREA_DEGREES)


def areas_around(latitude: float, longitude: float, radius: float = RADIUS) -> list[Area]:
  """The areas within `radius`, the one the car is in first."""
  d_lat = radius / METERS_PER_DEGREE
  d_lon = d_lat / max(math.cos(math.radians(latitude)), 0.1)
  south, west = area_of(latitude - d_lat, longitude - d_lon)
  north, east = area_of(latitude + d_lat, longitude + d_lon)
  areas = [(lat, lon) for lat in range(south, north + 1, AREA_DEGREES) for lon in range(west, east + 1, AREA_DEGREES)
           if -90 <= lat < 90]
  areas.sort(key=lambda a: math.hypot(a[0] + 1 - latitude, a[1] + 1 - longitude))
  home = area_of(latitude, longitude)
  areas.remove(home)
  return [home, *((lat, (lon + 180) % 360 - 180) for lat, lon in areas)]


def tile_name(latitude: float, longitude: float) -> str:
  south, west = (math.floor(x / TILE_DEGREES) * TILE_DEGREES for x in (latitude, longitude))
  return f"{south:.6f}_{west:.6f}_{south + TILE_DEGREES:.6f}_{west + TILE_DEGREES:.6f}"


class MapStore:
  def __init__(self, root: Path | None = None):
    self.root = root or default_root()

  # where the car was last, so a device that is parked indoors knows what to download

  def save_position(self, latitude: float, longitude: float) -> None:
    self.root.mkdir(parents=True, exist_ok=True)
    tmp = self.root / "position.tmp"
    tmp.write_text(json.dumps([latitude, longitude]))
    os.replace(tmp, self.root / "position.json")

  def load_position(self) -> tuple[float, float] | None:
    try:
      latitude, longitude = map(float, json.loads((self.root / "position.json").read_text()))
      return (latitude, longitude) if math.isfinite(latitude) and math.isfinite(longitude) else None
    except (OSError, ValueError, TypeError):
      return None

  def _dir(self, area: Area) -> Path:
    return self.root / f"{area[0]}_{area[1]}"

  def has(self, area: Area) -> bool:
    return self._dir(area).is_dir()

  def _age(self, area: Area) -> float:
    return time.time() - self._dir(area).stat().st_mtime  # noqa: TID251

  def missing(self, areas: list[Area]) -> list[Area]:
    """What to download, the areas without any map first."""
    new = [a for a in areas if not self.has(a)]
    old = [a for a in areas if self.has(a) and self._age(a) > MAX_AGE] if system_time_valid() else []
    return new + old

  def load(self, latitude: float, longitude: float):
    """The tile for a position, or None without one."""
    path = self._dir(area_of(latitude, longitude)) / tile_name(latitude, longitude)
    try:
      data = path.read_bytes()
    except OSError:
      return None
    return _schema().Offline.from_bytes_packed(data, traversal_limit_in_words=2 ** 40)

  def download(self, area: Area, canceled: Callable[[], bool]) -> bool:
    """Fetch one area and swap it in whole, so a broken download never replaces a good map."""
    archive, new = self.root / "download.tmp", self.root / "extract.tmp"
    try:
      self.root.mkdir(parents=True, exist_ok=True)
      if shutil.disk_usage(self.root).free < MIN_FREE_BYTES:
        cloudlog.warning("speed limit maps: not enough free space")
        return False
      self._clean(archive, new)
      new.mkdir()
      if self._fetch(f"{BASE_URL}/{area[0]}/{area[1]}.tar.gz", archive, canceled):
        self._extract(archive, new, canceled)
      elif self.has(area):
        os.utime(self._dir(area))  # gone from the server, so keep what we have and ask again later
        return True
      shutil.rmtree(self._dir(area), ignore_errors=True)
      os.utime(new)
      os.replace(new, self._dir(area))
      return True
    except Canceled:
      return False
    except (OSError, EOFError, ValueError, tarfile.TarError, zlib.error):
      cloudlog.exception("speed limit maps: download failed")
      return False
    finally:
      self._clean(archive, new)

  @staticmethod
  def _clean(archive: Path, new: Path) -> None:
    with suppress(OSError):
      archive.unlink(missing_ok=True)
    shutil.rmtree(new, ignore_errors=True)

  @staticmethod
  def _fetch(url: str, path: Path, canceled: Callable[[], bool]) -> bool:
    """False if the server has nothing there. Raises if the connection ends early."""
    with requests.get(url, stream=True, timeout=TIMEOUT, headers={"Accept-Encoding": "identity"}) as response:
      if response.status_code == 404:
        return False
      response.raise_for_status()
      with path.open("wb") as f:
        for chunk in response.iter_content(CHUNK):
          if canceled():
            raise Canceled
          f.write(chunk)
    return True

  @staticmethod
  def _extract(archive: Path, into: Path, canceled: Callable[[], bool]) -> None:
    # nothing in the archive picks where it is written: only names that look like a tile's are used
    found = False
    with tarfile.open(archive, "r:gz") as tar:
      for member in tar:
        if canceled():
          raise Canceled
        name = member.name.rsplit("/", 1)[-1]
        if not member.isfile() or not TILE_NAME.fullmatch(name):
          continue
        if member.size > MAX_TILE_BYTES:
          raise ValueError("map tile too big")
        data = tar.extractfile(member)
        assert data is not None
        (into / name).write_bytes(data.read())
        found = True
    if not found:
      raise ValueError("no map tiles in the archive")

  def prune(self, needed: list[Area]) -> None:
    """Forget areas the car has not been near for a while, such as those of a road trip."""
    if not system_time_valid():
      return
    for path in self.root.glob("*_*"):
      try:
        area = tuple(int(x) for x in path.name.split("_"))
        if path.is_dir() and area not in needed and time.time() - path.stat().st_mtime > KEEP_AGE:  # noqa: TID251
          shutil.rmtree(path)
      except (OSError, ValueError):
        pass
