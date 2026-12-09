# Startup and shutdown

This package adds the controller and startup wrappers. Keep the Omen's working Duke Radar installation, CUDA environment, camera settings, and models. Do not extract this package over that installation. Copy this whole integration folder to the Linux computer; copy its `pi` folder to the Pi. The Windows wrapper can run from any folder on the Omen.

The launchers are provided as files; they have not connected to your devices or been exercised on the physical arm. Run the local demo and component checks in the main README before a combined hardware run.

## Connections

| Source | Destination | Connection |
| --- | --- | --- |
| Omen sensor reader | Pi ultrasonic service | Omen `127.0.0.1:8876` forwarded through SSH to Pi `127.0.0.1:8766` |
| Linux fusion reader | Omen vision service | Reverse SSH forward from Linux/VCM `127.0.0.1:8767` to Omen `127.0.0.1:8767` |
| Linux face client | Pi mouth service | Linux `127.0.0.1:8768` forwarded through SSH to Pi `127.0.0.1:8768` |

Use your actual SSH usernames/addresses or aliases in place of `PI_USER@PI_HOST` and `NETID@VCM_HOST`. The Windows and Linux computers can use different SSH keys for the Pi. The launchers reuse SSH configuration and keys already installed on each computer. They use batch authentication, require host-key verification, and stop when their own SSH processes fail. Before using them, sign into each required destination interactively once, verify its host fingerprint, and confirm key authentication works without a password prompt. No private keys belong in this project.

Linux must accept the Omen's reverse SSH forward. Open the Omen's fusion connection to the *same Linux machine* running the controller. When ROS runs in a container, run the Linux launcher in that container with host networking, as in the course setup, so `127.0.0.1` reaches the host's reverse forward. A bridged container has a separate localhost. The default mouth route also needs Linux to reach the Pi over SSH. If campus networking blocks that new path, use the optional Omen mouth bridge below, which reuses the already established Omen-to-Pi and Omen-to-Linux SSH routes.

Keep the Pi, Omen, and Linux system clocks synchronized. Existing fusion rejects stale camera/range data and cross-machine timestamp mismatches. Hardware vision freshness uses wall-clock timestamps even if arm-only simulation uses ROS simulated time.

## 1. Start the Pi workers

Connect and select your Bluetooth speaker in the Pi's normal audio user session. Use the same account/environment with which `pw-play` already works. From the copied `pi` directory:

```bash
pw-play insult_0.wav
bash start_pi.sh
```

`start_pi.sh` starts the ultrasonic server and the new mouth server together. Keep its terminal open. Ctrl+C stops both. Do not also run old copies of either worker or their optional services. The new mouth server initially keeps the mouth closed and waits for Linux commands. The ultrasonic program remains the supplied implementation, using its existing default `lgpio` backend and GPIO23/GPIO24.

The Pi needs the existing sensor dependencies, the `RPi.GPIO` module used by your original servo code, and `pw-play`. The account needs permission to access the relevant GPIO devices. Run the audio process as your normal user, rather than using `sudo` to work around GPIO permissions, so it can reach that user's PipeWire and Bluetooth output. Preserve the existing ultrasonic voltage divider and wiring. The mouth uses physical pin 11 (BCM17), separately from the sensor's physical pins 16/18 (BCM23/24).

For a transport-only test without GPIO or audio:

```bash
bash start_pi.sh --dry-run
```

This marks the sensor data simulated, so the production vision receiver will reject it for activation. It is for component checks, not a way to trigger the real arm.

## 2. Start the Windows side

Close other applications using the webcam and stop the old manually launched sensor/fusion tunnels. In PowerShell on the Omen, run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\windows\start_windows.ps1 `
  -PiSsh PI_USER@PI_HOST `
  -VcmSsh NETID@VCM_HOST `
  -VisionDir "$HOME\Downloads\Duke_Radar_FP16_Runtime\duke_radar"
```

Change `VisionDir` to your actual working FP16 `duke_radar` folder. The wrapper opens the Pi sensor tunnel and Linux fusion tunnel, then invokes the existing `run_omen_fp16.ps1`. That launcher keeps its normal camera-1, 180-degree rotation, CUDA, and parallel-detector defaults. Add `-Camera 0` if needed, `-Upright` to disable rotation, or `-Diagnostics` for diagnostic overlays. `-PythonExe` can select an existing CUDA Python explicitly. `-PiKey` and `-VcmKey` optionally select key files when your SSH configuration does not already do so.

Keep this PowerShell window open. Q in the vision window exits the application; the wrapper then stops its tunnels. A tunnel failure also stops its vision process. It only terminates processes that it started. Camera and sonar must retain the aligned mounting assumed by the supplied vision launcher.

## 3. Start Linux last

Source the course ROS environment and your workspace as usual, or let `start_linux.sh` source them:

```bash
export ROS_WORKSPACE="$HOME/workspaces/YOUR_PROJECT/ros2_ws"
```

The shell wrapper defaults to `/opt/ros/jazzy/setup.bash`; set `ROS_SETUP` if the ROS installation is elsewhere. It sources `$ROS_WORKSPACE/install/setup.bash` when that variable is set.

For a connection and behavior check using live vision and a simulated arm/mouth:

```bash
bash linux/start_linux.sh --arm dry-run --face dry-run
```

For a live Pi mouth check while retaining a simulated arm:

```bash
bash linux/start_linux.sh --arm dry-run --face tcp --pi-ssh PI_USER@PI_HOST
```

For the physical arm, first verify the proposed joint poses, joint limits and directions, motion scaling, and attached-face clearance. Update the configuration for the actual setup and set `arm.poses_verified` to `true` only after checking it. Then use:

```bash
bash linux/start_linux.sh \
  --arm ros --face tcp --pi-ssh PI_USER@PI_HOST \
  --bringup real --robot-ip ROBOT_IP
```

Replace `ROBOT_IP` with the address posted at the station. The launch commands follow the real-arm section of the supplied lab manual:

```bash
ros2 launch kortex_bringup gen3_lite.launch.py robot_ip:=ROBOT_IP gripper:=gen3_lite_2f launch_rviz:=false
ros2 launch kinova_gen3_lite_moveit_config robot.launch.py robot_ip:=ROBOT_IP launch_driver:=false
```

If the driver and MoveIt are already running in your usual terminals, omit `--bringup real` and `--robot-ip`; `--bringup existing` is the default. For a simulated ROS arm, start your existing simulation and simulation MoveIt launch manually, then use `--arm ros --bringup existing`. Do not run the real-driver launcher alongside the simulation.

The Linux launcher opens its Pi mouth SSH tunnel when `--face tcp` is selected and starts the controller last. The controller performs its own readiness checks before behavior begins. Keep this terminal open. Startup defaults to dry-run arm and face; real arm commands require the explicit `--arm ros` option and the verified-pose setting. A dependency exiting stops this launcher's controller and remaining children.

Options: `--config /path/to/config.json`, `--ssh-key /path/to/key`, and `--pi-face-port 8768`. The local mouth port follows `config.json`'s `face.port`; the direct SSH supervisor expects its `face.host` to remain `127.0.0.1`. Run only one Linux launcher: direct tunnel mode checks for an occupied mouth tunnel port.

### Optional mouth route through the Omen

If the Linux machine cannot SSH directly to the Pi, add `-BridgeMouth` to the Windows command. On the existing Omen-to-Pi SSH connection, it creates an additional loopback forward from Omen port 8878 to Pi mouth port 8768. On the existing Omen-to-Linux SSH connection, it creates a reverse loopback forward from Linux port 8768 to Omen port 8878. This gives Linux the same local face endpoint through the Omen.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\windows\start_windows.ps1 `
  -PiSsh PI_USER@PI_HOST -VcmSsh NETID@VCM_HOST `
  -VisionDir "C:\path\to\your\duke_radar" -BridgeMouth
```

Then tell the Linux launcher to use that already forwarded mouth endpoint. It creates no additional SSH connection and does not require `--pi-ssh`:

```bash
bash linux/start_linux.sh --arm dry-run --face tcp --face-tunnel existing
```

For the full arm command, add `--arm ros --bringup real --robot-ip ROBOT_IP` in place of `--arm dry-run`. Keep `--face-tunnel existing`. Choose either this Omen bridge or the direct Linux-to-Pi tunnel for a run; both would compete for Linux port 8768. Optional Windows `-MouthRelayPort` and `-LinuxMouthPort` change the default 8878/8768 ports; match `config.json`'s `face.port` to `-LinuxMouthPort`. All listeners remain bound to loopback. The Windows launcher owns and stops its bridge forwards with its other tunnels.

## Routine startup after the optional Pi setup

1. Power on the Pi and arm; check that the speaker is connected and selected.
2. Start the Windows wrapper and confirm live camera/distance data.
3. Start the Linux wrapper with the desired arm/face options.

Linux is the final start/stop point for interaction behavior. The Windows camera/GPU program remains on the Omen and the GPIO/audio programs remain on the Pi.

## Optional: start the Pi workers automatically

After manual operation succeeds, run this once **as the normal Pi audio user**, without sudo:

```bash
bash install_services.sh
```

This installs and enables two `systemd --user` services using the current folder and Python interpreter. It does not start a second copy over manually running workers. Stop `start_pi.sh`, then start the services:

```bash
systemctl --user start insultinel-ultrasonic insultinel-face
systemctl --user status insultinel-ultrasonic insultinel-face
journalctl --user -u insultinel-ultrasonic -u insultinel-face -f
```

The face service requests the user's PipeWire socket and WirePlumber service. The user manager supplies the runtime directory for that audio session. For boot without logging into the desktop, enable lingering once:

```bash
sudo loginctl enable-linger "$USER"
```

Lingering starts the user manager; it does not guarantee that the Bluetooth speaker reconnects or is selected. Verify audio playback after an actual reboot before relying on automatic startup. Raspberry Pi Connect remains useful for connecting/selecting the speaker and checking logs. Rerun the installer if you move the folder or change Python environments. Use `PI_PYTHON=/absolute/path/to/python3 bash install_services.sh` to select an existing compatible environment.

To return to manual startup:

```bash
systemctl --user disable --now insultinel-ultrasonic insultinel-face
```

## Shutdown

1. Press Ctrl+C in the **Linux launcher**. It gives the controller time to send mouth-off and cancel motion while ROS and the mouth tunnel still run, then stops only the driver/MoveIt/tunnel processes it owns. The arm holds; shutdown does not perform an automatic parking movement.
2. Q in the Omen vision window stops vision and the Windows wrapper's tunnels.
3. Stop the Pi manual launcher with Ctrl+C, or stop its user services when desired. Follow the arm station's normal power-down process.

If driver/MoveIt were started separately, stop those terminals separately after the controller has exited. A Pi command timeout also closes the mouth if its control connection disappears. Re-establishing a connection alone must not be taken as proof that all hardware is ready; check the controller and worker logs.

## Simulation in Gazebo (scripted visitor)

This shows the full behavior on the simulated Kinova without the vision
system, Pi or webcam: the same controller and state machine, with
`--scenario` supplying a scripted visitor in place of live vision
(`linux/scenarios.py`).

1. In the course container, start the simulation and its MoveIt launch as
   usual. Every terminal in the container must use the same `ROS_DOMAIN_ID`
   (for example, add `-e ROS_DOMAIN_ID=42` to `docker run`).
2. Check `idle_deg` and `lunge_deg` in `config.json` in RViz, then set
   `arm.poses_verified` to `true`. `--arm ros` refuses to start until then.
3. From this folder, in a sourced terminal in the same container:

   ```bash
   python3 linux/run_insultinel.py --arm ros --face dry-run --scenario demo
   # or: bash linux/start_linux.sh --arm ros --face dry-run --scenario demo
   ```

| `--scenario` | Shows |
|---|---|
| `demo` | nobody 10 s, visitor 15 s, nobody 15 s, repeating: scan, pause, confirm, lunge, insult, return |
| `flicker` | a 1 s label dropout; with `release_s` 0.2 it ends the encounter |
| `duke` | a Duke fan: the arm keeps scanning |
| `always` / `never` | a visitor who never leaves / an empty room |

Expected log, `demo`: `STATE scanning`, then at about 10 s `STATE confirming`,
about 2 s later `STATE lunging`, then `STATE insulting` with `DRY MOUTH TRUE`,
at about 25 s `STATE returning` and `DRY MOUTH FALSE`, then scanning again.
`SCENE` lines show the scripted state. Use `--face tcp` (with a mouth tunnel or
the Omen bridge) to drive the real Pi mouth from the scripted visitor.
`velocity_scale` 0.1 makes motions slow; raise it in `config.json` for the video.
Scenario input never goes through the live vision receiver, whose checks are
unchanged.

## Gripper (optional): close it on the face at startup

Off by default. When `"gripper": {"enabled": true}` and `--arm ros`, the
controller sends one close command right after connecting to ROS and before
any arm motion, then waits for it. Success means the fingers reached
`close_position` or stalled against the face (holding it). If it fails, the
controller stops with `ERROR: ...` before moving. Nothing ever opens the
gripper; open it by hand after stopping.

Find the values once, with the simulation or the arm running:

```bash
ros2 action list | grep -i grip            # exact action name for "action"
# Close the gripper by hand (RViz gripper group, or the Kinova Web App),
# with the face in place on the real arm, then read the finger joint:
ros2 topic echo /joint_states --once
# Try a value directly before enabling it:
ros2 action send_goal /gen3_lite_2f_gripper_controller/gripper_cmd \
  control_msgs/action/GripperCommand "{command: {position: 0.5, max_effort: 50.0}}"
```

Set `close_position` slightly past the point where the fingers touch the face,
start `max_effort` low and raise it until the face holds, then set
`"enabled": true`. Keep hands clear: the gripper closes as soon as the
controller starts. A bolted bracket remains more robust than grip force.

