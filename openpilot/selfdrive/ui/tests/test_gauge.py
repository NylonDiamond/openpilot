import itertools
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
import raylib_nb as rl

from openpilot.common.params import Params
from openpilot.selfdrive.ui.onroad import car_indicators, following_gap, gauge
from openpilot.selfdrive.ui.onroad.debug_panel import DebugPanel
from openpilot.selfdrive.ui.onroad.hud_renderer import HudRenderer
from openpilot.selfdrive.ui.onroad.save_button import SaveButton
from openpilot.selfdrive.ui.onroad.speed_limit_sign import OVER_SETTLE_TIME
from openpilot.selfdrive.ui.ui_state import UIStatus, ui_state
from openpilot.selfdrive.ui.widgets import settings_grid
from openpilot.system.ui.lib.application import gui_app

ROAD = rl.Rectangle(30, 30, 2100, 1020)
ROAD_WITH_SIDEBAR = rl.Rectangle(330, 30, 1800, 1020)
MPH = 0.44704


def box(rect):
  return rect.x, rect.y, rect.x + rect.width, rect.y + rect.height


class GaugeTest(unittest.TestCase):
  def setUp(self):
    settings = {"show_speed_gauge": True, "speed_limit_warning": 5, "is_metric": False, "status": UIStatus.ENGAGED,
                "show_following_gap": False, "show_confidence_ball": False}
    for name, value in settings.items():
      self._start(patch.object(ui_state, name, value))
    self._start(patch.object(gui_app, "font", return_value=None))

  def _start(self, p):
    self.addCleanup(p.stop)
    return p.start()


class TestSpeedGauge(GaugeTest):
  def setUp(self):
    super().setUp()
    self.now, self.limit = 100.0, None
    self.pasted, self.texts = [], {}
    self._start(patch.object(gauge, "current_limit", lambda: self.limit and (self.limit * MPH, "MAP")))
    self._start(patch.object(gauge.time, "monotonic", lambda: self.now))
    self._start(patch.object(gauge, "measure_text_cached", return_value=rl.Vector2(60, 40)))
    self._start(patch.object(gauge, "paste", lambda image, x, y, color: self.pasted.append((image, color))))
    self._start(patch.object(gauge.SpeedGauge, "_draw_text", lambda _, font, text, size, x, y, color: self.texts.update({text: color})))
    self.gauge = gauge.SpeedGauge()

  def _show(self, speed, limit=None, set_speed=None):
    self.limit = limit
    self.gauge.speed, self.gauge.is_cruise_set, self.gauge.set_speed = speed, set_speed is not None, set_speed or 0
    for _ in range(2):
      self.now += OVER_SETTLE_TIME + 0.1
      self.pasted.clear()
      self.texts.clear()
      self.gauge._render(ROAD)

  def _ring(self, speed):
    """The color in the middle of the ring where that speed is."""
    dial = self.pasted[0][0]
    angle = np.radians(gauge.speed_angle(speed))
    radius = gauge.RING_RADIUS - gauge.RING_WIDTH / 2
    x, y = (int(dial.shape[0] / 2 + radius * f(angle)) for f in (np.cos, np.sin))
    return tuple(int(c) for c in dial[y, x])

  def _assert_ring(self, colors):
    for speed, color in colors.items():
      with self.subTest(speed):
        if color is None:
          self.assertLess(self._ring(speed)[3], 200)  # just the empty track, which is see-through
        else:
          self.assertEqual((color.r, color.g, color.b, 255), self._ring(speed))

  @property
  def _sign(self):
    return self.pasted[1][1]

  def test_ring_fills_with_speed(self):
    green = gauge.ENGAGED_COLOR
    self._show(0)
    self._assert_ring({2: None, 45: None, 88: None})
    self._show(45)
    self._assert_ring({2: green, 44: green, 46: None, 88: None})
    self._show(130)
    self._assert_ring({2: green, 88: green})
    self._show(10)  # and empties again
    self._assert_ring({9: green, 11: None, 88: None})
    with patch.object(ui_state, "is_metric", True):
      self._show(70)
      self._assert_ring({69: green, 71: None, 138: None})
      self.assertIn("km/h", self.texts)

  def test_top_of_the_ring_is_half_its_range(self):
    self.assertEqual(270, gauge.speed_angle(45))
    with patch.object(ui_state, "is_metric", True):
      self.assertEqual(270, gauge.speed_angle(70))

  def test_green_only_while_engaged(self):
    self._show(45, set_speed=50)
    self._assert_ring({20: gauge.ENGAGED_COLOR})
    for status in (UIStatus.DISENGAGED, UIStatus.OVERRIDE):
      with self.subTest(status), patch.object(ui_state, "status", status):
        self._show(45, set_speed=50)
        self._assert_ring({20: gauge.IDLE_COLOR})
        self.assertIs(gauge.CRUISE_IDLE_COLOR, self.texts["50"])

  def test_red_from_the_limit_on_and_only_when_the_sign_is(self):
    green = gauge.ENGAGED_COLOR
    self._show(49, limit=45)
    self._assert_ring({43: green, 47.5: green, 51: None})
    self.assertIs(gauge.SIGN_COLOR, self._sign)
    self._show(60, limit=45)
    self._assert_ring({43: green, 47: gauge.OVER_COLOR, 59: gauge.OVER_COLOR, 61: None})
    self.assertIs(gauge.SIGN_OVER_COLOR, self._sign)
    with patch.object(ui_state, "speed_limit_warning", -1):
      self._show(60, limit=45)
      self._assert_ring({47: green, 59: green, 61: None})
      self.assertIs(gauge.SIGN_COLOR, self._sign)

  def test_limit_mark_is_at_the_limit(self):
    for limit in (15, 45, 75):
      self._show(30, limit=limit)
      self._assert_ring({limit: gauge.WHITE})
      self.assertIn(str(limit), self.texts)

  def test_no_limit_known(self):
    self._show(60)
    self._assert_ring({45: gauge.ENGAGED_COLOR})
    self.assertEqual(1, len(self.pasted))  # no sign
    self.assertEqual({"60", "mph"}, set(self.texts))

  def test_cruise_speed_only_when_set(self):
    self._show(44, set_speed=50)
    self.assertIs(gauge.CRUISE_COLOR, self.texts["50"])
    self._show(44)
    self.assertEqual({"44", "mph"}, set(self.texts))

  def test_setting_off_is_the_usual_speed(self):
    with patch.object(ui_state, "show_speed_gauge", False), patch.object(HudRenderer, "_render") as usual:
      self._show(44, limit=45, set_speed=50)
    usual.assert_called_with(ROAD)
    self.assertEqual(([], {}), (self.pasted, self.texts))

  def test_on_by_default(self):
    self.assertTrue(Params().get_default_value("ShowSpeedGauge"))


class TestShapes(GaugeTest):
  def test_dial_has_smooth_edges(self):
    dial = gauge.Dial()
    dial.update([(gauge.RING_START, 300, gauge.ENGAGED_COLOR)], None)
    across = dial.image[dial.size // 2, :dial.size // 2].astype(int)  # from the left edge to the middle
    self.assertEqual((0, gauge.DISC_COLOR.a), (across[0, 3], across[-1, 3]))
    alphas = across[:, 3].tolist()
    ring = [i for i, alpha in enumerate(alphas) if alpha == 255]
    self.assertAlmostEqual(gauge.RING_WIDTH, len(ring), delta=1)
    self.assertEqual(ring, list(range(ring[0], ring[-1] + 1)))
    # blit adds the colors on as they are, so where the picture is see-through they have to be weaker too
    self.assertEqual(0, dial.image[0, 0].max())
    self.assertTrue((dial.image[..., :3] <= dial.image[..., 3:]).all())

  def test_moving_a_little_ends_up_the_same_as_starting_there(self):
    moving = gauge.Dial()
    for speed, limit, warning in ((0, None, 5), (3, None, 5), (3.2, 40, 5), (39.8, 40, 5), (40.3, 40, 5), (52, 40, 5), (47, 40, 5),
                                  (41, 40, 5), (41, 65, 5), (88, 65, 5), (120, 65, 5), (89, 65, -1), (12, 65, -1), (0, 65, -1)):
      with self.subTest(speed=speed, limit=limit):
        over = limit is not None and warning >= 0 and speed >= limit + warning
        view = gauge.ring_parts(speed, limit, over), None if limit is None else gauge.speed_angle(limit)
        fresh = gauge.Dial()
        moving.update(*view)
        fresh.update(*view)
        np.testing.assert_array_equal(fresh.image, moving.image)

  def test_sign_has_smooth_edges(self):
    for mask in gauge.sign_masks():
      self.assertEqual((0, 255), (mask.min(), mask.max()))
      self.assertGreater(((mask > 0) & (mask < 255)).sum(), 10)
    face, line = gauge.sign_masks()
    self.assertEqual((gauge.SIGN_HEIGHT, gauge.SIGN_WIDTH), face.shape)
    # the line is all the way around, and nowhere near the numbers
    self.assertEqual([255] * 4, [line[8, 59], line[-9, 59], line[72, 8], line[72, -9]])
    self.assertEqual(0, line[20:-20, 20:-20].max())


class TestLayout(GaugeTest):
  def _positions(self, road):
    """Everything that can be on the screen at once with the gauge on, by name."""
    x, y = road.x + gauge.CENTER_X, road.y + gauge.CENTER_Y
    boxes = {
      "gauge": (x - gauge.DISC_RADIUS, y - gauge.DISC_RADIUS, x + gauge.DISC_RADIUS, y + gauge.DISC_RADIUS),
      "sign": (road.x + gauge.SIGN_X, road.y + gauge.SIGN_Y, road.x + gauge.SIGN_X + gauge.SIGN_WIDTH, road.y + gauge.SIGN_Y + gauge.SIGN_HEIGHT),
    }
    driver_x, driver_y, half = road.x + road.width - gauge.DRIVER_INSET_X, road.y + gauge.DRIVER_Y, 96 * gauge.DRIVER_SCALE
    boxes["driver"] = (driver_x - half, driver_y - half, driver_x + half, driver_y + half)

    save = SaveButton()
    with patch.object(settings_grid, "measure_text_cached", return_value=rl.Vector2(60, 40)):
      panel = DebugPanel()
    with patch.object(SaveButton, "render", lambda _, rect: boxes.update(save=box(rect))):
      save.render_in(road)
    panel.set_rect(road)
    boxes["settings"] = box(panel._button.rect)
    if ui_state.show_following_gap:
      with patch.object(following_gap.FollowingGap, "render", lambda _, rect: boxes.update(gap=box(rect))):
        following_gap.FollowingGap().render_in(road)

    texture = MagicMock()
    with patch.object(gui_app, "texture", return_value=texture):
      indicators = car_indicators.CarIndicators()
    arrows, rounded, texts = [], [], MagicMock()
    with patch.multiple(rl, draw_texture_ex=lambda _, pos, *a: arrows.append(pos), draw_rectangle_rounded=lambda r, *a: rounded.append(box(r)),
                        draw_rectangle_rounded_lines_ex=texts, draw_text_ex=texts), \
         patch.object(car_indicators, "measure_text_cached", return_value=rl.Vector2(60, 40)):
      indicators.draw(road, True, True, 1.0, lat_only=True)
    size = (car_indicators.CONFIG.arrow_width, car_indicators.CONFIG.arrow_height)
    for name, pos in zip(("left arrow", "right arrow"), arrows, strict=True):
      boxes[name] = (pos.x, pos.y, pos.x + size[0], pos.y + size[1])
    boxes["brake"], boxes["steering only"] = rounded[0], rounded[-1]
    return boxes

  def test_nothing_overlaps(self):
    for road, gap, ball in itertools.product((ROAD, ROAD_WITH_SIDEBAR), (False, True), (False, True)):
      with self.subTest(x=road.x, gap=gap, ball=ball), patch.object(ui_state, "show_following_gap", gap), \
           patch.object(ui_state, "show_confidence_ball", ball):
        boxes = self._positions(road)
        self.assertEqual(9 + gap, len(boxes))
        if ball:
          ball_x = road.x + road.width - 116
          boxes["ball"] = (ball_x - 30, road.y + 252, ball_x + 30, road.y + road.height - 72)
          del boxes["settings"]  # the ball's track has always ended on it
        for name, (left, top, right, bottom) in boxes.items():
          self.assertTrue(road.x <= left < right <= road.x + road.width and road.y <= top < bottom <= road.y + road.height, name)
        for (a, p), (b, q) in itertools.combinations(boxes.items(), 2):
          self.assertFalse(p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3], f"{a} is on {b}")
        self.assertLess(boxes["left arrow"][0], boxes["right arrow"][0])


if __name__ == "__main__":
  unittest.main()
