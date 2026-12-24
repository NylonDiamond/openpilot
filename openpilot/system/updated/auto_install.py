"""Restarts the device to install a downloaded update while the car is parked.

A new version builds on its first start, which takes minutes. Left alone, that start is the one where
the car is about to be driven.
"""

import time
from collections.abc import Callable

from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog

# long enough to not catch a short stop, or somebody still in the car
PARKED_TIME = 10 * 60  # s


def _wanted(params: Params, commit: str) -> bool:
  # one try per version. the launch script can decline an update, and that must not turn into restarting forever
  return (params.get_bool("AutoInstallUpdates") and params.get_bool("UpdateAvailable") and params.get_bool("IsOffroad") and
          params.get("AutoInstallTried") != commit)


def install_when_parked(params: Params, commit: str, parked_at: float, sleep: Callable[[float], None]) -> bool:
  """Ask for a restart once parked for PARKED_TIME, True if it did. `sleep` may return early, which means the
  user asked the updater for something, so that goes first."""
  if not _wanted(params, commit):
    return False
  if (remaining := parked_at + PARKED_TIME - time.monotonic()) > 0:
    sleep(remaining)
    if time.monotonic() < parked_at + PARKED_TIME or not _wanted(params, commit):
      return False

  cloudlog.event("restarting to install an update", commit=commit)
  params.put("AutoInstallTried", commit, block=True)
  params.put_bool("DoReboot", True, block=True)
  return True
