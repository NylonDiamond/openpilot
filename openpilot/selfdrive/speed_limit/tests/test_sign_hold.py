import unittest

from openpilot.selfdrive.speed_limit.sign_hold import FREEWAY_CHANGE_TIME, MAX_DISTANCE, SETTLE_DISTANCE, MapRoad, SignHold

DT = 0.5
V = 20.0
MPH = 0.44704


class TestSignHold(unittest.TestCase):
  def setUp(self):
    self.hold = SignHold()

  def _drive(self, distance, limit=45 * MPH, in_view=False, road=None):
    out = None
    for _ in range(max(1, round(distance / (V * DT)))):
      out = self.hold.update(limit, in_view, V, DT, road)
    return out

  def test_nothing_without_a_sign(self):
    self.assertEqual(0, self._drive(100, limit=0))

  def test_holds_and_then_expires(self):
    self.assertAlmostEqual(45 * MPH, self._drive(MAX_DISTANCE - 50))
    self.assertEqual(0, self._drive(100))
    self.assertEqual(0, self._drive(1000))

  def test_same_sign_again_starts_over(self):
    self._drive(MAX_DISTANCE + 100)
    self.assertAlmostEqual(45 * MPH, self._drive(10, in_view=True))
    self.assertAlmostEqual(45 * MPH, self._drive(MAX_DISTANCE - 50))

  def test_new_number_starts_over(self):
    self._drive(MAX_DISTANCE + 100)
    self.assertAlmostEqual(30 * MPH, self._drive(10, limit=30 * MPH))

  def test_standing_still_does_not_expire(self):
    self._drive(10)
    for _ in range(100_000):
      out = self.hold.update(45 * MPH, False, 0.0, DT, None)
    self.assertAlmostEqual(45 * MPH, out)

  def test_dropped_after_leaving_the_freeway(self):
    freeway, ramp = MapRoad(65 * MPH, True), MapRoad(0, False)
    self._drive(2000, limit=65 * MPH, road=freeway)
    self.assertAlmostEqual(65 * MPH, self._drive(V * (FREEWAY_CHANGE_TIME - DT), limit=65 * MPH, road=ramp))
    self.assertEqual(0, self._drive(V * DT, limit=65 * MPH, road=ramp))

  def test_dropped_on_an_exit_right_after_the_sign(self):
    self._drive(100, limit=65 * MPH, road=MapRoad(65 * MPH, True))
    self.assertEqual(0, self._drive(100, limit=65 * MPH, road=MapRoad(0, False)))

  def test_dropped_after_joining_the_freeway(self):
    self._drive(1000, road=MapRoad(45 * MPH, False))
    self.assertEqual(0, self._drive(100, road=MapRoad(65 * MPH, True)))

  def test_one_wrong_match_is_ignored(self):
    freeway = MapRoad(65 * MPH, True)
    self._drive(1000, limit=65 * MPH, road=freeway)
    for _ in range(20):
      self.assertAlmostEqual(65 * MPH, self._drive(V * DT, limit=65 * MPH, road=MapRoad(0, False)))
      self.assertAlmostEqual(65 * MPH, self._drive(V * DT, limit=65 * MPH, road=freeway))

  def test_map_that_is_simply_wrong_does_not_matter(self):
    self.assertAlmostEqual(45 * MPH, self._drive(5000, road=MapRoad(50 * MPH, False)))

  def test_map_zone_change_without_a_sign(self):
    self._drive(1000, road=MapRoad(45 * MPH, False))
    self.assertAlmostEqual(45 * MPH, self._drive(500, road=MapRoad(0, False)))  # a gap in the map
    self.assertEqual(0, self._drive(10, road=MapRoad(30 * MPH, False)))

  def test_map_zone_change_just_after_the_sign_belongs_to_it(self):
    self._drive(1000, limit=30 * MPH, road=MapRoad(30 * MPH, False))
    self._drive(SETTLE_DISTANCE / 2, road=MapRoad(30 * MPH, False))
    self.assertAlmostEqual(45 * MPH, self._drive(3000, road=MapRoad(50 * MPH, False)))

  def test_next_zone_right_after_a_sign_the_map_agreed_with(self):
    self._drive(300, road=MapRoad(45 * MPH, False))
    self.assertEqual(0, self._drive(10, road=MapRoad(30 * MPH, False)))

  def test_map_catching_up_with_the_sign(self):
    self._drive(1000, road=MapRoad(30 * MPH, False))
    self.assertAlmostEqual(45 * MPH, self._drive(1000, road=MapRoad(45 * MPH, False)))


if __name__ == "__main__":
  unittest.main()
