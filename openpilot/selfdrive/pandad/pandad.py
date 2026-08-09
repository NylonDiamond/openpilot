#!/usr/bin/env python3
# simple pandad wrapper that updates the panda first
import os
import shutil
import signal
import filecmp
import subprocess

from panda import FW_PATH, McuType, Panda, PandaDFU
from openpilot.common.basedir import BASEDIR
from openpilot.common.params import Params
from openpilot.common.hardware import HARDWARE
from openpilot.common.swaglog import cloudlog


def panda_ready() -> bool:
  """Is the panda up and running the firmware we ship?"""
  try:
    # a healthy panda answers on SPI within ~200ms of reset
    if not Panda.wait_for_panda(None, timeout=1):
      cloudlog.warning("no panda found")
      return False
    with Panda(cli=False) as p:
      if p.bootstub:
        cloudlog.warning(f"panda stuck in bootstub, version {p.get_version()}")
        return False
      if not p.up_to_date():
        cloudlog.warning(f"panda firmware out of date, version {p.get_version()}")
        return False
      return True
  except Exception:
    # e.g. SPI protocol mismatch with old firmware
    cloudlog.exception("pandad.panda_check_failed")
    return False


PINNED_FW_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "firmware")


def install_pinned_firmware() -> None:
  """Put this branch's panda firmware in the place the panda tooling reads from.

  AGNOS has no ARM toolchain, so the device can never build panda firmware. What it does do
  on every boot is re-sign panda/board/obj/panda_h7/main.bin, which is whatever the last
  machine that could compile left behind. That silently overwrites anything copied into
  board/obj, so the firmware is pinned here instead and restored after the build, before
  the panda is flashed.
  """
  for fn in (McuType.H7.config.app_fn, McuType.H7.config.bootstub_fn):
    src = os.path.join(PINNED_FW_PATH, fn)
    dst = os.path.join(FW_PATH, fn)
    if not os.path.exists(src):
      continue
    if os.path.exists(dst) and filecmp.cmp(src, dst, shallow=False):
      continue
    cloudlog.warning(f"installing pinned panda firmware: {fn}")
    os.makedirs(FW_PATH, exist_ok=True)
    shutil.copyfile(src, dst)



def flash_panda() -> None:
  """Reflash bootstub + app from the ST bootloader. Works from any state the panda can be in."""
  cloudlog.warning("flashing panda")
  HARDWARE.recover_internal_panda()
  assert Panda.wait_for_dfu(None, timeout=5), "panda didn't enter DFU"
  with PandaDFU(None) as dfu:
    dfu.recover()

  assert Panda.wait_for_panda(None, timeout=5), "panda didn't boot into bootstub"
  with Panda(cli=False) as p:
    p.flash()
  cloudlog.warning("done flashing panda")


def main() -> None:
  # signal pandad to close the relay and exit
  def signal_handler(signum, frame):
    cloudlog.info(f"Caught signal {signum}, exiting")
    nonlocal do_exit
    do_exit = True
    if process is not None:
      process.send_signal(signal.SIGINT)

  process = None
  do_exit = False
  signal.signal(signal.SIGINT, signal_handler)

  install_pinned_firmware()

  # check health for lost heartbeat
  try:
    for s in Panda.list():
      with Panda(s) as p:
        health = p.health()
        if p.is_internal() and health["heartbeat_lost"]:
          Params().put_bool("PandaHeartbeatLost", True, block=True)
          cloudlog.event("heartbeat lost", deviceState=health)
  except Exception:
    cloudlog.exception("pandad.uncaught_exception")

  count = 0
  while not do_exit:
    try:
      cloudlog.event("pandad.flash_and_connect", count=count)
      count += 1

      HARDWARE.reset_internal_panda()
      if not panda_ready():
        flash_panda()
        assert panda_ready(), "panda not ready after flashing"

      # run real pandad
      os.environ['MANAGER_DAEMON'] = 'pandad'
      process = subprocess.Popen(["./pandad"], cwd=os.path.join(BASEDIR, "openpilot/selfdrive/pandad"))
      process.wait()
    except Exception:
      cloudlog.exception("pandad.uncaught_exception")


if __name__ == "__main__":
  main()
