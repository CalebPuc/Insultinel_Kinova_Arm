#!/usr/bin/env bash
set -eo pipefail
cd /opt/insultinel
source /opt/ros/jazzy/setup.bash
/usr/bin/python3 -u linux/arm_station.py --check-empty
printf 'Starting the single Kinova driver. Keep the arm area clear.\n'
printf 'Driver log: docker exec insultinel-integrated tail /tmp/insultinel-kinova.log\n'
setsid ros2 launch kortex_bringup gen3_lite.launch.py "robot_ip:=$1" gripper:=gen3_lite_2f \
    launch_rviz:=false </dev/null >/tmp/insultinel-kinova.log 2>&1 &
driver=$!
cleanup() {
    kill -INT "$driver" 2>/dev/null || true
    for _ in {1..45}; do
        kill -0 "$driver" 2>/dev/null || break
        sleep .2
    done
    kill -TERM "$driver" 2>/dev/null || true
    wait "$driver" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
/usr/bin/python3 -u linux/arm_station.py --driver-pid "$driver"
