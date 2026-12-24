import numpy as np
import time
import threading
from collections.abc import Callable
from enum import Enum
from openpilot.cereal import messaging, log
from opendbc.car.structs import car
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.params import Params
from openpilot.common.realtime import drop_realtime
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.ui.lib.prime_state import PrimeState
from openpilot.selfdrive.ui.lib.notifications import Notifications
from openpilot.system.ui.lib.application import gui_app
from openpilot.common.hardware import HARDWARE, PC
from openpilot.common.hardware.usb import cable_connected, get_usb_state, is_chestnut_usb_id, usb_host_connected
from openpilot.selfdrive.modeld.helpers import chestnut_compiled
from openpilot.selfdrive.selfdrived.alertmanager import OFFROAD_ALERTS

BACKLIGHT_OFFROAD = 65 if HARDWARE.get_device_type() == "mici" else 50
BACKLIGHT_MIN = 30 if HARDWARE.get_device_type() == "mici" else 10  # the lowest backlight the display shows properly
# auto brightness goes below the backlight's floor by dimming the UI, down to 40% black
BRIGHTNESS_MIN = BACKLIGHT_MIN * 0.6 if HARDWARE.get_device_type() == "mici" else BACKLIGHT_MIN
PARAM_UPDATE_TIME = 1 / 5.0

# screen brightness options, 0 selects the automatic behavior
BRIGHTNESS_LEVELS = (0, 25, 50, 75, 100)

# how fast the backlight follows the light sensor. slow on purpose: it is tracking the sun, and a
# backlight that reacted to every underpass would be worse than one that lagged one.
BACKLIGHT_RC = 10.0

# the onroad dim borrows the same filter and cannot wait ten seconds, so it swaps this in on the
# way down. it snaps rather than ramps on the way back up.
ONROAD_DIM_RC = 1.5


class UIStatus(Enum):
  DISENGAGED = "disengaged"
  ENGAGED = "engaged"
  OVERRIDE = "override"


class ChestnutState(Enum):
  DISCONNECTED = "disconnected"
  UNCOMPILED = "uncompiled"
  READY = "ready"
  LOADING = "loading"
  ACTIVE = "active"
  FAILED = "failed"


class UIState:
  _instance: 'UIState | None' = None

  def __new__(cls):
    if cls._instance is None:
      cls._instance = super().__new__(cls)
      cls._instance._initialize()
    return cls._instance

  def _initialize(self):
    self.params = Params()
    self.sm = messaging.SubMaster(
      [
        "modelV2",
        "controlsState",
        "onroadEvents",
        "extrinsicsCalibration",
        "radarState",
        "deviceState",
        "pandaStates",
        "carParams",
        "driverMonitoringState",
        "carState",
        "driverStateV2",
        "narrowRoadCameraState",
        "wideRoadCameraState",
        "managerState",
        "selfdriveState",
        "longitudinalPlan",
        "gpsLocationExternal",
        "gpsLocation",
        "navInstruction",
        "carOutput",
        "carControl",
        "vehicleParameters",
        "testJoystick",
        "rawAudioData",
        "laneAssist",
        "speedLimitCamera",
        "speedLimitMap",
      ]
    )

    self.prime_state = PrimeState()
    self.notifications = Notifications()

    # UI Status tracking
    self.status: UIStatus = UIStatus.DISENGAGED
    self._started_frame: int = 0
    self.started_time: float = 0.0
    self._engaged_prev: bool = False
    self._started_prev: bool = False

    # Core state variables
    self.is_metric: bool = self.params.get_bool("IsMetric")
    self.initial_cruise_speed: int = self.params.get("InitialCruiseSpeedKph", return_default=True)
    self.is_release = self.params.get_bool("IsReleaseBranch")
    self.always_on_dm: bool = self.params.get_bool("AlwaysOnDM")
    self.navigation_enabled: bool = self.params.get_bool("NavigationEnabled")
    self.nav_destination_set: bool = self.params.get("NavDestination") is not None
    self.chestnut_present: bool = False
    self.chestnut_compiled: bool = chestnut_compiled()
    self.chestnut_active: bool | None = None
    self.chestnut_loading: bool = False
    self.chestnut_alert: bool = False
    self.usb_connected: bool = False
    self.usb_connected_ts: float | None = None
    self.usb_disconnected_ts: float | None = None
    self.usb_unknown: bool = False
    self.chestnut_state = ChestnutState.DISCONNECTED
    self.started: bool = False
    self.ignition: bool = False
    self.recording_audio: bool = False
    self.panda_type: log.PandaState.PandaType = log.PandaState.PandaType.unknown
    self.personality: log.LongitudinalPersonality = log.LongitudinalPersonality.standard
    self.has_longitudinal_control: bool = False
    self.personality_param: int = log.LongitudinalPersonality.standard
    # onroad display settings. both only do anything on a car without openpilot longitudinal,
    # where the stock UI spends these channels on state that can never change.
    self.show_lead_indicator: bool = self.params.get_bool("ShowLeadIndicator")
    self.engagement_path_color: bool = self.params.get_bool("EngagementPathColor")
    # show the wide camera at low speed. stock openpilot does this too, but only in experimental mode,
    # which needs longitudinal control this car cannot have.
    self.wide_camera_low_speed: bool = self.params.get_bool("WideCameraLowSpeed")
    # the settings shortcut on the driving screen
    self.show_debug_panel: bool = self.params.get_bool("ShowDebugPanel")
    # the onroad car indicator overlay, one flag per element. these report the car's own state
    # rather than openpilot's, so they are purely a matter of what is worth looking at.
    self.show_turn_signals: bool = self.params.get_bool("ShowTurnSignals")
    self.show_stock_brake: bool = self.params.get_bool("ShowStockBrake")
    self.show_blind_spot: bool = self.params.get_bool("ShowBlindSpot")
    self.show_blind_spot_glow: bool = self.params.get_bool("ShowBlindSpotGlow")
    self.show_border_glow: bool = self.params.get_bool("ShowBorderGlow")
    # the speed, limit and cruise speed in a gauge at the top left, rather than across the top
    self.show_speed_gauge: bool = self.params.get_bool("ShowSpeedGauge")
    self.show_steering_only: bool = self.params.get_bool("ShowSteeringOnly")
    # the model's confidence in the scene, as a ball on a track
    self.show_confidence_ball: bool = self.params.get_bool("ShowConfidenceBall")
    # how hard openpilot is steering, as an arc along the bottom of the driving screen
    self.show_steering_arc: bool = self.params.get_bool("ShowSteeringArc")
    self.show_save_button: bool = self.params.get_bool("ShowSaveButton")
    # where the speed limit on the driving screen may come from. each one also starts what reads it
    self.speed_limit_camera: bool = self.params.get_bool("SpeedLimitCamera")
    self.speed_limit_maps: bool = self.params.get_bool("SpeedLimitMaps")
    # how far over the limit the sign turns red, in the units on the screen. negative is never
    self.speed_limit_warning: int = self.params.get("SpeedLimitWarning", return_default=True)
    # the seconds to the car ahead
    self.show_following_gap: bool = self.params.get_bool("ShowFollowingGap")
    # how long the driving screen may go untouched before it dims, and how far down
    self.onroad_dim_timer: int = self.params.get("OnroadDimTimer", return_default=True)
    self.onroad_dim_level: int = self.params.get("OnroadDimLevel", return_default=True)
    # the readiness summary on the home screen
    self.show_home_status: bool = self.params.get_bool("ShowHomeStatus")
    self.is_body: bool | None = False
    self.CP: car.CarParams | None = None
    self.light_sensor: float = -1.0

    self._params_thread: threading.Thread | None = None

    # Callbacks
    self._offroad_transition_callbacks: list[Callable[[], None]] = []
    self._engaged_transition_callbacks: list[Callable[[], None]] = []
    self._on_body_changed_callbacks: list[Callable[[], None]] = []

  def add_offroad_transition_callback(self, callback: Callable[[], None]):
    self._offroad_transition_callbacks.append(callback)

  def add_engaged_transition_callback(self, callback: Callable[[], None]):
    self._engaged_transition_callbacks.append(callback)

  def add_on_body_changed_callbacks(self, callback: Callable[[], None]):
    self._on_body_changed_callbacks.append(callback)

  @property
  def engaged(self) -> bool:
    return self.started and self.sm["selfdriveState"].enabled

  def is_onroad(self) -> bool:
    return self.started

  def is_offroad(self) -> bool:
    return not self.started

  def received_since_started(self, service: str) -> bool:
    return self.sm.recv_frame[service] > self._started_frame

  def update(self) -> None:
    self.prime_state.start()  # start thread after manager forks ui
    self.notifications.start()
    if self._params_thread is None:
      self._params_thread = threading.Thread(target=self._params_refresh_worker, daemon=True)
      self._params_thread.start()

    self.sm.update(0)
    self._update_state()
    self._update_status()
    self._update_chestnut_state()
    device.update()

  def _params_refresh_worker(self):
    drop_realtime()
    while True:
      self.update_params()
      time.sleep(PARAM_UPDATE_TIME)

  def _update_state(self) -> None:
    # Handle panda states updates
    if self.sm.updated["pandaStates"]:
      panda_states = self.sm["pandaStates"]

      if len(panda_states) > 0:
        # Get panda type from first panda
        self.panda_type = panda_states[0].pandaType
        # Check ignition status across all pandas
        if self.panda_type != log.PandaState.PandaType.unknown:
          self.ignition = any(state.ignitionLine or state.ignitionCan for state in panda_states)
    elif not self.sm.alive["pandaStates"]:
      self.panda_type = log.PandaState.PandaType.unknown

    # Handle wide road camera state updates
    if self.sm.updated["wideRoadCameraState"]:
      cam_state = self.sm["wideRoadCameraState"]
      self.light_sensor = max(100.0 - cam_state.exposureValPercent, 0.0)
    elif not self.sm.alive["wideRoadCameraState"] or not self.sm.valid["wideRoadCameraState"]:
      self.light_sensor = -1

    # Update started state
    self.started = self.sm["deviceState"].started and self.ignition

    # Update body state
    if self.CP is not None and self.is_body != self.CP.notCar:
      self.is_body = self.CP.notCar
      for callback in self._on_body_changed_callbacks:
        callback()

  def _update_status(self) -> None:
    if self.started and self.sm.updated["selfdriveState"]:
      ss = self.sm["selfdriveState"]
      state = ss.state

      if state in (log.SelfdriveState.OpenpilotState.preEnabled, log.SelfdriveState.OpenpilotState.overriding):
        self.status = UIStatus.OVERRIDE
      else:
        self.status = UIStatus.ENGAGED if ss.enabled else UIStatus.DISENGAGED

    # Check for engagement state changes
    if self.engaged != self._engaged_prev:
      for callback in self._engaged_transition_callbacks:
        callback()
      self._engaged_prev = self.engaged

    # Handle onroad/offroad transition
    if self.started != self._started_prev or self.sm.frame == 1:
      self.status = UIStatus.DISENGAGED
      if self.started:
        self._started_frame = self.sm.frame
        self.started_time = time.monotonic()
        self.chestnut_present = self.sm["deviceState"].chestnutPresent or (self.chestnut_compiled and self.usb_connected and not usb_host_connected())

      for callback in self._offroad_transition_callbacks:
        callback()

      self._started_prev = self.started

  def _update_chestnut_state(self) -> None:
    detected = self.sm["deviceState"].chestnutPresent
    if not self.started:
      self.chestnut_present = detected
      self.chestnut_state = (ChestnutState.FAILED if self.chestnut_alert else
                             ChestnutState.READY if detected and self.chestnut_compiled else
                             ChestnutState.UNCOMPILED if detected else ChestnutState.DISCONNECTED)
      return

    model_seen = self.received_since_started("modelV2")
    if not self.chestnut_present:
      self.chestnut_state = ChestnutState.DISCONNECTED
    elif not self.chestnut_compiled:
      self.chestnut_state = ChestnutState.UNCOMPILED
    elif self.chestnut_loading or not model_seen:
      self.chestnut_state = ChestnutState.LOADING
    elif self.chestnut_state == ChestnutState.FAILED or not detected or (model_seen and (not self.sm.alive["modelV2"] or not self.sm["modelV2"].big)):
      self.chestnut_state = ChestnutState.FAILED
    elif self.chestnut_active is False:
      self.chestnut_state = ChestnutState.FAILED
    else:
      self.chestnut_state = ChestnutState.ACTIVE

  def update_params(self) -> None:
    # For slower operations
    # Update longitudinal control state
    CP_bytes = self.params.get("CarParamsPersistent")
    if CP_bytes is not None:
      self.CP = messaging.log_from_bytes(CP_bytes, car.CarParams)
      if self.CP.alphaLongitudinalAvailable:
        self.has_longitudinal_control = self.params.get_bool("AlphaLongitudinalEnabled")
      else:
        self.has_longitudinal_control = self.CP.openpilotLongitudinalControl

    self.recording_audio = self.params.get_bool("RecordAudio") and self.started
    self.is_metric = self.params.get_bool("IsMetric")
    self.initial_cruise_speed = self.params.get("InitialCruiseSpeedKph", return_default=True)
    self.always_on_dm = self.params.get_bool("AlwaysOnDM")
    self.personality_param = self.params.get("LongitudinalPersonality", return_default=True)
    self.navigation_enabled = self.params.get_bool("NavigationEnabled")
    self.nav_destination_set = self.params.get("NavDestination") is not None
    self.show_lead_indicator = self.params.get_bool("ShowLeadIndicator")
    self.engagement_path_color = self.params.get_bool("EngagementPathColor")
    self.wide_camera_low_speed = self.params.get_bool("WideCameraLowSpeed")
    self.show_debug_panel = self.params.get_bool("ShowDebugPanel")
    self.show_turn_signals = self.params.get_bool("ShowTurnSignals")
    self.show_stock_brake = self.params.get_bool("ShowStockBrake")
    self.show_blind_spot = self.params.get_bool("ShowBlindSpot")
    self.show_blind_spot_glow = self.params.get_bool("ShowBlindSpotGlow")
    self.show_border_glow = self.params.get_bool("ShowBorderGlow")
    self.show_speed_gauge = self.params.get_bool("ShowSpeedGauge")
    self.show_steering_only = self.params.get_bool("ShowSteeringOnly")
    self.show_confidence_ball = self.params.get_bool("ShowConfidenceBall")
    self.show_steering_arc = self.params.get_bool("ShowSteeringArc")
    self.show_save_button = self.params.get_bool("ShowSaveButton")
    self.speed_limit_camera = self.params.get_bool("SpeedLimitCamera")
    self.speed_limit_maps = self.params.get_bool("SpeedLimitMaps")
    self.speed_limit_warning = self.params.get("SpeedLimitWarning", return_default=True)
    self.show_following_gap = self.params.get_bool("ShowFollowingGap")
    self.onroad_dim_timer = self.params.get("OnroadDimTimer", return_default=True)
    self.onroad_dim_level = self.params.get("OnroadDimLevel", return_default=True)
    self.show_home_status = self.params.get_bool("ShowHomeStatus")
    self.chestnut_active = self.params.get("ChestnutActive")
    self.chestnut_loading = self.params.get_bool("ChestnutLoading")
    self.chestnut_alert = any(self.params.get(k) is not None for k, a in OFFROAD_ALERTS.items() if k.startswith("Offroad_Chestnut") and a["severity"] >= 0)
    now = time.monotonic()
    if cable_connected():
      self.usb_disconnected_ts = None
      if not self.usb_connected:
        self.usb_connected = True
        self.usb_connected_ts = now
        self.usb_unknown = False
      elif self.usb_connected_ts is not None and now - self.usb_connected_ts > 10.:
        self.usb_unknown = not any(is_chestnut_usb_id(d["vendorId"], d["productId"], True) for d in get_usb_state())
        self.usb_connected_ts = None
    elif self.usb_connected:
      if self.usb_disconnected_ts is None:
        self.usb_disconnected_ts = now
      elif now - self.usb_disconnected_ts > PARAM_UPDATE_TIME:
        self.usb_connected = False
        self.usb_connected_ts = None
        self.usb_unknown = False


class Device:
  def __init__(self):
    self._ignition = False
    self._interaction_time: float = -1
    self._override_interactive_timeout: int | None = None
    self._interactive_timeout_callbacks: list[Callable] = []
    self._prev_timed_out = False
    self._awake: bool = True

    self._params = Params()
    self._offroad_brightness: int = BACKLIGHT_OFFROAD
    self._brightness_level: int = self._params.get("BrightnessLevel", return_default=True)
    self._last_brightness: int = 0
    self._brightness_filter = FirstOrderFilter(BACKLIGHT_OFFROAD, BACKLIGHT_RC, 1 / gui_app.target_fps)
    self._brightness_thread: threading.Thread | None = None
    self._brightness_event = threading.Event()
    self._brightness_target: int = 0

    # the last moment the driving screen had a reason to be looked at
    self._onroad_active_time: float = 0.0
    self._prev_ui_status: UIStatus | None = None
    self._was_dimmed: bool = False

  @property
  def awake(self) -> bool:
    return self._awake

  def set_override_interactive_timeout(self, timeout: int | None) -> None:
    # Override the interactive timeout duration temporarily
    self._override_interactive_timeout = timeout
    self._reset_interactive_timeout()

  @property
  def interactive_timeout(self) -> int:
    if self._override_interactive_timeout is not None:
      return self._override_interactive_timeout

    ignition_timeout = 10 if gui_app.big_ui() else 5
    return ignition_timeout if ui_state.ignition else 30

  def _reset_interactive_timeout(self) -> None:
    self._interaction_time = time.monotonic() + self.interactive_timeout

  def add_interactive_timeout_callback(self, callback: Callable):
    self._interactive_timeout_callbacks.append(callback)

  def update(self):
    self._start_brightness_thread()  # start thread after manager forks ui

    # do initial reset
    if self._interaction_time <= 0:
      self._reset_interactive_timeout()

    self._update_onroad_activity()
    self._update_brightness()
    self._update_wakefulness()

  def _start_brightness_thread(self):
    if self._brightness_thread is None or not self._brightness_thread.is_alive():
      self._brightness_thread = threading.Thread(target=self._brightness_worker, daemon=True)
      self._brightness_thread.start()

  def _brightness_worker(self):
    drop_realtime()
    while True:
      self._brightness_event.wait()
      self._brightness_event.clear()
      HARDWARE.set_screen_brightness(self._brightness_target)

  def set_offroad_brightness(self, brightness: int | None):
    if brightness is None:
      brightness = BACKLIGHT_OFFROAD
    self._offroad_brightness = min(max(brightness, 0), 100)

  def set_brightness_level(self, level: int):
    # 0 restores the automatic behavior, any other value is a fixed percentage
    self._brightness_level = level
    self._brightness_filter.x = self._target_brightness()  # skip the ramp so the new setting is visible right away

  def _update_onroad_activity(self) -> None:
    """Track the last thing that gave the driving screen a reason to be bright."""
    status = ui_state.status
    status_changed = self._prev_ui_status is not None and status != self._prev_ui_status
    self._prev_ui_status = status

    # an alert is the screen asking to be looked at, so it counts the same as a touch. so does
    # openpilot handing over or taking back, which is the other moment the screen is worth reading.
    alerting = ui_state.started and ui_state.sm['selfdriveState'].alertSize != 0
    touched = any(ev.left_down for ev in gui_app.mouse_events)

    if not ui_state.started or touched or alerting or status_changed:
      self._onroad_active_time = time.monotonic()

  def _onroad_dim_level(self) -> float | None:
    """The brightness to hold once the driving screen has been left alone, or None to leave it."""
    timer = ui_state.onroad_dim_timer
    if not timer or not ui_state.started:
      return None
    if time.monotonic() < self._onroad_active_time + timer:
      return None
    return float(ui_state.onroad_dim_level)

  def _target_brightness(self) -> float:
    dimmed = self._onroad_dim_level()

    if self._brightness_level:
      # a fixed brightness is a ceiling here, not an override. dimming may only ever darken.
      return float(self._brightness_level) if dimmed is None else min(float(self._brightness_level), dimmed)

    clipped_brightness = float(self._offroad_brightness)

    if ui_state.started and ui_state.light_sensor >= 0:
      clipped_brightness = ui_state.light_sensor

      # CIE 1931 - https://www.photonstophotos.net/GeneralTopics/Exposure/Psychometric_Lightness_and_Gamma.htm
      if clipped_brightness <= 8:
        clipped_brightness = clipped_brightness / 903.3
      else:
        clipped_brightness = ((clipped_brightness + 16.0) / 116.0) ** 3.0

      clipped_brightness = float(np.interp(clipped_brightness, [0, 1], [BRIGHTNESS_MIN, 100]))

    return clipped_brightness if dimmed is None else min(clipped_brightness, dimmed)

  def _update_brightness(self):
    dimmed = self._onroad_dim_level() is not None
    if dimmed != self._was_dimmed:
      if dimmed:
        self._brightness_filter.update_alpha(ONROAD_DIM_RC)
      else:
        # a driver reaching for the screen is not going to wait out a fade
        self._brightness_filter.update_alpha(BACKLIGHT_RC)
        self._brightness_filter.x = self._target_brightness()
      self._was_dimmed = dimmed

    brightness = self._brightness_filter.update(self._target_brightness())
    gui_app.set_dim(1 - brightness / BACKLIGHT_MIN)
    brightness = round(max(brightness, BACKLIGHT_MIN))
    if not self._awake:
      brightness = 0

    if brightness != self._last_brightness:
      self._brightness_target = brightness
      self._brightness_event.set()
      self._last_brightness = brightness

  def _update_wakefulness(self):
    # Handle interactive timeout
    ignition_just_turned_off = not ui_state.ignition and self._ignition
    self._ignition = ui_state.ignition

    if ignition_just_turned_off or any(ev.left_down for ev in gui_app.mouse_events):
      self._reset_interactive_timeout()

    interaction_timeout = time.monotonic() > self._interaction_time
    if interaction_timeout and not self._prev_timed_out:
      for callback in self._interactive_timeout_callbacks:
        callback()
    self._prev_timed_out = interaction_timeout

    self._set_awake(ui_state.ignition or not interaction_timeout or PC)

  def _set_awake(self, on: bool):
    if on != self._awake:
      self._awake = on
      cloudlog.debug(f"setting display power {int(on)}")
      HARDWARE.set_display_power(on)
      gui_app.set_should_render(on)


# Global instance
ui_state = UIState()
device = Device()
