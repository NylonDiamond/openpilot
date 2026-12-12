import unittest

from openpilot.common.constants import CV
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib.road_edge import RoadEdgeDetector, EDGE_REACTION_TIME, EDGE_CLEAR_TIME, MIN_SPEED

HIGHWAY = 65 * CV.MPH_TO_MS
# the car in the right lane of a two lane road: a lane line two lanes over on the left, nothing
# beyond the right line, and the right edge just past the shoulder
RIGHT_LANE = {'road_edge_stds': [0.9, 0.2], 'lane_line_probs': [0.9, 0.95, 0.95, 0.05], 'road_edge_y0': (-7.0, 2.8)}
MIDDLE_LANE = {'road_edge_stds': [0.9, 0.9], 'lane_line_probs': [0.9, 0.95, 0.95, 0.9], 'road_edge_y0': (-7.0, 7.0)}


def steps(seconds):
  return int(round(seconds / DT_MDL))


class TestRoadEdge(unittest.TestCase):
  def setUp(self):
    self.det = RoadEdgeDetector()

  def run_for(self, seconds, v=HIGHWAY, **scene):
    out = (False, False)
    for _ in range(steps(seconds)):
      out = self.det.update(scene['road_edge_stds'], scene['lane_line_probs'], scene['road_edge_y0'], v)
    return out

  def test_edge_on_the_right_only(self):
    self.assertEqual(self.run_for(2.0, **RIGHT_LANE), (False, True))

  def test_no_edge_with_a_lane_either_side(self):
    self.assertEqual(self.run_for(5.0, **MIDDLE_LANE), (False, False))

  def test_needs_a_full_reaction_time(self):
    self.assertEqual(self.run_for(EDGE_REACTION_TIME - 0.1, **RIGHT_LANE), (False, False))
    self.assertEqual(self.run_for(0.2, **RIGHT_LANE), (False, True))

  def test_a_lane_beyond_means_no_edge(self):
    # the edge is confident, but there is a whole lane line out past it
    scene = dict(RIGHT_LANE, lane_line_probs=[0.9, 0.95, 0.95, 0.9])
    self.assertEqual(self.run_for(2.0, **scene), (False, False))

  def test_a_far_edge_is_room_for_a_lane(self):
    scene = dict(RIGHT_LANE, road_edge_y0=(-7.0, 6.0))
    self.assertEqual(self.run_for(2.0, **scene), (False, False))

  def test_clears_after_the_clear_time(self):
    self.run_for(2.0, **RIGHT_LANE)
    self.assertEqual(self.run_for(EDGE_CLEAR_TIME - 0.1, **MIDDLE_LANE), (False, True))
    self.assertEqual(self.run_for(0.2, **MIDDLE_LANE), (False, False))

  def test_a_blip_does_not_clear_it(self):
    self.run_for(2.0, **RIGHT_LANE)
    self.run_for(0.1, **MIDDLE_LANE)
    self.assertEqual(self.run_for(DT_MDL, **RIGHT_LANE), (False, True))

  def test_below_min_speed_reports_nothing(self):
    self.assertEqual(self.run_for(3.0, v=MIN_SPEED - 0.5, **RIGHT_LANE), (False, False))

  def test_disabled_reports_nothing(self):
    self.det.enabled = False
    self.assertEqual(self.run_for(3.0, **RIGHT_LANE), (False, False))

  def test_no_edge_points_counts_as_close(self):
    # sunnypilot's choice: with no position the clearance check passes and the rest decides
    scene = dict(RIGHT_LANE, road_edge_y0=None)
    self.assertEqual(self.run_for(2.0, **scene), (False, True))


if __name__ == "__main__":
  unittest.main()
