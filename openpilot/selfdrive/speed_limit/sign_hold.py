"""Decides how long a speed limit sign still counts after the car has passed it.

The reader lets go of a limit by itself after a turn onto another road, or when the map says the
road's name changed. On its own it would keep a limit through a gentle freeway exit, and for as long
as no other sign comes along. The rules here cover those. Dropping a limit early only blanks a
number or shows the map's, while keeping one too long shows a wrong number, so they lean that way.
"""

from dataclasses import dataclass

# signs repeat after every larger junction, so this far without one means it was probably missed
MAX_DISTANCE = 8000.0  # m
# the map puts a change of limit near the sign rather than at it. one this close belongs to the sign
# unless the map already agreed with it, since then it is the next zone
SETTLE_DISTANCE = 400.0  # m
# the map can pick the ramp beside the freeway for a moment
FREEWAY_CHANGE_TIME = 3.0  # s


@dataclass
class MapRoad:
  limit: float  # m/s, 0 if unknown
  on_freeway: bool


class SignHold:
  def __init__(self):
    self._limit = 0.0
    self._dropped = False
    self._distance = 0.0
    self._map_limit = 0.0
    self._map_agreed = False
    self._on_freeway: bool | None = None
    self._freeway_changed_for = 0.0

  def _start(self, limit: float) -> None:
    self._limit = limit
    self._dropped = False
    self._distance = 0.0
    self._map_limit = 0.0
    self._map_agreed = False
    self._on_freeway = None
    self._freeway_changed_for = 0.0

  def update(self, limit: float, sign_in_view: bool, v_ego: float, dt: float, road: MapRoad | None) -> float:
    """The limit to show in m/s, or 0. `limit` is what the reader holds and `road` what the map knows, if anything."""
    if limit <= 0 or sign_in_view or abs(limit - self._limit) > 0.5:
      self._start(limit)
    self._distance += max(v_ego, 0.0) * dt

    if self._distance > MAX_DISTANCE or (road is not None and self._road_changed(road, dt)):
      self._dropped = True
    return 0.0 if self._dropped else self._limit

  def _road_changed(self, road: MapRoad, dt: float) -> bool:
    if self._on_freeway is None:
      self._on_freeway = road.on_freeway
    self._freeway_changed_for = self._freeway_changed_for + dt if road.on_freeway != self._on_freeway else 0.0
    if self._freeway_changed_for >= FREEWAY_CHANGE_TIME:
      return True

    if road.limit > 0:
      if abs(road.limit - self._limit) < 0.5:
        self._map_agreed = True
        self._map_limit = road.limit
      elif not self._map_agreed and (self._distance < SETTLE_DISTANCE or self._map_limit <= 0):
        self._map_limit = road.limit
      elif abs(road.limit - self._map_limit) > 0.5:
        return True  # the map entered another zone and no sign was read for it
    return False
