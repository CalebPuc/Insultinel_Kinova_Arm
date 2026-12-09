# Insultinel — integrated demo

The Pi measures the ultrasonic range and runs the mouth and speaker. The Omen reads the flipped USB Wyze camera and runs the existing FP16 CUDA models. The lab PC verifies that the physical Kinova is holding its presentation pose and receives the range on ROS 2. No VCM relay, extra clock-sync step, or separate Linux mouth tunnel is needed.

The demo uses a fixed presentation pose. Use the Kinova browser to grip and aim the face manually before starting the new lab launcher. This package does not send motion or gripper commands. Keep the robot's work area clear and follow the lab's procedure for gripping, supporting the payload, and powering the arm down.

## Copy once

Download and extract `Insultinel_Integrated.zip` in **Omen → Downloads**. In Omen PowerShell:

```powershell
cd "$HOME\Downloads"
scp -i "$HOME\.ssh\insultinel_pi" -r .\Insultinel_Integrated sentinel@172.28.184.107:/home/sentinel/
```

Then on the **lab Linux host**, outside Docker:

```bash
scp -i "$HOME/.ssh/insultinel_lab_pi" -r sentinel@172.28.184.107:/home/sentinel/Insultinel_Integrated "$HOME/"
```

Keep the Omen's working `Duke_Radar_FP16_Runtime\duke_radar` folder and its existing CUDA Python environment. The launcher also checks for the CUDA environment in the original `Duke_Radar_Fusion` folder. Keep the Pi's patched `~/pi` folder, including `start_pi.sh`, the pigpio mouth script and its calibrated settings, and the WAV files. This package does not replace those files. If the Pi Wi-Fi address has changed, use its current `hostname -I` address for the Omen, and use the correct address for the lab.

## Start each run

Before the first run, stop the old Insultinel controllers and any duplicate Pi mouth or sonar processes. Leave the physical Kinova connection on its established wired link at `192.168.1.10`. On the first run, check the ROS driver takeover with the gripper unloaded. For the full run, use the web app to secure the head and park it facing the demo area. Support the head during the handoff to ROS. Aim the HC-SR04 and the camera lens in the same direction, and leave the web app's controls alone once ROS takes over. Put the Wyze USB cable on the Omen and close Windows Camera.

1. **Pi (Pi shell, as `sentinel`):**

   ```bash
   pgrep -x pigpiod >/dev/null || sudo /usr/local/bin/pigpiod -l
   cd ~/Insultinel_Integrated
   python3 -u pi/start_pi.py
   ```

   A `WAIT` while the other machines start is normal. The launcher owns its two local workers and logs them to `~/insultinel-pi-workers.log`. If you deliberately left one working worker pair running, use `python3 -u pi/start_pi.py --workers-existing` instead. The optional `--mute` allows the full data and park check with the mouth and sound off.

2. **Omen (PowerShell):**

   ```powershell
   cd "$HOME\Downloads\Insultinel_Integrated"
   powershell -NoProfile -ExecutionPolicy Bypass -File .\windows\Start-Omen.ps1 -Aligned
   ```

   Use `-Aligned` only after checking the physical mounting. The defaults are Wyze camera 1 and 180° rotation. `-Camera 0` selects the other camera; `-Upright` disables rotation. `-PiSsh`, `-VisionDir`, and `-PythonExe` override the defaults.

3. **Lab Linux host (outside Docker):**

   ```bash
   cd ~/Insultinel_Integrated
   bash linux/start_lab.sh
   ```

   Use `bash linux/start_lab.sh --wired` instead if you set up [the optional dedicated Pi cable](WIRED_LINK.md). The launcher starts one host-networked ROS Jazzy container and one Kinova driver. Once the terminal asks you to check the grip and pose, verify them and type **PARK** then Enter on the lab PC. This records the actual stable joint positions. If the arm or gripper moves, or the lab loses joint feedback, inspect the setup and confirm `PARK` again. The earlier v1.1 controller and MoveIt do not need to be run for this parked demo. If one physical driver is already running in the host-networked `insultinel` container, reuse it rather than starting a second one:

   ```bash
   INSULTINEL_EXISTING_CONTAINER=insultinel bash linux/start_lab.sh
   ```

   You can add `--wired` to that command. This variant leaves that container and driver running when you exit.

## What a pass looks like

1. Omen shows the camera, a Pi range, and a **LAB OUTPUT** entry. A radar ring can show a bearing even while there is no associated distance.
2. Use one consenting tester in plain apparel, centered in the cone and outside the arm workspace. A clear ultrasonic return around 1–2 m is a good first test if the workspace layout allows it. Give the classifier time to settle. The radar can show **CONFIRMING** while it checks two seconds of continuous eligibility.
3. Lab prints **ACTIVE** and the measured meters. The Pi starts the mouth and audio. Moving out of the cone, showing a Duke cue, obstructing the echo, or typing `STOP` on the lab PC removes the active output. A **SCANNING** state includes the reason; visible apparel does not establish affiliation.

The cutoff is 0.5–4.0 m, within ±7.5°, with a unique tentative echo association. An ultrasonic reflection is not a verified person position. Linux data is a ROS `std_msgs/msg/String` on `/insultinel/target`; its JSON contains `active`, `reason`, `distance_m`, `person_id`, and `sensor_seq`, among other status fields. `distance_m` is null when inactive. The data is for the demo, not a motion goal.

To inspect the live ROS message on the lab host (substitute `insultinel` if you reused that container):
```bash
docker exec insultinel-integrated bash -lc 'source /opt/ros/jazzy/setup.bash; ros2 topic echo /insultinel/target --once'
```

If the Pi says `Pi mouth: ...`, inspect `tail -n 25 ~/insultinel-pi-workers.log` on the Pi. `mouth disabled` by itself is normal while waiting. If its local service says port 8768 is already in use, stop the extra worker rather than opening another mouth connection. If ROS does not become ready, inspect `docker exec insultinel-integrated tail -n 25 /tmp/insultinel-kinova.log` on the lab PC. If an SSH listener is in use on startup, close the earlier copy of the corresponding launcher first.

To stop, type **STOP** on the lab PC to disable the demo. Support the head and follow the lab's arm shutdown procedure before stopping the driver. Press **Q** on the Omen radar and **Ctrl+C** in the Pi and lab launchers. The software does not automatically open the gripper or move the Kinova on exit.
