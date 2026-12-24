from openpilot.cereal import log
from openpilot.common.params import Params, UnknownKeyName
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.list_view import ListItem, multiple_button_item, toggle_item
from openpilot.system.ui.widgets.scroller_tici import Scroller
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.selfdrive.ui.layouts.settings.initial_cruise_speed import InitialCruiseSpeedControl
from openpilot.selfdrive.controls.lib.blinker_pause import ANY_SPEED_MPH, BLINKER_PAUSE_SPEEDS_MPH
from openpilot.selfdrive.controls.lib.lane_position import LANE_POSITION_OFFSETS_CM

PERSONALITY_TO_INT = log.LongitudinalPersonality.schema.enumerants

# seconds to wait before starting a lane change without a nudge, 0 keeps the nudge required
AUTO_LANE_CHANGE_TIMERS = (0, 1, 2, 3)

# seconds to wait after a turn signal cancels before steering comes back
BLINKER_PAUSE_DELAYS = (0, 1, 2, 3)

# the speeds in BLINKER_PAUSE_SPEEDS_MPH as they read on the buttons
BLINKER_PAUSE_SPEED_LABELS = ("Off", "20 mph", "40 mph", "Any")

# how early to warn about an upcoming curve, 0 is off. the levels index a table of lateral
# acceleration thresholds in curve_advisory.py rather than meaning anything on their own
CURVE_ADVISORY_LEVELS = (0, 1, 2, 3)

# seconds the driving screen goes untouched before it dims, 0 keeps it at full brightness
ONROAD_DIM_TIMERS = (0, 30, 60, 180)

# the brightness it dims to, as a percentage. 0 is the screen off entirely
ONROAD_DIM_LEVELS = (0, 10, 25, 50)

# how far over the speed limit the sign turns red, in the units on the screen, -1 is never
SPEED_LIMIT_WARNINGS = (-1, 0, 5, 10)

# onroad display settings that reclaim parts of the UI the stock build only uses to report
# longitudinal state. nothing for them to do on a car openpilot drives end to end.
LATERAL_ONLY_DISPLAY_TOGGLES = ("ShowLeadIndicator", "EngagementPathColor")

# Description constants
DESCRIPTIONS = {
  "OpenpilotEnabledToggle": tr_noop(
    "Use the openpilot system for adaptive cruise control and lane keep driver assistance. " +
    "Your attention is required at all times to use this feature."
  ),
  "DisengageOnAccelerator": tr_noop("When enabled, pressing the accelerator pedal will disengage openpilot."),
  "LongitudinalPersonality": tr_noop(
    "Standard is recommended. Aggressive follows closer, with firmer gas and braking. " +
    "Relaxed follows at the same distance as Standard, with gentler acceleration. " +
    "On supported cars, you can cycle through these personalities with your steering wheel distance button."
  ),
  "IsLdwEnabled": tr_noop(
    "Receive alerts to steer back into the lane when your vehicle drifts over a detected lane line " +
    "without a turn signal activated while driving over 31 mph (50 km/h)."
  ),
  "AutoLaneChangeTimer": tr_noop(
    "Nudge requires you to steer towards the turn signal before openpilot will change lanes. " +
    "Choosing a delay lets openpilot start the lane change on its own after that long, as long as the blind spot is clear. " +
    "The blind spot monitor and the 20 mph minimum speed still apply, and steering towards the signal always starts the change immediately."
  ),
  "BlinkerPauseSpeed": tr_noop(
    "openpilot holds the lane straight through a turn signal, so every junction and driveway is a fight with the wheel. " +
    "This hands steering back for as long as the signal is on, below the speed you pick. " +
    "At 20 mph nothing else changes, because openpilot would not offer a lane change down there anyway. " +
    "Above that a turn signal could just as easily mean a lane change, and openpilot cannot tell the two apart, " +
    "so the higher settings cover turns off faster roads and give up the automatic lane change below the same speed. " +
    "Once it starts, steering stays off until the signal cancels, so a signal left on leaves steering off."
  ),
  "BlinkerPauseDelay": tr_noop(
    "The shortest time to wait after the turn signal cancels before steering comes back. " +
    "The signal cancels as the wheel returns to center, which is the middle of a turn rather than the end of it, " +
    "so steering also waits until the wheel is close to where openpilot would be holding it. " +
    "Whichever of the two takes longer wins, up to a few seconds."
  ),
  "CurveAdvisory": tr_noop(
    "Show a warning when the speed you are carrying into an upcoming curve is high. " +
    "EyeSight holds its set speed through a bend, so nothing in the car says anything about this today. " +
    "The warning is silent and openpilot cannot slow this car, so acting on it is entirely up to you. " +
    "Late warns only about the sharpest curves, Early warns about gentler ones too."
  ),
  "LanePosition": tr_noop(
    "Where in the lane openpilot places the car. Centered is how it drives today. " +
    "The other positions move it toward one side, which helps on a narrow lane with a truck alongside, " +
    "or on a road where the crown or the camber puts you closer to one line than you would like. " +
    "It eases across over about half a second when steering engages, and returns to centered when it disengages."
  ),
  "MadsEnabled": tr_noop(
    "Keep steering active when adaptive cruise drops out. Steering starts the first time you engage cruise, " +
    "then stays on through brake presses and cancels until you switch EyeSight off with the button on the steering wheel. " +
    "Without this, anything that stops cruise also stops steering."
  ),
  "MadsMainSwitch": tr_noop(
    "Requires Keep Steering On Without Cruise. Switching cruise on is enough to start steering, with no set speed and no need to engage cruise. " +
    "EyeSight main is already on when the car starts, so tap the cruise button off and back on once openpilot is up. " +
    "Switching cruise off still stops steering."
  ),
  "AutoVehicleHold": tr_noop(
    "Switch Auto Vehicle Hold on by itself at the start of a drive, so the brakes hold at a stop without you keeping your foot down. " +
    "The car forgets this setting every time you switch it off, which is the only reason openpilot touches it. " +
    "It asks once, a few seconds in, and only if hold is off. After that the button on the touchscreen always wins."
  ),
  "DisableStopStart": tr_noop(
    "Switch the auto start-stop engine shutoff off by itself at the start of a drive, so the engine keeps running at a stop. " +
    "This is the same press as the (A) button on the touchscreen, which the car re-arms every time you start it. " +
    "It presses once, a few seconds in, and only if the shutoff is still armed."
  ),
  "ReverseGearDebounce": tr_noop(
    "Shifting into park runs the lever through reverse on the way, and openpilot acts on that the instant it sees it, " +
    "so a take control alert fires while steering is still on. This makes it wait a tenth of a second first. " +
    "Genuinely selecting reverse is detected that much later."
  ),
  "ShowLeadIndicator": tr_noop(
    "Mark the vehicle ahead on the driving screen. This car has no radar, so the marker follows the lead the driving model sees, " +
    "which is the closest available read on what the stock system is reacting to. " +
    "openpilot normally hides it unless it controls the gas and brake itself."
  ),
  "EngagementPathColor": tr_noop(
    "Turn the driving path green while openpilot is steering and white while it is not. " +
    "The path is normally green whenever the stock cruise owns the gas and brake, as it does on this car, " +
    "so without this it stays green whether or not anything is steering."
  ),
  "LeadDepartAlert": tr_noop(
    "Chime once when the car you are stopped behind starts to move. " +
    "EyeSight creeps after a lead by itself, but only while its cruise is engaged and holding, and it says nothing at all when it is not. " +
    "The lead comes from the comma's own camera, since this car has no radar, so it needs a clear view of the car ahead. " +
    "It waits until both of you have been still for a moment, then fires once as the gap opens."
  ),
  "OnroadDimTimer": tr_noop(
    "How long the driving screen may go untouched before it dims itself. " +
    "The screen is bright enough at night to light the cabin, and nothing on it needs reading on a straight road. " +
    "It comes back to full brightness the moment you touch it, and by itself for any alert " +
    "and whenever openpilot starts or stops steering, so nothing worth seeing is missed."
  ),
  "OnroadDimLevel": tr_noop(
    "How far down the driving screen dims once it has been left alone. Dark switches the backlight off entirely. " +
    "This only ever darkens the screen, so a fixed brightness setting is still the brightest it will go. " +
    "Requires a dim delay to be set."
  ),
  "ShowConfidenceBall": tr_noop(
    "A ball on the right of the driving screen that rides up a track as the driving model gets surer " +
    "of what it is looking at, green when it is confident and red when it is not. " +
    "It is the model's own read on whether it is about to hand the car back, so a ball sinking into " +
    "the red is worth a look at the road before openpilot asks for one. " +
    "It says nothing about the stock cruise, which is steering's only company on this car."
  ),
  "WideCameraLowSpeed": tr_noop(
    "Switch the driving screen to the wide angle camera below 22 mph (36 km/h), which shows far more of a junction " +
    "than the narrow camera can. It switches back above 34 mph (54 km/h). " +
    "This only changes the picture on screen. The driving model reads both cameras at every speed either way. " +
    "openpilot normally does this only when it controls the gas and brake, which it never does on this car."
  ),
  "ShowDebugPanel": tr_noop(
    "Put a button on the driving screen that opens these settings over the camera. " +
    "It saves leaving the road view to change one thing and coming back, which is the only way to judge " +
    "a setting against the piece of road that raised the question. " +
    "Turn it off to get the corner of the screen back once the testing is done."
  ),
  "Blendful": tr_noop(
    "Add a gentle pull toward the center of the lane on top of the driving model's own steering, " +
    "stronger when both lane lines are clear and gone when they are not. It lets go while the model is steering around " +
    "something, when a line jumps or the lane suddenly widens, as at an exit, during lane changes and while the turn signal pause " +
    "is holding steering off. " +
    "A thin blue line on the driving screen marks the center it is pulling toward. " +
    "This is an early feature, adapted from sunnypilot, so judge it on familiar roads first."
  ),
  "LaneChangeEdgeBlock": tr_noop(
    "Hold back an automatic lane change while the driving model sees the edge of the road, rather than another lane, " +
    "on the side you signal. Nudging the wheel still changes lanes, since the edge is a guess from the camera. " +
    "Above 20 mph (32 km/h), and only with automatic lane change on."
  ),
  "ShowSteeringArc": tr_noop(
    "Show an arc along the bottom of the driving screen that grows toward the side openpilot is steering, " +
    "by how much of the car's steering limit it is using. It turns orange close to the limit, " +
    "which is where a curve may need your hands."
  ),
  "ShowSaveButton": tr_noop(
    "Put a small button in the top right corner of the driving screen that keeps the last minute or more of road video. " +
    "It is the same bookmark as the flag in the sidebar, without having to open the sidebar first. " +
    "Bookmarked video is the last to go when the storage fills up, for the five newest bookmarks. " +
    "It keeps what the camera saw, not what the screen was showing."
  ),
  "SpeedLimitCamera": tr_noop(
    "Read speed limit signs with the road camera and show the last one on the driving screen. " +
    "US signs in mph only, and it can miss one. The number goes away after a turn onto another road, " +
    "or after five miles (8 km) without a new sign. " +
    "It never changes your speed. It uses some extra processing power while driving, and none when this is off."
  ),
  "SpeedLimitMaps": tr_noop(
    "Show the speed limit from OpenStreetMap where no sign has been read. " +
    "The maps around the car, about 100 miles (160 km) each way, download on Wi-Fi while parked and refresh every week. " +
    "Many small streets have no limit in the map, and some limits are out of date. " +
    "It never changes your speed. Map data by OpenStreetMap contributors."
  ),
  "ShowTurnSignals": tr_noop(
    "Show an arrow either side of your speed while a turn signal is on. " +
    "The stock driving screen has no turn signal readout at all, so nothing there says the signal is still running."
  ),
  "ShowStockBrake": tr_noop(
    "Show a bar under your speed when the stock system is braking, filling as the braking gets harder. " +
    "openpilot does not control the brakes on this car, so without this nothing on screen reports that EyeSight is slowing you down."
  ),
  "ShowBlindSpot": tr_noop(
    "Light a bar down the side of the screen while the blind spot monitor sees something there, " +
    "and tint that side's turn signal arrow to match. " +
    "An occupied blind spot is also the reason an automatic lane change will sit there and never start."
  ),
  "ShowBlindSpotGlow": tr_noop(
    "Light up the lane next to you in yellow while the blind spot monitor sees something there."
  ),
  "ShowBorderGlow": tr_noop(
    "Make the green border brighter, with a soft glow, while openpilot is engaged."
  ),
  "ShowSpeedGauge": tr_noop(
    "Show your speed, the speed limit and your cruise speed together in a gauge at the top left, clear of the rear view mirror. " +
    "The driver icon moves to the top right. Off brings back the usual layout, with your speed at the top center."
  ),
  "ShowSteeringOnly": tr_noop(
    "Show a badge under the set speed while openpilot is steering with no stock cruise underneath it. " +
    "This only happens with the steering toggles on. Without the badge the screen looks the same whether or not " +
    "anything is managing your speed."
  ),
  "SpeedLimitWarning": tr_noop(
    "Turn the speed limit sign red when you are this far over it. At 0 it turns red as soon as you are over the limit at all. " +
    "It goes by the speed on this screen, which can be a little lower than the one on the dashboard. " +
    "It needs one of the speed limit settings on, makes no sound, and does not slow the car."
  ),
  "ShowFollowingGap": tr_noop(
    "Show how many seconds you are behind the car ahead, above 10 mph (16 km/h). " +
    "It turns orange under 1.5 seconds and red under 1. " +
    "The distance is judged from the camera, so take it as close rather than exact. EyeSight keeps its own distance either way."
  ),
  "ShowHomeStatus": tr_noop(
    "Show the readiness summary beside the SETTINGS title on the home screen: drive count, calibration, and the learned steering delay. " +
    "It shares the title line, so hiding it frees no space on the screen."
  ),
  "AutoInstallUpdates": tr_noop(
    "Restart by itself to install an update that has finished downloading, once the car has been parked for 10 minutes. " +
    "The first start of a new version takes several minutes, and with this off that is the next time you start the car."
  ),
  # not a toggle on this page, but the compact grid shows it and every setting there has to be
  # able to explain itself
  "BrightnessLevel": tr_noop(
    "How bright the screen is. Auto follows the light sensor, which is what openpilot ships with. " +
    "The fixed levels hold the same brightness day and night, so the screen does not dim in a tunnel " +
    "or blind you after dark."
  ),
  "AlwaysOnDM": tr_noop("Enable driver monitoring even when openpilot is not engaged."),
  'RecordFront': tr_noop("Upload data from the cabin camera and help improve the driver monitoring algorithm."),
  "IsMetric": tr_noop("Display speed in km/h instead of mph."),
  "RecordAudio": tr_noop("Record and store microphone audio while driving. The audio will be included in the dashcam video in comma connect."),
}


class TogglesLayout(Widget):
  def __init__(self):
    super().__init__()
    self._params = Params()

    # param, title, desc, icon, needs_restart
    self._toggle_defs = {
      "OpenpilotEnabledToggle": (
        lambda: tr("Enable openpilot"),
        DESCRIPTIONS["OpenpilotEnabledToggle"],
        "chffr_wheel.png",
        True,
      ),
      "DisengageOnAccelerator": (
        lambda: tr("Disengage on Accelerator Pedal"),
        DESCRIPTIONS["DisengageOnAccelerator"],
        "disengage_on_accelerator.png",
        False,
      ),
      "MadsEnabled": (
        lambda: tr("Keep Steering On Without Cruise"),
        DESCRIPTIONS["MadsEnabled"],
        "chffr_wheel.png",
        # changes what the panda will allow, so it can only be applied at car init
        True,
      ),
      "MadsMainSwitch": (
        lambda: tr("Steer With The Cruise Switch"),
        DESCRIPTIONS["MadsMainSwitch"],
        "chffr_wheel.png",
        # changes what the panda will allow, so it can only be applied at car init
        True,
      ),
      "AutoVehicleHold": (
        lambda: tr("Turn On Brake Hold"),
        DESCRIPTIONS["AutoVehicleHold"],
        "warning.png",
        # changes what the panda will allow, so it can only be applied at car init
        True,
      ),
      "DisableStopStart": (
        lambda: tr("Turn Off Auto Engine Stop"),
        DESCRIPTIONS["DisableStopStart"],
        "warning.png",
        # changes what the panda will allow, so it can only be applied at car init
        True,
      ),
      "ReverseGearDebounce": (
        lambda: tr("Ignore Reverse While Shifting"),
        DESCRIPTIONS["ReverseGearDebounce"],
        "warning.png",
        False,
      ),
      "IsLdwEnabled": (
        lambda: tr("Enable Lane Departure Warnings"),
        DESCRIPTIONS["IsLdwEnabled"],
        "warning.png",
        False,
      ),
      "Blendful": (
        lambda: tr("Pull Toward Lane Center"),
        DESCRIPTIONS["Blendful"],
        "chffr_wheel.png",
        False,
      ),
      "LaneChangeEdgeBlock": (
        lambda: tr("Block Lane Change At Road Edge"),
        DESCRIPTIONS["LaneChangeEdgeBlock"],
        "warning.png",
        False,
      ),
      "ShowLeadIndicator": (
        lambda: tr("Show Lead Car Marker"),
        DESCRIPTIONS["ShowLeadIndicator"],
        "triangle.png",
        False,
      ),
      "EngagementPathColor": (
        lambda: tr("Color Path By Steering"),
        DESCRIPTIONS["EngagementPathColor"],
        "road.png",
        False,
      ),
      "WideCameraLowSpeed": (
        lambda: tr("Wide Camera At Low Speed"),
        DESCRIPTIONS["WideCameraLowSpeed"],
        "road.png",
        False,
      ),
      "ShowDebugPanel": (
        lambda: tr("Settings Button While Driving"),
        DESCRIPTIONS["ShowDebugPanel"],
        "settings.png",
        False,
      ),
      # the car indicator overlay, one switch per element. these report the car's own state rather
      # than openpilot's, so unlike the group above they mean something at any level of control.
      "ShowTurnSignals": (
        lambda: tr("Show Turn Signal Arrows"),
        DESCRIPTIONS["ShowTurnSignals"],
        "road.png",
        False,
      ),
      "ShowStockBrake": (
        lambda: tr("Show Stock Braking Bar"),
        DESCRIPTIONS["ShowStockBrake"],
        "warning.png",
        False,
      ),
      "ShowBlindSpot": (
        lambda: tr("Show Blind Spot Bars"),
        DESCRIPTIONS["ShowBlindSpot"],
        "warning.png",
        False,
      ),
      "ShowBlindSpotGlow": (
        lambda: tr("Show Blind Spot Glow"),
        DESCRIPTIONS["ShowBlindSpotGlow"],
        "warning.png",
        False,
      ),
      "ShowBorderGlow": (
        lambda: tr("Show Border Glow"),
        DESCRIPTIONS["ShowBorderGlow"],
        "road.png",
        False,
      ),
      "ShowSpeedGauge": (
        lambda: tr("Show Speed Gauge"),
        DESCRIPTIONS["ShowSpeedGauge"],
        "speed_limit.png",
        False,
      ),
      "ShowSteeringOnly": (
        lambda: tr("Show Steering Only Badge"),
        DESCRIPTIONS["ShowSteeringOnly"],
        "chffr_wheel.png",
        False,
      ),
      "ShowSteeringArc": (
        lambda: tr("Show Steering Arc"),
        DESCRIPTIONS["ShowSteeringArc"],
        "chffr_wheel.png",
        False,
      ),
      "ShowSaveButton": (
        lambda: tr("Show Save Button"),
        DESCRIPTIONS["ShowSaveButton"],
        "checkmark.png",
        False,
      ),
      "SpeedLimitCamera": (
        lambda: tr("Speed Limit from Signs"),
        DESCRIPTIONS["SpeedLimitCamera"],
        "speed_limit.png",
        False,
      ),
      "SpeedLimitMaps": (
        lambda: tr("Speed Limit from Maps"),
        DESCRIPTIONS["SpeedLimitMaps"],
        "speed_limit.png",
        False,
      ),
      "ShowFollowingGap": (
        lambda: tr("Show Following Gap"),
        DESCRIPTIONS["ShowFollowingGap"],
        "chffr_wheel.png",
        False,
      ),
      "ShowHomeStatus": (
        lambda: tr("Show Home Screen Status"),
        DESCRIPTIONS["ShowHomeStatus"],
        "settings.png",
        False,
      ),
      "AutoInstallUpdates": (
        lambda: tr("Install Updates While Parked"),
        DESCRIPTIONS["AutoInstallUpdates"],
        "settings.png",
        False,
      ),
      "AlwaysOnDM": (
        lambda: tr("Always-On Driver Monitoring"),
        DESCRIPTIONS["AlwaysOnDM"],
        "monitoring.png",
        False,
      ),
      "RecordFront": (
        lambda: tr("Record and Upload Cabin Camera"),
        DESCRIPTIONS["RecordFront"],
        "monitoring.png",
        True,
      ),
      "RecordAudio": (
        lambda: tr("Record and Upload Microphone Audio"),
        DESCRIPTIONS["RecordAudio"],
        "microphone.png",
        True,
      ),
      "IsMetric": (
        lambda: tr("Use Metric System"),
        DESCRIPTIONS["IsMetric"],
        "metric.png",
        False,
      ),
    }

    self._long_personality_setting = multiple_button_item(
      lambda: tr("Driving Personality"),
      lambda: tr(DESCRIPTIONS["LongitudinalPersonality"]),
      buttons=[lambda: tr("Aggressive"), lambda: tr("Standard"), lambda: tr("Relaxed")],
      button_width=255,
      callback=self._set_longitudinal_personality,
      selected_index=self._params.get("LongitudinalPersonality", return_default=True),
      icon="speed_limit.png"
    )

    auto_lane_change_timer = self._params.get("AutoLaneChangeTimer", return_default=True)
    self._auto_lane_change_setting = multiple_button_item(
      lambda: tr("Automatic Lane Change"),
      lambda: tr(DESCRIPTIONS["AutoLaneChangeTimer"]),
      buttons=[lambda: tr("Nudge"), "1s", "2s", "3s"],
      button_width=200,
      callback=self._set_auto_lane_change_timer,
      selected_index=AUTO_LANE_CHANGE_TIMERS.index(auto_lane_change_timer) if auto_lane_change_timer in AUTO_LANE_CHANGE_TIMERS else 0,
      icon="road.png",
    )

    blinker_pause_speed = self._params.get("BlinkerPauseSpeed", return_default=True)
    self._blinker_pause_setting = multiple_button_item(
      lambda: tr("Pause Steering On Turn Signal"),
      lambda: tr(DESCRIPTIONS["BlinkerPauseSpeed"]),
      buttons=[lambda label=label: tr(label) for label in BLINKER_PAUSE_SPEED_LABELS],
      button_width=200,
      callback=self._set_blinker_pause_speed,
      selected_index=BLINKER_PAUSE_SPEEDS_MPH.index(blinker_pause_speed) if blinker_pause_speed in BLINKER_PAUSE_SPEEDS_MPH else 1,
      icon="chffr_wheel.png",
    )

    blinker_pause_delay = self._params.get("BlinkerPauseDelay", return_default=True)
    self._blinker_pause_delay_setting = multiple_button_item(
      lambda: tr("Resume Steering After"),
      lambda: tr(DESCRIPTIONS["BlinkerPauseDelay"]),
      buttons=[lambda: tr("Now"), "1s", "2s", "3s"],
      button_width=200,
      callback=self._set_blinker_pause_delay,
      selected_index=BLINKER_PAUSE_DELAYS.index(blinker_pause_delay) if blinker_pause_delay in BLINKER_PAUSE_DELAYS else 1,
      icon="chffr_wheel.png",
    )

    curve_advisory = self._params.get("CurveAdvisory", return_default=True)
    self._curve_advisory_setting = multiple_button_item(
      lambda: tr("Curve Speed Warning"),
      lambda: tr(DESCRIPTIONS["CurveAdvisory"]),
      buttons=[lambda: tr("Off"), lambda: tr("Late"), lambda: tr("Normal"), lambda: tr("Early")],
      button_width=200,
      callback=self._set_curve_advisory,
      selected_index=CURVE_ADVISORY_LEVELS.index(curve_advisory) if curve_advisory in CURVE_ADVISORY_LEVELS else 0,
      icon="speed_limit.png",
    )

    speed_limit_warning = self._params.get("SpeedLimitWarning", return_default=True)
    self._speed_limit_warning_setting = multiple_button_item(
      lambda: tr("Red Speed Limit Sign"),
      lambda: tr(DESCRIPTIONS["SpeedLimitWarning"]),
      buttons=[lambda: tr("Off"), lambda: "0", lambda: "+5", lambda: "+10"],
      button_width=160,
      callback=self._set_speed_limit_warning,
      selected_index=SPEED_LIMIT_WARNINGS.index(speed_limit_warning) if speed_limit_warning in SPEED_LIMIT_WARNINGS else 0,
      icon="speed_limit.png",
    )

    lane_position = self._params.get("LanePosition", return_default=True)
    self._lane_position_setting = multiple_button_item(
      lambda: tr("Lane Position"),
      lambda: tr(DESCRIPTIONS["LanePosition"]),
      buttons=[lambda: tr("Far Left"), lambda: tr("Left"), lambda: tr("Center"), lambda: tr("Right"), lambda: tr("Far Right")],
      button_width=160,
      callback=self._set_lane_position,
      selected_index=LANE_POSITION_OFFSETS_CM.index(lane_position) if lane_position in LANE_POSITION_OFFSETS_CM else 2,
      icon="road.png",
    )

    self._toggles: dict[str, ListItem] = {}
    self._initial_cruise_speed = ListItem(
      title=lambda: tr("Initial Max Speed"),
      description=lambda: tr("Max speed when engaging openpilot. If you are already driving faster, your current speed is used. " +
                             "Resume restores the previous max speed. Changes apply the next time you engage."),
      action_item=InitialCruiseSpeedControl(),
      icon="speed_limit.png",
    )
    self._initial_cruise_speed.set_visible(lambda: ui_state.CP is not None and ui_state.has_longitudinal_control and not ui_state.CP.pcmCruise)
    self._locked_toggles = set()
    for param, (title, desc, icon, needs_restart) in self._toggle_defs.items():
      toggle = toggle_item(
        title,
        desc,
        self._params.get_bool(param),
        callback=lambda state, p=param: self._toggle_callback(state, p),
        icon=icon,
      )

      try:
        locked = self._params.get_bool(param + "Lock")
      except UnknownKeyName:
        locked = False
      toggle.action_item.set_enabled(not locked)

      # Make description callable for live translation
      additional_desc = ""
      if needs_restart and not locked:
        additional_desc = tr("Changing this setting will restart openpilot if the car is powered on.")
      toggle.set_description(lambda og_desc=toggle.description, add_desc=additional_desc: tr(og_desc) + (" " + tr(add_desc) if add_desc else ""))

      # track for engaged state updates
      if locked:
        self._locked_toggles.add(param)

      self._toggles[param] = toggle

      # insert longitudinal personality after NDOG toggle
      if param == "DisengageOnAccelerator":
        self._toggles["LongitudinalPersonality"] = self._long_personality_setting
        self._toggles["InitialCruiseSpeedKph"] = self._initial_cruise_speed

      # with the two settings the sign comes from
      if param == "SpeedLimitMaps":
        self._toggles["SpeedLimitWarning"] = self._speed_limit_warning_setting

      # keep the curve warning with the other thing that only warns the driver, and group
      # automatic lane change with the other lane related setting
      if param == "IsLdwEnabled":
        self._toggles["CurveAdvisory"] = self._curve_advisory_setting
        self._toggles["LanePosition"] = self._lane_position_setting
        self._toggles["AutoLaneChangeTimer"] = self._auto_lane_change_setting
        # the other two settings a turn signal reaches, and the delay only means anything with
        # the pause on, so keep the three of them together and in that order
        self._toggles["BlinkerPauseSpeed"] = self._blinker_pause_setting
        self._toggles["BlinkerPauseDelay"] = self._blinker_pause_delay_setting
    self._scroller = Scroller(list(self._toggles.values()), line_separator=True, spacing=0)

    ui_state.add_engaged_transition_callback(self._update_toggles)

  def _update_state(self):
    if ui_state.sm.updated["selfdriveState"]:
      personality = PERSONALITY_TO_INT[ui_state.sm["selfdriveState"].personality]
      if personality != ui_state.personality and ui_state.started:
        self._long_personality_setting.action_item.set_selected_button(personality)
      ui_state.personality = personality

  def show_event(self):
    super().show_event()
    self._scroller.show_event()
    self._update_toggles()

  def _update_toggles(self):
    ui_state.update_params()
    self._initial_cruise_speed.action_item.refresh()

    if ui_state.CP is not None:
      self._long_personality_setting.action_item.set_enabled(ui_state.has_longitudinal_control)
      for param in LATERAL_ONLY_DISPLAY_TOGGLES:
        self._toggles[param].action_item.set_enabled(not ui_state.has_longitudinal_control)

    # TODO: make a param control list item so we don't need to manage internal state as much here
    # refresh toggles from params to mirror external changes
    for param in self._toggle_defs:
      self._toggles[param].action_item.set_state(self._params.get_bool(param))

    self._update_blinker_pause_dependents(self._params.get("BlinkerPauseSpeed", return_default=True))

    # these toggles need restart, block while engaged
    for toggle_def in self._toggle_defs:
      if self._toggle_defs[toggle_def][3] and toggle_def not in self._locked_toggles:
        self._toggles[toggle_def].action_item.set_enabled(not ui_state.engaged)

  def _render(self, rect):
    self._scroller.render(rect)

  def _toggle_callback(self, state: bool, param: str):
    self._params.put_bool(param, state, block=True)
    if param == "IsMetric":
      self._update_toggles()

    if self._toggle_defs[param][3]:
      self._params.put_bool("OnroadCycleRequested", True, block=True)

  def _set_auto_lane_change_timer(self, button_index: int):
    self._params.put("AutoLaneChangeTimer", AUTO_LANE_CHANGE_TIMERS[button_index], block=True)

  def _update_blinker_pause_dependents(self, speed_mph: int):
    # the delay says nothing with the pause off, and a pause with no speed limit takes every
    # signal before the lane change assist can see one
    self._blinker_pause_delay_setting.action_item.set_enabled(speed_mph > 0)
    self._auto_lane_change_setting.action_item.set_enabled(speed_mph < ANY_SPEED_MPH)

  def _set_blinker_pause_speed(self, button_index: int):
    speed_mph = BLINKER_PAUSE_SPEEDS_MPH[button_index]
    self._params.put("BlinkerPauseSpeed", speed_mph, block=True)
    # _update_toggles only runs on show and on engaged transitions, so grey the others here too
    self._update_blinker_pause_dependents(speed_mph)

  def _set_blinker_pause_delay(self, button_index: int):
    self._params.put("BlinkerPauseDelay", BLINKER_PAUSE_DELAYS[button_index], block=True)

  def _set_lane_position(self, button_index: int):
    self._params.put("LanePosition", LANE_POSITION_OFFSETS_CM[button_index], block=True)

  def _set_speed_limit_warning(self, button_index: int):
    self._params.put("SpeedLimitWarning", SPEED_LIMIT_WARNINGS[button_index], block=True)

  def _set_curve_advisory(self, button_index: int):
    self._params.put("CurveAdvisory", CURVE_ADVISORY_LEVELS[button_index], block=True)

  def _set_longitudinal_personality(self, button_index: int):
    self._params.put("LongitudinalPersonality", button_index, block=True)
