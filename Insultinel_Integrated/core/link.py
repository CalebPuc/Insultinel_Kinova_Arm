"""Small loopback links carried by SSH. Only elapsed time crosses machines."""

from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import threading
import time

HOST = "127.0.0.1"
PI = 8790
OMEN = 8791
LAB = 8792
OMEN_PI = 8879
LAB_PI = 8890
MAX_AGE = .5
TIMEOUT = .18
MAX_BODY = 8192


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def sample(data, observed=None):
    now = time.monotonic()
    return {"v": 1, "age_s": max(0, now - observed) if observed is not None else 0., "data": data}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, routes):
        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                self.request.settimeout(TIMEOUT)
                super().setup()

            def log_message(self, *_):
                pass

            def do_GET(self):
                action = routes.get(self.path)
                if action is None:
                    self.send_error(404)
                    return
                body = json.dumps(action(), allow_nan=False, separators=(",", ":")).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except OSError:
                    pass

        super().__init__((HOST, port), Handler)
        self.thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": .1}, daemon=True)
        self.thread.start()

    def close(self):
        self.shutdown()
        self.server_close()
        self.thread.join()


@dataclass(frozen=True)
class Reading:
    data: dict
    midpoint: float
    uncertainty: float
    received: float

    def age_upper(self, now=None):
        return (time.monotonic() if now is None else now) - self.midpoint + self.uncertainty

    def transit_upper(self, now):
        return 2 * self.uncertainty + max(0., now - self.received)


def read(port, path, timeout=TIMEOUT):
    start = time.monotonic()
    con = HTTPConnection(HOST, port, timeout=timeout)
    try:
        con.request("GET", path)
        with con.getresponse() as response:
            if response.status != 200:
                raise ValueError(f"HTTP {response.status}")
            if not 0 < int(response.getheader("Content-Length", "0")) <= MAX_BODY:
                raise ValueError("invalid message length")
            packet = json.loads(response.read(MAX_BODY + 1))
    finally:
        con.close()
    end = time.monotonic()
    half = (end - start) / 2
    if (end - start > timeout or not isinstance(packet, dict) or packet.get("v") != 1
            or not isinstance(packet.get("data"), dict)
            or not number(packet.get("age_s")) or not 0 <= packet["age_s"] <= 60):
        raise ValueError("unusable or slow reply")
    return Reading(packet["data"], end - packet["age_s"] - half, half, end)


class Poll:
    def __init__(self, port, path, interval=.08, receive=None):
        self.latest = None
        self.path = path
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(port, interval, receive), daemon=True)
        self.thread.start()

    def _run(self, port, interval, receive):
        while not self.stop.is_set():
            start = time.monotonic()
            try:
                row = read(port, self.path)
            except (OSError, ValueError, HTTPException):
                row = None
            self.latest = row
            if receive is not None:
                receive(row)
            self.stop.wait(max(0, interval - (time.monotonic() - start)))

    def get(self):
        row = self.latest
        return row if row is not None and row.age_upper() <= MAX_AGE else None

    def close(self):
        self.stop.set()
        self.thread.join(timeout=.5)
