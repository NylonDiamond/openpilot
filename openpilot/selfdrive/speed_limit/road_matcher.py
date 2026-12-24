"""Finds the road the car is on in a map tile, from GPS alone.

Every road near the fix gets a cost out of how far away it is and how far off its direction is. The
road the car was already on, and roads that continue it, get a head start, which is what keeps an
overpass or a street beside the freeway from taking over. A new road also has to win a few times in
a row while the old one still fits.
"""

import math
from dataclasses import dataclass

import numpy as np

METERS_PER_DEGREE = 111_320.0
LANE_WIDTH = 3.7  # m
MIN_ACCURACY, MAX_ACCURACY = 5.0, 20.0  # m
MAX_ANGLE = math.radians(45)
# GPS has no heading to speak of below this, so the car just stays on the road it was on
MIN_SPEED = 2.0  # m/s

SAME_ROAD_BONUS = 0.5
SAME_NAME_BONUS = 0.25
CONNECTED_BONUS = 0.25
SWITCH_COUNT = 3

MIN_LIMIT, MAX_LIMIT = 2.0, 40.0  # m/s, anything else in the map is a typo


@dataclass
class Road:
  id: int
  name: str
  ref: str
  nodes: np.ndarray  # latitude, longitude
  one_way: bool
  lanes: int
  highway_class: str
  limit: float
  limit_forward: float
  limit_backward: float

  @classmethod
  def from_way(cls, way) -> 'Road':
    return cls(way.id, way.name, way.ref, np.array([(n.latitude, n.longitude) for n in way.nodes], np.float64).reshape(-1, 2),
               way.oneWay, way.lanes, str(way.highwayClass), way.maxSpeed, way.maxSpeedForward, way.maxSpeedBackward)

  def limit_for(self, forward: bool) -> float:
    limit = (self.limit_forward if forward else self.limit_backward) or self.limit
    return limit if MIN_LIMIT <= limit <= MAX_LIMIT else 0.0

  def shares_name(self, other: 'Road') -> bool:
    return bool((self.name and self.name == other.name) or (self.ref and self.ref == other.ref))

  def touches(self, other: 'Road') -> bool:
    ends, other_ends = self.nodes[[0, -1]], other.nodes[[0, -1]]
    return bool((np.abs(ends[:, None] - other_ends[None]).max(axis=2) < 1e-6).any())


@dataclass
class Match:
  road: Road
  forward: bool
  cost: float

  @property
  def limit(self) -> float:
    return self.road.limit_for(self.forward)

  @property
  def on_freeway(self) -> bool:
    return self.road.highway_class == "motorway"


class Tile:
  def __init__(self, offline):
    self.south, self.west, self.north, self.east = offline.minLat, offline.minLon, offline.maxLat, offline.maxLon
    self._ways = offline.ways
    # only the outlines up front. a road is read the first time the car gets near it
    self._boxes = np.array([(w.minLat, w.minLon, w.maxLat, w.maxLon) for w in self._ways], np.float64).reshape(-1, 4)
    self._roads: dict[int, Road] = {}

  def contains(self, latitude: float, longitude: float) -> bool:
    return self.south <= latitude < self.north and self.west <= longitude < self.east

  def near(self, latitude: float, longitude: float, radius: float) -> list[Road]:
    d_lat = radius / METERS_PER_DEGREE
    d_lon = d_lat / max(math.cos(math.radians(latitude)), 0.1)
    b = self._boxes
    hits = np.flatnonzero((b[:, 0] - d_lat <= latitude) & (latitude <= b[:, 2] + d_lat) &
                          (b[:, 1] - d_lon <= longitude) & (longitude <= b[:, 3] + d_lon))
    for i in hits:
      if int(i) not in self._roads:
        self._roads[int(i)] = Road.from_way(self._ways[int(i)])
    return [road for i in hits if len((road := self._roads[int(i)]).nodes) >= 2]


def tolerance(road: Road, accuracy: float) -> float:
  # the map draws a line down the middle, and the car may be in the outermost lane
  return min(max(accuracy, MIN_ACCURACY), MAX_ACCURACY) + 0.75 * (road.lanes or 2) * LANE_WIDTH


def fit(road: Road, latitude: float, longitude: float, bearing: float, accuracy: float) -> Match | None:
  """How well a road fits a GPS fix with `bearing` in radians, or None if it does not."""
  scale = np.array([METERS_PER_DEGREE, METERS_PER_DEGREE * math.cos(math.radians(latitude))])
  points = (road.nodes - (latitude, longitude)) * scale  # north, east in meters from the car
  start, step = points[:-1], np.diff(points, axis=0)
  t = np.clip(-(start * step).sum(axis=1) / np.maximum((step ** 2).sum(axis=1), 1e-9), 0.0, 1.0)
  distances = np.hypot(*(start + t[:, None] * step).T)
  nearest = int(np.argmin(distances))

  distance = float(distances[nearest]) / tolerance(road, accuracy)
  if distance > 1.0:
    return None

  off = (math.atan2(step[nearest, 1], step[nearest, 0]) - bearing + math.pi) % (2 * math.pi) - math.pi
  forward = abs(off) <= math.pi / 2
  if not forward and road.one_way:
    return None
  angle = abs(off) if forward else math.pi - abs(off)
  if angle > MAX_ANGLE:
    return None
  return Match(road, forward, distance + angle / MAX_ANGLE)


class RoadMatcher:
  def __init__(self):
    self.match: Match | None = None
    self._challenger = 0
    self._challenger_count = 0

  def reset(self) -> None:
    self.match = None
    self._challenger_count = 0

  def update(self, tile: Tile, latitude: float, longitude: float, bearing: float, accuracy: float, speed: float) -> Match | None:
    """`bearing` in degrees, `accuracy` in meters, `speed` in m/s."""
    if speed < MIN_SPEED:
      return self.match

    current: Match | None = None
    best: Match | None = None
    for road in tile.near(latitude, longitude, MAX_ACCURACY + 8 * LANE_WIDTH):
      match = fit(road, latitude, longitude, math.radians(bearing), accuracy)
      if match is None:
        continue
      if self.match is not None:
        if road.id == self.match.road.id:
          match.cost -= SAME_ROAD_BONUS
          current = match
        else:
          match.cost -= SAME_NAME_BONUS * road.shares_name(self.match.road) + CONNECTED_BONUS * road.touches(self.match.road)
      if best is None or match.cost < best.cost:
        best = match

    if best is not None and current is not None and best is not current:
      self._challenger_count = self._challenger_count + 1 if best.road.id == self._challenger else 1
      self._challenger = best.road.id
      if self._challenger_count < SWITCH_COUNT:
        best = current
      else:
        self._challenger_count = 0
    else:
      self._challenger_count = 0

    self.match = best
    return best
