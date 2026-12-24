import unittest
from unittest.mock import patch

from openpilot.common.params import Params
from openpilot.system.updated.auto_install import PARKED_TIME, install_when_parked

SETTINGS = ("AutoInstallUpdates", "UpdateAvailable", "IsOffroad")


class TestAutoInstall(unittest.TestCase):
  def setUp(self):
    self.params = Params()
    self.now = 1000.0
    self.slept: list[float] = []
    p = patch("time.monotonic", lambda: self.now)
    p.start()
    self.addCleanup(p.stop)
    for name in SETTINGS:
      self.params.put_bool(name, True, block=True)
    for name in (*SETTINGS, "AutoInstallTried", "DoReboot"):
      self.addCleanup(self.params.remove, name)

  def _sleep(self, t):
    self.slept.append(t)
    self.now += t

  def _install(self, commit="new", parked_for=0.0, sleep=None):
    self.params.remove("DoReboot")
    asked = install_when_parked(self.params, commit, self.now - parked_for, sleep or self._sleep)
    self.assertEqual(asked, self.params.get_bool("DoReboot"))
    return asked

  def test_on_by_default(self):
    self.assertIs(True, self.params.get_default_value("AutoInstallUpdates"))

  def test_waits_until_parked_long_enough(self):
    self.assertTrue(self._install(parked_for=60))
    self.assertEqual([PARKED_TIME - 60], self.slept)

  def test_already_parked_for_hours(self):
    self.assertTrue(self._install(parked_for=5000))
    self.assertEqual([], self.slept)

  def test_only_when_everything_allows_it(self):
    for name in SETTINGS:
      with self.subTest(name):
        self.params.put_bool(name, False, block=True)
        self.assertFalse(self._install())
        self.params.put_bool(name, True, block=True)
        # and again if it changes during the wait

        def change(t, name=name):
          self._sleep(t)
          self.params.put_bool(name, False, block=True)
        self.assertFalse(self._install(sleep=change))
        self.params.put_bool(name, True, block=True)

  def test_the_user_asking_for_something_goes_first(self):
    self.assertFalse(self._install(sleep=lambda t: None))

  def test_a_version_that_did_not_install_is_not_tried_again(self):
    self.assertTrue(self._install("one"))
    self.assertFalse(self._install("one"))
    self.assertTrue(self._install("two"))


if __name__ == "__main__":
  unittest.main()
