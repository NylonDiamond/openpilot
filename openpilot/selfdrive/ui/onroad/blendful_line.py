"""The lane center the Blendful nudge is pulling toward, drawn as a thin cyan line.

Adapted from sunnypilot's BlendfulRenderer (openpilot/selfdrive/ui/sunnypilot/onroad/blendful.py).
Copyright (c) 2021-, sunnypilot, and a number of other contributors.
Licensed under the MIT License.

The center is rebuilt here from the same lane lines the renderer already draws, weighted the way
controls/lib/blendful.py weights them, so the line sits where the nudge is aiming. It is only
drawn while the nudge is trusting the lines, and fades with that trust.
"""
import numpy as np
import raylib_nb as rl

from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib.blendful import LANE_WIDTH_CLIP
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.polygon import draw_polygon

BLENDFUL_COLOR = (0, 200, 255)
# meters either side of the center the line is drawn. thin, since it sits on top of the path
LINE_HALF_WIDTH = 0.06


class BlendfulLine:
  def __init__(self):
    self._points = np.empty((0, 2), dtype=np.float32)
    self._trust = 0.0
    self._alpha = FirstOrderFilter(0.0, 0.3, DT_MDL)

  def update(self, renderer, max_idx: int, max_distance: float) -> None:
    sm = ui_state.sm
    lane_assist = sm['laneAssist']
    if sm.updated['laneAssist']:
      self._alpha.update(float(lane_assist.blendfulEnabled and lane_assist.blendfulTrust > 0.0))
      if lane_assist.blendfulTrust > 0.0:
        self._trust = lane_assist.blendfulTrust

    left, right = renderer._lane_lines[1].raw_points, renderer._lane_lines[2].raw_points
    stds = list(sm['modelV2'].laneLineStds)
    if self._alpha.x < 0.01 or len(left) == 0 or len(right) != len(left) or len(stds) < 3:
      self._points = np.empty((0, 2), dtype=np.float32)
      return

    l_prob, r_prob = lane_assist.blendfulLeftProb, lane_assist.blendfulRightProb
    if lane_assist.blendfulTrust > 0.0 and l_prob + r_prob > 0.0:
      if l_prob * r_prob > 0.5:
        half_width = np.clip(right[:, 1] - left[:, 1], *LANE_WIDTH_CLIP) / 2
      else:
        half_width = lane_assist.blendfulLaneWidth / 2
      l_var = stds[1] ** 2 / max(l_prob, 1e-4)
      r_var = stds[2] ** 2 / max(r_prob, 1e-4)
      center = left.copy()
      center[:, 1] = (r_var * (left[:, 1] + half_width) + l_var * (right[:, 1] - half_width)) / (l_var + r_var)
      self._points = renderer._map_line_to_polygon(center, LINE_HALF_WIDTH, 0.0, max_idx, max_distance)

  def draw(self, rect: rl.Rectangle) -> None:
    if not ui_state.sm['carControl'].latActive:
      return
    if self._points.size and self._trust > 0.05:
      alpha = float(np.clip(self._trust, 0.2, 1.0)) * self._alpha.x
      draw_polygon(rect, self._points, rl.Color(*BLENDFUL_COLOR, int(alpha * 255)))
