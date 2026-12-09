"""Own one Omen-to-Pi SSH connection and one vision process."""

import argparse
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.link import OMEN, OMEN_PI, PI, read


def stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pi", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--vision-dir", required=True)
    parser.add_argument("--camera", default="1")
    parser.add_argument("--upright", action="store_true")
    parser.add_argument("--aligned", action="store_true")
    parser.add_argument("--camera-only", action="store_true")
    parser.add_argument("--sim-lunge", action="store_true")
    args = parser.parse_args()
    bridge = vision = None
    try:
        bridge = subprocess.Popen(["ssh", "-NT", "-i", args.key, "-o", "BatchMode=yes",
                                   "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=8",
                                   "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=2",
                                   "-L", f"127.0.0.1:{OMEN_PI}:127.0.0.1:{PI}",
                                   "-R", f"127.0.0.1:{OMEN}:127.0.0.1:{OMEN}", args.pi])
        deadline = time.monotonic() + 8.
        while time.monotonic() < deadline and bridge.poll() is None:
            try:
                read(OMEN_PI, "/status")
                break
            except (OSError, ValueError):
                time.sleep(.15)
        else:
            raise SystemExit("Pi hub unavailable. Start pi/start_pi.py first; check the SSH output above.")
        script = Path(__file__).with_name("vision.py")
        command = [sys.executable, "-u", str(script), "--vision-dir", args.vision_dir, "--camera", args.camera]
        if args.upright:
            command.append("--upright")
        if args.sim_lunge:
            command.append("--sim-lunge")
        if args.camera_only or args.sim_lunge:
            command.append("--camera-only")
        elif args.aligned:
            command.append("--aligned")
        else:
            print("Range will display. Target output requires -Aligned after checking the physical mounting.", flush=True)
        print("Starting the Wyze radar. Press Q in the window to quit.", flush=True)
        vision = subprocess.Popen(command)
        while vision.poll() is None:
            if bridge.poll() is not None:
                raise SystemExit("Pi SSH connection closed. Restart this launcher to reconnect.")
            time.sleep(.1)
        return vision.returncode
    except KeyboardInterrupt:
        return 130
    finally:
        stop(vision)
        stop(bridge)


if __name__ == "__main__":
    sys.exit(main())
