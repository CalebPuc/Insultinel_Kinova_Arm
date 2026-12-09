# Quick start: Gazebo simulation

Everything runs inside the course Docker container on one Linux computer
(the VCM or your own). No Pi, Omen or webcam is needed with `--scenario`.

## Once per computer
1. Put this folder in `~/workspaces/Insultinel_Integration`.
2. `docker pull ghcr.io/mems-intro-to-robotics/mems-robotics-toolkit:kinova-jazzy-latest`

## Every session
**Terminal 1 (VCM desktop): start the container**
```bash
xhost +local:docker
docker run --rm -it --name lab06 --net=host --gpus all \
  -e DISPLAY=$DISPLAY -e ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST -e ROS_DOMAIN_ID=42 \
  -v /tmp/.X11-unix:/tmp/.X11-unix:ro -v ~/workspaces:/root/workspaces \
  ghcr.io/mems-intro-to-robotics/mems-robotics-toolkit:kinova-jazzy-latest
```
(Drop `--gpus all` on a computer without an NVIDIA GPU.) Then, still in terminal 1:
```bash
source /root/workspaces/Insultinel_Integration/insultinel_env.sh
ros2 launch kortex_bringup kortex_sim_control.launch.py sim_gazebo:=true robot_type:=gen3_lite \
  gripper:=gen3_lite_2f dof:=6 use_sim_time:=true launch_rviz:=false
```
Wait until the arm appears in Gazebo.

**Terminal 2: MoveIt + RViz**
```bash
docker exec -it lab06 bash
source /root/workspaces/Insultinel_Integration/insultinel_env.sh
ros2 launch kinova_gen3_lite_moveit_config sim.launch.py use_sim_time:=true
```
Wait for `Ready to take commands for planning group arm.`

**Terminal 3: check, then run the controller**
```bash
docker exec -it lab06 bash
source /root/workspaces/Insultinel_Integration/insultinel_env.sh
ros2 topic hz /joint_states                 # steady rate, then Ctrl+C
ros2 service list | grep compute_fk         # /compute_fk
python3 linux/run_insultinel.py --arm ros --face dry-run --scenario demo
```

Before the first `--arm ros` run, in `config.json` under `"arm"`: check the
poses in RViz, then set `"poses_verified": true` and `"use_sim_time": true`.

## Stop (reverse order)
Ctrl+C in terminal 3 (controller) first, then terminal 2, then terminal 1.

If the launch commands above differ from your course's, use the course's.
