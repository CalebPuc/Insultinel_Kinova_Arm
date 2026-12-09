# Linux / Kinova team handoff

Input: live camera clothing label plus a tentatively matched HC-SR04 echo.
Goal: provide a measured sensor distance only while a no-Duke-cue person is
eligible in the green forward cone (0.5-4.0 m, nominal +/-7.5 degrees).

Copy BOTH fusion_receiver.py and zone_policy.py into one folder on the VCM.
No camera models or GPU packages are needed on the VCM for this receiver.
Python standard library is sufficient for console/API mode.

The Omen must run duke_vision_radar.py with --serve-fusion, and its reverse
SSH tunnel must forward VCM localhost port 8767 to Omen localhost port 8767:

  ssh -N -o ExitOnForwardFailure=yes -R 8767:127.0.0.1:8767 YOUR_NETID@YOUR_VCM_HOST

## Console and Python API

From the receiver folder on Linux:

```bash
python3 fusion_receiver.py --zone-only
```

An eligible line contains active:true and distance_m:<meters>. Ineligible
lines contain active:false, distance_m:null, and a reason. Output repeats at
about 10 Hz; source sequence/timestamps distinguish repeated measurements.

Inside the existing Python program:

```python
from fusion_receiver import FusionReader

reader = FusionReader()
# keep this instance for the lifetime of the program
distance_m = reader.get_zone_distance_m()
# call repeatedly in your existing loop
# float: eligible measured sensor range; None: no eligible fresh target
target = reader.zone_target()
# target includes person_id, bearing_deg, source timestamps, reason
# close during program shutdown:
reader.close()
```

The first call is normally None while the background connection starts.
Never substitute zero for None. The range is NOT a camera-size estimate.

## ROS 2

In your sourced ROS 2 environment, from the receiver folder:

```bash
python3 fusion_receiver.py --ros
```

In another sourced terminal:

```bash
ros2 topic echo /guard/non_duke_distance
ros2 topic echo /guard/non_duke_target
```

Run each echo command in its own terminal; each blocks while it subscribes.

| Topic | Type | Contents |
|---|---|---|
| /guard/non_duke_distance | sensor_msgs/msg/Range | msg.range in meters; NaN when inactive |
| /guard/non_duke_target | std_msgs/msg/String | JSON active flag, ID, range, reason, timestamps |
| /guard/fused_detections | std_msgs/msg/String | Full camera/sonar packet for debugging |

For a valid Range, header.frame_id is ultrasonic_link and header.stamp is the
original sensor sample timestamp. The reading can come from anywhere in the
nominal sensor cone; it is only tentatively associated with a person.

Consumers must check math.isfinite(msg.range) AND timestamp freshness, and
have a local receipt timeout (e.g. 0.5 s). A dead receiver process cannot send
a final NaN. Do not treat +Inf/NaN/missing messages as clear space. The bridge
uses synchronized system time and requires use_sim_time false; do not compare
its hardware timestamps directly against Gazebo simulation time.

If ROS is in a container, ensure it can reach the VCM host's forwarded port.
A Linux host-networked container shares localhost; a bridged container does not.
All ROS nodes also need compatible domain/discovery configuration.

## Existing guard_brain.py interface

The version supplied earlier subscribes to /guard/person_position as
geometry_msgs/msg/PointStamped with header.frame_id=base_link. It does not
subscribe to this new distance topic. Its ENTER_RANGE was 3.0 m and EXIT_RANGE
3.3 m; the newly requested vision zone reaches 4.0 m.

Your brain integration must explicitly subscribe to the new distance/target
topic or import the Python reader, and decide how its distance thresholds
should relate to the 4 m vision zone. Sensor range and base-relative horizontal
distance are different quantities. Do not put the scalar directly in point.x
or rename the topic to person_position. A target position for arm aiming still
needs calibrated geometry and the arm pose/TF. This receiver issues no arm
motion commands and does not modify your existing brain.

No-Duke-cue is a visual merchandise state, not verified affiliation. Uncertain
labels do not activate output. Test data delivery while stationary before
connecting the value to behavior in Gazebo or on the physical arm.
