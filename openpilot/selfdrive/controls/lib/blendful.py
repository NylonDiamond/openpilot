"""
Lane centering nudge.

Ported from sunnypilot's Blendful (openpilot/sunnypilot/modeld_v2/blendful.py).
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.
Licensed under the MIT License.

The model steers end to end and has no notion of the lane center as a target, which on this car
shows up as a car that holds a line a little off center and drifts in long sweepers. This fits a
small extra curvature that would put the car on the center of the lane lines the model itself
reports, and adds it to the model's own. It trusts that fit only as far as the lines are clear,
lets go when a line is fading or the model is visibly steering around something, and builds and
releases at a bounded jerk so it can never yank the wheel. Everything downstream, controlsd's
limits and the panda's, still applies to the sum.

The hold on top of that is adapted from sunnypilot #2115: when one line jumps on its own, or the lane
is suddenly much wider than it was, the lines are describing an exit or a misread rather than the lane.
sunnypilot drops the trust to zero for that and takes out the smoothing. Here it is a separate factor
between 0 and 1 on the result, so it lets go without upsetting the limits on the pull, and the
smoothing stays.

Pure: modeld reads the param and passes it in as `enabled`, so this is a function of the model
output alone and is tested that way.
"""
import numpy as np

from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.modeld.constants import ModelConstants, Plan

LANE_WIDTH_DEFAULT = 3.6  # m
LANE_WIDTH_CLIP = (2.8, 4.5)  # m
LOOKAHEAD_TIME = 1.5  # s
MIN_LOOKAHEAD = 10.0  # m
MIN_SPEED = 5.0  # m/s
LINE_STD = (0.2, 0.6)
POINT_STD = 0.1
YIELD = (0.2, 0.45)
JUMP = 0.5  # m, one line moving this far from where it was heading
JUMP_TAU = 0.5  # s
JUMP_ACCEPT = 3.0  # s, a line that stays in its new place this long is believed
WIDEN = (0.4, 0.6)  # m over the usual width, where the pull starts to let go and where it is gone
HOLD_RECOVERY = 1.5  # s
YAW_RATE = Plan.ORIENTATION_RATE.start + 2
X_IDXS = np.array(ModelConstants.X_IDXS)


class Blendful:
  def __init__(self):
    self.lane_width = FirstOrderFilter(LANE_WIDTH_DEFAULT, 10.0, DT_MDL, initialized=False)
    self.line_gone = FirstOrderFilter(np.zeros(2), 2.0, DT_MDL)
    self.line_probs_slow = FirstOrderFilter(np.zeros(2), 3.0, DT_MDL)
    self.line_probs = FirstOrderFilter(np.zeros(2), 0.5, DT_MDL)
    self.usual_offset = FirstOrderFilter(0.0, 10.0, DT_MDL, initialized=False)
    self.going_around = False
    self.since_turning = 0.0
    self.trust = 0.0
    self.line_trust = 0.0
    self.dk = 0.0 # delta kappa; difference between lane center and model plan
    self.l_prob = 0.0
    self.r_prob = 0.0
    self.model_curvature = 0.0
    self.line_ref: np.ndarray | None = None  # where each line should be, from where it was
    self.jumped = np.zeros(2)  # s, how long each line has been away from there
    self.usual_width = FirstOrderFilter(LANE_WIDTH_DEFAULT, 10.0, DT_MDL, initialized=False)  # not clipped, unlike lane_width
    self.hold = 1.0  # 1 pulls as normal, 0 holds the pull off
    self.smooth = 0.0 # smooths the correction target below .53 lat accel
    self.curvature = 0.0

  def update(self, model_output: dict[str, np.ndarray], v_ego: float, active: bool, model_curvature: float, enabled: bool = True) -> float:
    self.l_prob = self.r_prob = 0.0
    self.model_curvature = model_curvature
    if not enabled:
      if self.curvature or self.trust or self.line_ref is not None:
        self.__init__()
      return 0.0
    fading = not active or v_ego < MIN_SPEED
    if fading:
      self.trust = self.line_trust = 0.0
      self.usual_offset.initialized = False
      self.lane_width.initialized = False
      self.going_around = False
      self.line_ref = None
      self.usual_width.initialized = False
      self.hold = 1.0
    target = 0.0 if fading else self._target(model_output, v_ego, model_curvature) * self.hold
    target = self.smooth = self.smooth + (target - self.smooth) * DT_MDL / (DT_MDL + np.interp(abs(model_curvature) * v_ego ** 2, [0.18, 0.53], [0.5, 0.0]))
    build = 0.5 / max(v_ego, 1.0) ** 2 * DT_MDL  # jerk over 1 second
    release = (0.5 if fading else 2.0) / max(v_ego, 1.0) ** 2 * DT_MDL  # lets go fast, but past zero it builds like any other pull
    k = self.curvature
    self.curvature = float(np.clip(target, max(k - release, -build) if k > 0 else k - build, min(k + release, build) if k < 0 else k + build))
    return self.curvature

  def _update_jumps(self, model_output: dict[str, np.ndarray], v_ego: float, model_curvature: float, lookahead: float) -> bool:
    """True while one line is away from where it was heading. Both moving together is the car or the road moving."""
    lines = model_output['lane_lines'][0, 1:3, :, 0]
    if self.line_ref is None:
      self.line_ref, self.jumped = lines.copy(), np.zeros(2)
      return False
    plan = model_output['plan'][0]
    yaw_rate = plan[0, YAW_RATE] if plan.shape[-1] > YAW_RATE else model_curvature * v_ego
    ref = np.array([np.interp(X_IDXS + v_ego * DT_MDL, X_IDXS, line) for line in self.line_ref]) - yaw_rate * DT_MDL * X_IDXS
    # a line the model barely sees wanders, and says nothing about the one it sees well
    seen = model_output['lane_lines_prob'][0, 1::2][1:3] > 0.3
    away = (np.abs([np.interp(lookahead, X_IDXS, d) for d in lines - ref]) > JUMP) & seen
    self.jumped = np.where(away & ~away[::-1], self.jumped + DT_MDL, 0.0)
    # lines move around more in a curve, so there only a jump within one frame counts
    tau = np.interp(abs(model_curvature) * v_ego ** 2, [0.18, 0.53], [JUMP_TAU, 0.0])
    # a line that jumped does not drag its reference along, or it would be believed long before JUMP_ACCEPT
    follow = np.where(self.jumped > 0, 0.0, DT_MDL / (DT_MDL + tau))
    self.line_ref = ref + (lines - ref) * follow[:, None]
    accept = (self.jumped >= JUMP_ACCEPT) | away.all()
    self.line_ref[accept] = lines[accept]
    self.jumped[accept] = 0.0
    return bool(np.any(self.jumped > 0))

  def _target(self, model_output: dict[str, np.ndarray], v_ego: float, model_curvature: float) -> float:
    lookahead = max(v_ego * LOOKAHEAD_TIME, MIN_LOOKAHEAD)
    lines = model_output['lane_lines'][0, :, :, 0]
    stds = model_output['lane_lines_stds'][0, :, :, 0]
    jumped = self._update_jumps(model_output, v_ego, model_curvature, lookahead)
    allowed = 0.0 if jumped else 1.0

    lone_weight = np.interp(abs(model_curvature) * v_ego ** 2, [0.18, 0.53], [0.5, 1.0])  # 0.5 on straights, 1.0 in curves
    probs = self.line_probs.update(model_output['lane_lines_prob'][0, 1::2][1:3])
    absent = (probs < 0.3) & (lone_weight > 0.5)
    gone = self.line_gone.update((model_output['lane_lines_prob'][0, 1::2][1:3] < 0.3).astype(float))
    missing = np.where(absent, 1.0, gone)
    dropping = bool(np.any((probs < 0.6 * self.line_probs_slow.update(model_output['lane_lines_prob'][0, 1::2][1:3])) & ~absent))
    l_prob = float(probs[0] * np.interp(np.interp(0.5 * lookahead, X_IDXS, stds[1]), LINE_STD, [1.0, 0.0]))
    r_prob = float(probs[1] * np.interp(np.interp(0.5 * lookahead, X_IDXS, stds[2]), LINE_STD, [1.0, 0.0]))
    self.l_prob, self.r_prob = l_prob, r_prob
    # one line steadily on its own still centers at lone_weight. a line that is disappearing gives control back to laneless
    if missing[1] > 0.8 and l_prob > 0.5:
      lane_trust = l_prob * lone_weight
    elif missing[0] > 0.8 and r_prob > 0.5:
      lane_trust = r_prob * lone_weight
    elif dropping:
      lane_trust = min(l_prob, r_prob)
    else:
      lane_trust = l_prob + r_prob - l_prob * r_prob
    if lone_weight > 0.5 and lane_trust < self.line_trust:
      lane_trust = self.line_trust + (lane_trust - self.line_trust) * DT_MDL / (lone_weight - 0.5 + DT_MDL)
    self.line_trust = lane_trust
    width = np.interp(lookahead, X_IDXS, lines[2]) - np.interp(lookahead, X_IDXS, lines[1])
    both_lines = l_prob * r_prob > 0.5
    if both_lines and not jumped:
      # this keeps learning while the pull is held off, so a road that really is wider gets it back
      excess = width - self.usual_width.x if self.usual_width.initialized else 0.0
      allowed *= float(np.interp(excess, WIDEN, [1.0, 0.0]))
      self.usual_width.update(width)
    self.hold = allowed if allowed < self.hold else self.hold + (allowed - self.hold) * DT_MDL / (HOLD_RECOVERY + DT_MDL)

    if lane_trust <= 0.0:
      self.trust = 0.0
      return 0.0
    if l_prob + r_prob <= 0.0:  # keep the last fit while trust lets go
      self.trust = min(self.trust, lane_trust)
      return float(self.trust * self.dk)

    win = (X_IDXS >= 0.5 * lookahead) & (X_IDXS <= 1.5 * lookahead)
    x = X_IDXS[win]
    half_width = self.lane_width.x / 2
    if both_lines:
      if not jumped:
        self.lane_width.update(float(np.clip(width, *LANE_WIDTH_CLIP)))
      half_width = np.clip(lines[2, win] - lines[1, win], *LANE_WIDTH_CLIP) / 2
    l_var = stds[1, win] ** 2 / max(l_prob, 1e-4)
    r_var = stds[2, win] ** 2 / max(r_prob, 1e-4)
    center = (r_var * (lines[1, win] + half_width) + l_var * (lines[2, win] - half_width)) / (l_var + r_var)
    weight = 1.0 / (l_var * r_var / (l_var + r_var) + POINT_STD ** 2)

    # Fit curvature to place the plant in center: e ~ dk x^2 / 2
    plan_x = np.interp(x, model_output['plan'][0, :, 0], model_output['plan'][0, :, 1])
    plan_share = np.interp(abs(model_curvature) * lookahead ** 2 / 2, [0.5, 2.0], [0.3, 0.5]) # up to 50% plan y vs curvature parabola in sharp curves
    error = np.clip(center - ((1 - plan_share) * model_curvature * x ** 2 / 2 + plan_share * plan_x), -1.0, 1.0)
    dk = 2.0 * np.sum(weight * error * x ** 2) / np.sum(weight * x ** 4)

    # A model planning to end up further from its usual spot in the lane than the plant is now is likely going around something
    hw_now = np.clip(lines[2, 0] - lines[1, 0], *LANE_WIDTH_CLIP) / 2 if l_prob * r_prob > 0.5 else self.lane_width.x / 2
    center_now = (l_prob * (lines[1, 0] + hw_now) + r_prob * (lines[2, 0] - hw_now)) / (l_prob + r_prob)
    plan_y = np.interp(lookahead, model_output['plan'][0, :, 0], model_output['plan'][0, :, 1])
    offset = plan_y - np.interp(lookahead, x, center)
    if min(gone) > 0.5:  # both lines gone: turns, intersections, relearn ideal model position
      self.usual_offset.initialized = False
    usual = self.usual_offset.x if self.usual_offset.initialized else offset
    swerve = abs(offset - usual) - 0.25 * abs(model_curvature) * lookahead ** 2 / 2
    away = swerve - abs(-center_now - usual)
    lane_curvature = 2.0 * np.polyfit(x, center, 2)[0]
    inside_curve = abs(lane_curvature) * lookahead ** 2 / 2 > 0.1 and (offset - usual) * lane_curvature > 0
    self.since_turning = 0.0 if abs(model_curvature) * lookahead ** 2 / 2 > 0.5 else self.since_turning + DT_MDL
    if inside_curve:
      self.going_around = False
    elif away > YIELD[0] and self.since_turning > 2.0:
      self.going_around = True
    elif swerve < YIELD[0] / 2:
      self.going_around = False
    self.usual_offset.update_alpha(20.0 if self.going_around else 10.0)
    self.usual_offset.update(offset)

    if inside_curve:
      lane_trust *= np.interp(abs(offset) - abs(center_now) - 0.25 * abs(model_curvature) * lookahead ** 2 / 2, (0.5, 1.0), [1.0, 0.0])
    else:
      lane_trust *= np.interp(swerve, (YIELD[0] / 2, YIELD[0]), [1.0, 0.0]) if self.going_around else np.interp(away, YIELD, [1.0, 0.0])

    if lane_trust < self.trust:
      dk = float(np.clip(dk, min(self.dk, 0.0), max(self.dk, 0.0)))
    self.trust = lane_trust if lane_trust < self.trust else self.trust + (lane_trust - self.trust) * DT_MDL / (1.5 + DT_MDL)
    self.dk = dk
    return float(self.trust * dk)
