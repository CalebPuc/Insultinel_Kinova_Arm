"""Run local sonar and mouth workers and supervise the live demo from the Pi."""

import argparse
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.distance_receiver import DistanceReader
from core.face_client import FaceClient
from core.gate import Gate
from core.link import LAB, MAX_AGE, OMEN, PI, Poll, Server, number, sample


class Hub:
    def __init__(self, stop, muted=False, camera_only=False):
        self.stop, self.muted = stop, muted
        self.camera_only = camera_only
        self.sonar = None if camera_only else DistanceReader()
        self.face = FaceClient()
        self.vision = Poll(OMEN, "/vision", interval=.06)
        self.arm = Poll(LAB, "/arm", interval=.08)
        self.gate = Gate()
        self.status = (dict(active=False, state="WAIT", reason="starting", distance_m=None), time.monotonic())

    def local_sonar(self):
        row = self.sonar.snapshot()
        arrival = time.monotonic()
        stamp = row.get("captured_at")
        age = time.time() - stamp if number(stamp) else None
        data = {key: row[key] for key in
                ("session", "seq", "distance_m", "raw_distance_m", "valid", "simulated", "reason") if key in row}
        if age is None or not -.02 <= age <= MAX_AGE:
            data.update(valid=False, distance_m=None)
            if age is not None:
                data["reason"] = "Pi range sample stale"
            return data, arrival
        return data, arrival - max(0., age)

    def sonar_reply(self):
        row, observed = self.local_sonar()
        return sample(row, observed)

    def status_reply(self):
        row, observed = self.status
        return sample(row, observed)

    def run(self, workers):
        last, last_print = None, 0.
        while not self.stop.is_set():
            if workers is not None and workers.poll() is not None:
                raise RuntimeError("a Pi worker stopped; see ~/insultinel-pi-workers.log")
            sonar = {} if self.camera_only else self.local_sonar()[0]
            row = self.gate.check(self.arm.get(), self.vision.get(), sonar, self.face.ready, self.face.reason,
                                  muted=self.muted, camera_only=self.camera_only)
            self.face.set_active(row["speech_requested"])
            now = time.monotonic()
            self.status = row, now
            key = row["state"], row["reason"]
            if key != last or now - last_print >= 5.:
                detail = f" | #{row['person_id']}" if row["active"] else ""
                if number(row["distance_m"]):
                    detail += f": {row['distance_m']:.2f} m"
                sonar_info = f" | sonar {row['sonar_m']:.2f} m" if number(row["sonar_m"]) else f" | sonar {row['sonar_reason']}"
                if self.camera_only:
                    sonar_info = ""
                print(f"{row['state']}: {row['reason']}{detail}{sonar_info} | mouth {row['face_reason']}", flush=True)
                last, last_print = key, now
            self.stop.wait(.05)

    def close(self):
        self.face.close()
        self.vision.close()
        self.arm.close()
        if self.sonar is not None:
            self.sonar.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers-dir", type=Path, default=Path.home() / "pi")
    parser.add_argument("--workers-existing", action="store_true", help="reuse one already running local Pi worker pair")
    parser.add_argument("--mute", action="store_true", help="test detection and data delivery without speech or mouth animation")
    parser.add_argument("--camera-only", action="store_true", help="leave the sonar worker off")
    args = parser.parse_args()
    worker_script = "say_insult.py" if args.camera_only else "start_pi.sh"
    if not args.workers_existing and not (args.workers_dir / worker_script).is_file():
        parser.error(f"missing {args.workers_dir / worker_script}; keep the calibrated existing Pi install")

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    hub = Hub(stop, args.mute, args.camera_only)
    workers = server = worker_log = None
    try:
        routes = {"/status": hub.status_reply}
        if not args.camera_only:
            routes["/sonar"] = hub.sonar_reply
        server = Server(PI, routes)
        if not args.workers_existing:
            path = Path.home() / "insultinel-pi-workers.log"
            worker_log = path.open("w", encoding="utf-8")
            command = [sys.executable, "-u", worker_script] if args.camera_only else ["bash", worker_script]
            workers = subprocess.Popen(command, cwd=args.workers_dir, start_new_session=True,
                                       stdin=subprocess.DEVNULL, stdout=worker_log, stderr=subprocess.STDOUT)
            print(f"Local sonar and face worker logs: {path}", flush=True)
        if args.mute:
            print("MUTED: target data still goes to the lab; mouth and audio stay off.", flush=True)
        hub.run(workers)
    finally:
        hub.close()
        if server is not None:
            server.close()
        if workers is not None and workers.poll() is None:
            workers.terminate()
            try:
                workers.wait(timeout=7)
            except subprocess.TimeoutExpired:
                # start_pi.sh owns its workers; clean up this private group only
                import os
                try:
                    os.killpg(workers.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                workers.wait()
        if worker_log is not None:
            worker_log.close()


if __name__ == "__main__":
    main()
