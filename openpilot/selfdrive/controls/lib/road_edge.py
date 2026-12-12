"""
Road edge detection for lane changes.

Adapted from sunnypilot's RoadEdgeLaneChangeController (openpilot/sunnypilot/selfdrive/controls/lib/relc.py).
Copyright (c) 2021-, rav4kumar, sunnypilot, and a number of other contributors.
Licensed under the MIT License.

The model already reports where the road ends. This reads that, one side at a time, and says
whether the side is a road edge rather than another lane: a confident edge, no lane line beyond
the one we are next to, and the edge close enough that there is no lane's width of road before it.
It only reports. desire_helper decides what an edge on the signalled side does to a lane change.
"""
import numpy as np

from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL

# the outer lane line, the far side of the next lane over, below this means there is no next lane
NEARSIDE_PROB = 0.2
# 1 - roadEdgeStd above this counts as a confident edge, the same scale the UI draws edges with
EDGE_PROB = 0.35
# an edge has to hold this long before it blocks, so a gore point or a gap in a barrier does not
EDGE_REACTION_TIME = 1.0
# and has to be gone this long before it stops blocking, so it does not flicker in and out
EDGE_CLEAR_TIME = 0.3
# below this lane changes are not offered at all, see LANE_CHANGE_SPEED_MIN
MIN_SPEED = 20 * CV.MPH_TO_MS
# meters from the camera to the side of the car
VEHICLE_EDGE_MARGIN = 1.08
# meters. less road than this between the car's side and the edge is not room for a lane
EDGE_CLEARANCE = 3.7


class _Side:
  def __init__(self):
    self.detected = False
    self.edge_timer = 0.0
    self.clear_timer = 0.0

  def update(self, condition: bool) -> bool:
    if condition:
      self.edge_timer = min(self.edge_timer + DT_MDL, EDGE_REACTION_TIME + EDGE_CLEAR_TIME)
      self.clear_timer = 0.0
      if self.edge_timer > EDGE_REACTION_TIME:
        self.detected = True
    else:
      self.clear_timer += DT_MDL
      if self.clear_timer > EDGE_CLEAR_TIME:
        self.edge_timer = 0.0
        self.detected = False
    return self.detected


class RoadEdgeDetector:
  def __init__(self):
    self.enabled = True
    self.left = _Side()
    self.right = _Side()

  @property
  def left_detected(self) -> bool:
    return self.left.detected

  @property
  def right_detected(self) -> bool:
    return self.right.detected

  def reset(self) -> None:
    self.left = _Side()
    self.right = _Side()

  def update(self, road_edge_stds, lane_line_probs, road_edge_y0: tuple[float, float] | None, v_ego: float) -> tuple[bool, bool]:
    """road_edge_y0 is each edge's lateral position at the car, or None when the model gave no edge points."""
    if not self.enabled or v_ego < MIN_SPEED or len(road_edge_stds) < 2 or len(lane_line_probs) < 4:
      self.reset()
      return False, False

    left_edge_prob = float(np.clip(1.0 - road_edge_stds[0], 0.0, 1.0))
    right_edge_prob = float(np.clip(1.0 - road_edge_stds[1], 0.0, 1.0))

    if road_edge_y0 is not None:
      left_clearance = abs(road_edge_y0[0]) - VEHICLE_EDGE_MARGIN
      right_clearance = abs(road_edge_y0[1]) - VEHICLE_EDGE_MARGIN
    else:
      left_clearance = right_clearance = 0.0

    left = self.left.update(left_edge_prob > EDGE_PROB and lane_line_probs[0] < NEARSIDE_PROB and left_clearance < EDGE_CLEARANCE)
    right = self.right.update(right_edge_prob > EDGE_PROB and lane_line_probs[3] < NEARSIDE_PROB and right_clearance < EDGE_CLEARANCE)
    return left, right

  def update_from_model(self, model_v2, v_ego: float) -> tuple[bool, bool]:
    edges = model_v2.roadEdges
    y0 = (edges[0].y[0], edges[1].y[0]) if len(edges) == 2 and len(edges[0].y) and len(edges[1].y) else None
    return self.update(list(model_v2.roadEdgeStds), list(model_v2.laneLineProbs), y0, v_ego)
