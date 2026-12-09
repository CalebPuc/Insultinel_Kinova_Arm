# Insultinel: current source and demo runtime

This archive separates the live demo, the team’s earlier simulation, and the optional locally triggered physical gesture. It contains no video footage, virtual environments, SSH keys, or original training images.

| Folder | Use |
| --- | --- |
| Insultinel_Integrated | Current Windows–Pi–Linux application and tests. See CAMERA_ONLY.md for startup. |
| Duke_Radar_FP16_Runtime/duke_radar | Omen vision code, four FP16 ONNX models, metrics, dependencies, and setup scripts. Extract the parent folder to Windows Downloads, or point Start-Omen.ps1 at the extracted duke_radar with -VisionDir. |
| Pi_Face_Reference | Archived face worker, WAV files, timing schedules, and sonar bench source. Use the existing calibrated ~/pi setup on the real Pi; do not overwrite it with this reference copy. |
| Insultinel_Lab_Gesture | Separate, local operator gesture runner. The captured start pose is present and the review flag is false. Confirm the exact saved path with the mounted payload before enabling it. Do not substitute this file for a different, already reviewed deployment file without checking it. |
| Training | Apparel and accessory dataset collection and classifier training scripts. The supplied manifests preserve dataset provenance; training images are not bundled. |
| Team_Simulation | The team’s earlier simulation snapshot, retained as a record; it is not the entry point for the camera-only demo. |

The live Windows launcher uses -CameraOnly for the lab demo and -SimLunge for the on-screen animation. The mounted Wyze receives the 180° correction by default; pass -Upright if it is physically upright. The Pi uses --camera-only for the live demo. The ultrasonic sensor shown in the portfolio footage was an earlier Windows–Pi bench integration, not a requirement for the camera-only pathway. The camera does not trigger physical arm motion.

The current camera policy accepts "Unsure" and "No Duke cue" toward the same tracked person's two-second timer. A detected Duke cue blocks the response. The included Linux launcher explicitly loads Jazzy in the container and uses the system Python for the ROS monitor. ROS, pigpio, the camera setup and SSH authorization still need to be configured on the relevant machines.

The original course materials and third-party model notices are retained in their respective folders.
