using Cxx = import "/include/c++.capnp";
$Cxx.namespace("cereal");

@0xb526ba661d550a59;

# custom.capnp: a home for empty structs reserved for custom forks
# These structs are guaranteed to remain reserved and empty in mainline
# cereal, so use these if you want custom events in your fork.

# DO rename the structs
# DON'T change the identifier (e.g. @0x81c2f05a394cf4af)

# published by modeld next to every modelV2. what the fork's own additions to the model loop
# decided this frame, for selfdrived's alerts and the UI to read
struct LaneAssist @0x81c2f05a394cf4af {
  # the road edge check, see controls/lib/road_edge.py
  leftEdgeDetected @0 :Bool;
  rightEdgeDetected @1 :Bool;
  # an automatic lane change is waiting on an edge on the signalled side right now
  laneChangeEdgeBlocked @2 :Bool;

  # the lane centering nudge, see controls/lib/blendful.py
  blendfulEnabled @3 :Bool;
  blendfulCurvature @4 :Float32;  # 1/m, added to the model's own
  blendfulTrust @5 :Float32;      # 0..1, how much of the fitted correction is being applied
  blendfulLeftProb @6 :Float32;
  blendfulRightProb @7 :Float32;
  blendfulLaneWidth @8 :Float32;  # m
  blendfulGoingAround @9 :Bool;   # the model is steering around something, so the nudge yields
  modelCurvature @10 :Float32;    # 1/m, the model's own, before the nudge
}

# speed limit signs read from the road camera, see selfdrive/speed_limit/signd.py
struct SpeedLimitCamera @0xaedffd8f31e7b55d {
  speedLimit @0 :Float32;      # m/s, the last sign that still counts. 0 without one
  readerLimit @1 :Float32;     # m/s, what the reader itself still holds, before our own rules
  signSpeedLimit @2 :Float32;  # m/s, its best guess for a sign it may be looking at
  signAgreement @3 :Float32;   # 0..1, how sure it is of that guess
  signInView @4 :Bool;         # the sign behind speedLimit is in the picture right now
  available @5 :Bool;          # false if the reader could not start on this device
  executionTime @6 :Float32;   # seconds of CPU per second, to judge what it costs
}

# the speed limit OpenStreetMap has for this road, see selfdrive/speed_limit/mapd.py
struct SpeedLimitMap @0xf35cc4560bbf6ec2 {
  speedLimit @0 :Float32;  # m/s, 0 where the map has none
  roadName @1 :Text;
  roadRef @2 :Text;        # the route number
  roadId @3 :Int64;
  onFreeway @4 :Bool;
  onRoad @5 :Bool;         # matched to a road
  tileLoaded @6 :Bool;     # there is a downloaded map for this spot
  areasReady @7 :UInt8;    # downloaded map areas around the car, out of areasNeeded
  areasNeeded @8 :UInt8;   # 0 until the first GPS fix
}

struct CustomReserved3 @0xda96579883444c35 {
}

struct CustomReserved4 @0x80ae746ee2596b11 {
}

struct CustomReserved5 @0xa5cd762cd951a455 {
}

struct CustomReserved6 @0xf98d843bfd7004a3 {
}

struct CustomReserved7 @0xb86e6369214c01c8 {
}

struct CustomReserved8 @0xf416ec09499d9d19 {
}

struct CustomReserved9 @0xa1680744031fdb2d {
}

struct CustomReserved10 @0xcb9fd56c7057593a {
}

struct CustomReserved11 @0xc2243c65e0340384 {
}

struct CustomReserved12 @0x9ccdc8676701b412 {
}

struct CustomReserved13 @0xcd96dafb67a082d0 {
}

struct CustomReserved14 @0xb057204d7deadf3f {
}

struct CustomReserved15 @0xbd443b539493bc68 {
}

struct CustomReserved16 @0xfc6241ed8877b611 {
}

struct CustomReserved17 @0xa30662f84033036c {
}

struct CustomReserved18 @0xc86a3d38d13eb3ef {
}

struct CustomReserved19 @0xa4f1eb3323f5f582 {
}
