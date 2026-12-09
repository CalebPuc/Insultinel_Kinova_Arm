#!/usr/bin/env bash
set -euo pipefail
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
pi_ssh="${1:-sentinel@172.28.184.107}"
if [[ "$pi_ssh" == "--wired" ]]; then
    pi_ssh="sentinel@192.168.77.1"
fi
pi_key="${2:-$HOME/.ssh/insultinel_lab_pi}"
arm_ip="${3:-192.168.1.10}"
toolkit="ghcr.io/mems-intro-to-robotics/mems-robotics-toolkit:kinova-jazzy-latest"

show_tunnel_status() {
    local line last_warning=-10
    while IFS= read -r line; do
        if [[ "$line" == 'connect_to 127.0.0.1 port 8792: failed.' ]]; then
            if (( SECONDS - last_warning < 10 )); then continue; fi
            last_warning=$SECONDS
            line='Waiting for the lab ROS status listener on port 8792.'
        fi
        printf '%s\n' "$line" >&2
    done
}

ssh -NT -i "$pi_key" -o BatchMode=yes -o ExitOnForwardFailure=yes -o ConnectTimeout=7 \
    -o ServerAliveInterval=5 -o ServerAliveCountMax=2 \
    -L 127.0.0.1:8890:127.0.0.1:8790 -R 127.0.0.1:8792:127.0.0.1:8792 "$pi_ssh" 2> >(show_tunnel_status) &
link_pid=$!
trap 'kill "$link_pid" 2>/dev/null || true; wait "$link_pid" 2>/dev/null || true' EXIT
cd "$root"
python3 - "$link_pid" "$arm_ip" <<'PY'
import os, socket, sys, time
from core.link import LAB_PI, read
for i in range(35):
    try:
        os.kill(int(sys.argv[1]), 0)
    except ProcessLookupError:
        raise SystemExit("Pi SSH tunnel exited; check the SSH key, address, or listeners.")
    try:
        read(LAB_PI, "/status")
        break
    except (OSError, ValueError):
        time.sleep(.2)
else:
    raise SystemExit("The Pi hub is unavailable. Start pi/start_pi.py on the Pi first.")
try:
    with socket.create_connection((sys.argv[2], 10000), timeout=3):
        pass
except OSError as error:
    raise SystemExit(f"Lab cannot reach the Kinova at {sys.argv[2]}:10000; check its wired connection ({error}).")
print("Pi link and wired Kinova reachable.")
PY

if [[ -n "${INSULTINEL_EXISTING_CONTAINER:-}" ]]; then
    docker cp "$root/." "$INSULTINEL_EXISTING_CONTAINER:/tmp/insultinel-demo"
    docker exec -it "$INSULTINEL_EXISTING_CONTAINER" bash -c '
        source /opt/ros/jazzy/setup.bash || exit 1
        exec /usr/bin/python3 -u /tmp/insultinel-demo/linux/arm_station.py
    '
    exit
fi

docker run --rm -it --name insultinel-integrated --net=host \
    -e ROS_DOMAIN_ID=0 -e ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST \
    -v "$root:/opt/insultinel:ro" "$toolkit" \
    bash /opt/insultinel/linux/in_container.sh "$arm_ip"
