import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import raylib_nb as rl

from openpilot.selfdrive.ui.onroad import glow
from openpilot.selfdrive.ui.onroad.augmented_road_view import BORDER_COLORS
from openpilot.selfdrive.ui.ui_state import UIStatus

W, H = 2100.0, 1020.0
RECT = rl.Rectangle(30.0, 30.0, W, H)
# x forward, y right, z down, seen by a level camera 1.2 m up
CAMERA = np.array([[W / 2, 2000.0, 0.0], [H / 2, 0.0, 2000.0], [1.0, 0.0, 0.0]])


def straight_line(y):
  x = np.linspace(0, 100, 33)
  return np.stack([x, np.full_like(x, y), np.full_like(x, 1.2)], axis=1)


def rgb(color):
  return color.r, color.g, color.b


class TestBorderGlow(unittest.TestCase):
  def setUp(self):
    self.drawn = []
    self.ui_state = SimpleNamespace(show_border_glow=True, status=UIStatus.ENGAGED)
    for p in (patch.object(glow, "ui_state", self.ui_state),
              patch.object(glow.BorderGlow, "_paste", lambda _, rect, color: self.drawn.append(color))):
      p.start()
      self.addCleanup(p.stop)
    self.glow = glow.BorderGlow()

  def _run(self, frames=200):
    self.drawn.clear()
    for _ in range(frames):
      self.glow.draw(RECT, 61.0)

  def test_lit_only_while_engaged(self):
    self._run()
    self.assertEqual((*rgb(glow.ENGAGED_COLOR), glow.BORDER_ALPHA), (*rgb(self.drawn[-1]), self.drawn[-1].a))
    for status in (UIStatus.DISENGAGED, UIStatus.OVERRIDE):
      self.ui_state.status = UIStatus.ENGAGED
      self._run()
      self.ui_state.status = status
      # the border itself says so at once, it does not wait for the glow to fade
      self.assertEqual(rgb(BORDER_COLORS[status]), rgb(self.glow.border_color(BORDER_COLORS[status])))
      self._run()
      self._run(1)
      self.assertEqual([], self.drawn)

  def test_setting_off_is_the_stock_border(self):
    self.ui_state.show_border_glow = False
    self._run()
    self.assertEqual([], self.drawn)
    stock = BORDER_COLORS[UIStatus.ENGAGED]
    self.assertEqual(rgb(stock), rgb(self.glow.border_color(stock)))

  def test_glow_fades_inward_all_the_way_around(self):
    w, h = int(W), int(H)
    screen = np.zeros((h, w), np.uint8)
    painted = np.zeros((h, w), np.uint8)
    for x, y, patch_ in glow.border_patches(w, h, 61.2):
      ph, pw = patch_.shape
      screen[y:y + ph, x:x + pw] = patch_
      painted[y:y + ph, x:x + pw] += 1
    self.assertEqual(1, painted.max())  # pieces that overlap would show as a bright patch
    np.testing.assert_array_equal(screen, screen[::-1])
    np.testing.assert_array_equal(screen, screen[:, ::-1])
    self.assertGreater(screen[0, w // 2], 245)
    self.assertGreater(screen[h // 2, 0], 245)
    self.assertEqual(255, screen[0, 0])
    self.assertEqual(0, screen[glow.BORDER_DEPTH:-glow.BORDER_DEPTH, w // 2].max())
    # no seam where a corner meets a side, and it only ever gets dimmer on the way in
    self.assertLess(np.abs(np.diff(screen.astype(int), axis=1)).max(), 12)
    for inward in (screen[:h // 2, w // 2], screen[h // 2, :w // 2], screen[np.arange(300), np.arange(300)]):
      self.assertLessEqual(np.diff(inward.astype(int)).max(), 0)


class TestBlindSpotGlow(unittest.TestCase):
  def setUp(self):
    self.drawn = []
    self.car_state = SimpleNamespace(leftBlindspot=False, rightBlindspot=False)
    self.ui_state = SimpleNamespace(show_blind_spot_glow=True, sm={'carState': self.car_state})
    for p in (patch.object(glow, "ui_state", self.ui_state),
              patch.object(glow, "draw_polygon", lambda _, points, gradient: self.drawn.append((points, gradient)))):
      p.start()
      self.addCleanup(p.stop)
    self.glow = glow.BlindSpotGlow()

  def _run(self, frames=60):
    self.drawn.clear()
    for _ in range(frames):
      self.glow.draw(RECT, straight_line(-1.8), straight_line(1.8), CAMERA)

  def test_nothing_there(self):
    self._run()
    self.assertEqual([], self.drawn)

  def test_lights_its_own_side_away_from_the_car(self):
    for left, side in ((True, -1), (False, 1)):
      with self.subTest(left=left):
        self.car_state.leftBlindspot, self.car_state.rightBlindspot = left, not left
        self._run()
        self._run(1)
        self.assertEqual(glow.BLIND_SPOT_STRIPS, len(self.drawn))
        nearest = [np.abs(points[:, 0] - W / 2).min() for points, _ in self.drawn]
        self.assertTrue(all((points[:, 0] - W / 2).min() * side > 0 or side < 0 for points, _ in self.drawn))
        self.assertTrue(all((points[:, 0] - W / 2).max() * side > 0 or side > 0 for points, _ in self.drawn))
        self.assertEqual(sorted(nearest), nearest)
        strengths = [gradient.colors[0].a for _, gradient in self.drawn]
        self.assertEqual(sorted(strengths, reverse=True), strengths)  # brightest on the line
        self.assertAlmostEqual(glow.BLIND_SPOT_ALPHA, strengths[0], delta=2)
        self.assertTrue(all(gradient.colors[-1].a == 0 for _, gradient in self.drawn))

  def test_setting_off(self):
    self.car_state.leftBlindspot = True
    self.ui_state.show_blind_spot_glow = False
    self._run()
    self.assertEqual([], self.drawn)

  def test_no_lane_lines_yet(self):
    self.car_state.leftBlindspot = self.car_state.rightBlindspot = True
    for _ in range(60):
      self.glow.draw(RECT, np.empty((0, 3)), np.empty((0, 3)), CAMERA)
    self.assertEqual([], self.drawn)


if __name__ == "__main__":
  unittest.main()
