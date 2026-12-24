import unittest

from openpilot.selfdrive.ui.onroad.following_gap import CLOSE_COLOR, HOLD_TIME, MAX_GAP, TOO_CLOSE_COLOR, GapFilter, gap_color
from openpilot.selfdrive.ui.onroad.hud_renderer import COLORS

V = 20.0


class TestFollowingGap(unittest.TestCase):
  def setUp(self):
    self.filter = GapFilter()
    self.now = 100.0

  def _drive(self, gap, seconds, v_ego=V):
    out = None
    for _ in range(max(1, round(seconds / 0.05))):
      self.now += 0.05
      out = self.filter.update(None if gap is None else gap * v_ego, v_ego, self.now)
    return out

  def test_shows_the_gap_right_away(self):
    self.assertAlmostEqual(2.0, self._drive(2.0, 0.05))

  def test_follows_a_change(self):
    self._drive(2.0, 1)
    self.assertGreater(self._drive(1.5, 0.1), 1.8)
    self.assertAlmostEqual(1.5, self._drive(1.5, 4), places=1)

  def test_noise_is_smoothed(self):
    self._drive(2.0, 1)
    for i in range(100):
      self.assertAlmostEqual(2.0, self._drive(2.0 + 0.15 * (-1) ** i, 0.05), delta=0.03)

  def test_another_car_moving_in_shows_at_once(self):
    self._drive(3.0, 1)
    self.assertAlmostEqual(1.2, self._drive(1.2, 0.05))

  def test_lead_lost(self):
    self._drive(2.0, 1)
    self.assertAlmostEqual(2.0, self._drive(None, HOLD_TIME - 0.1))
    self.assertIsNone(self._drive(None, 0.3))

  def test_nothing_when_slow_or_far(self):
    self.assertIsNone(self._drive(2.0, 1, v_ego=0.0))
    self.assertIsNone(self._drive(2.0, 1, v_ego=4.0))
    self.assertIsNone(self._drive(MAX_GAP + 1, 1))
    self._drive(2.0, 1)
    self.assertIsNone(self._drive(2.0, 0.05, v_ego=4.0))

  def test_colors(self):
    for gap, color in ((2.0, COLORS.WHITE), (1.5, COLORS.WHITE), (1.44, CLOSE_COLOR), (0.96, CLOSE_COLOR), (0.94, TOO_CLOSE_COLOR), (0.0, TOO_CLOSE_COLOR)):
      with self.subTest(gap):
        self.assertIs(color, gap_color(gap))


if __name__ == "__main__":
  unittest.main()
