"""Runs FrogPilot's speed limit sign reader on road camera frames.

One file holds two networks: a slow look for signs over the whole picture, and a quick one that
follows a sign it found. It decides itself which frame it wants next and with which of the two, and
everything it remembers between frames is in `state`, which goes back in with the next frame.

It runs on MNN, whose library for the device is in mnn/. Anywhere else, `load` finds nothing and
returns None, unless MNN's Python package is installed.
"""

import json
import sys
from pathlib import Path

import numpy as np

from openpilot.common.swaglog import cloudlog

MODEL_PATH = Path(__file__).parent / "speed_limit_reader.mnn"
MNN_PATH = Path(__file__).parent / "mnn"

MIN_LIMIT = 1.0  # m/s, the reader's own threshold for having a limit at all
SIGN_IN_VIEW_CONFIDENCE = 0.5
# a frame counter further back than this did not just hand us an old frame, it started over
FRAME_RESET = 20


class SignReader:
  def __init__(self, inputs: dict, forward):
    self._numbers: list[str] = inputs["numbers"]
    self._text: list[str] = inputs["text"]
    self._index = {name: i for i, name in enumerate(inputs["outputs"])}
    self._forward = forward
    self._last_frame_id = 0
    self.state = np.zeros(len(self._index), np.float32)

  @classmethod
  def load(cls) -> 'SignReader | None':
    try:
      if str(MNN_PATH) not in sys.path:
        sys.path.append(str(MNN_PATH))
      import _mnncengine  # ty: ignore[import-not-found]
      nn, expr = _mnncengine._nn, _mnncengine._expr

      runtime = nn.create_runtime_manager(({"backend": "CPU", "numThread": 1},))
      modes = [nn.load_module_from_file(runtime, ["frame", "text", "context"], [mode], str(MODEL_PATH), False, True, False,
                                        expr.Backend.CPU, expr.MemoryMode.Normal, expr.PowerMode.Normal, expr.PrecisionMode.Normal, 1)
               for mode in ("0", "1")]

      def forward(mode: int, frame: np.ndarray, text: np.ndarray, context: np.ndarray) -> np.ndarray:
        inputs = [expr.const(x, [x.size], expr.data_format.NCHW, dtype)
                  for x, dtype in ((frame, expr.dtype.uint8), (text, expr.dtype.uint8), (context, expr.dtype.float))]
        # a copy, since what comes back points into memory the next frame overwrites
        return np.array(modes[mode].forward(inputs)[0].read(), np.float32)

      return cls(json.loads(modes[0].get_info()["bizCode"]), forward)
    except Exception:
      cloudlog.exception("speed limit sign reader could not load")
      return None

  def output(self, name: str) -> float:
    return float(self.state[self._index[name]])

  @property
  def limit(self) -> float:
    limit = self.output("speedLimit")
    return limit if limit >= MIN_LIMIT else 0.0

  @property
  def sign_in_view(self) -> bool:
    """The sign it is following is the one behind the limit, so the limit was just confirmed."""
    return (self.limit > 0 and self.output("heldSignConfidence") > SIGN_IN_VIEW_CONFIDENCE and
            abs(self.output("signSpeedLimit") - self.limit) < 0.5)

  def wants(self, frame_id: int) -> bool:
    if frame_id < self._last_frame_id - FRAME_RESET:
      self.state[:] = 0
    self._last_frame_id = frame_id
    return frame_id >= self.output("nextFrameId")

  def run(self, frame_id: int, buf, values: dict[str, float], text: dict[str, str]) -> None:
    """One look at a camera buffer. Raises KeyError if the reader asks for something `values` or `text` lacks."""
    context = np.array([frame_id, buf.width, buf.height, buf.stride, buf.uv_offset,
                        *(values[name] for name in self._numbers), *self.state], np.float32)
    road = np.frombuffer("\0".join(text[name] for name in self._text).encode(), np.uint8)
    self.state = self._forward(int(self.output("nextMode")), np.frombuffer(buf.data, np.uint8), road, context)
