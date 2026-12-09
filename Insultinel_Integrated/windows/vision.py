"""Run the existing FP16 vision with the Pi's monotonic age transport."""

import argparse
from collections import deque
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.link import MAX_AGE, OMEN, OMEN_PI, Poll, Server, number, sample


class TunnelSonar:
    """Keep each real ping at one projected capture time on this machine."""

    def __init__(self, host, port):
        self.lock = threading.Lock()
        self.history = deque(maxlen=10)
        self.current = None
        self.last_match = None
        self.poll = Poll(port, "/sonar", interval=.045, receive=self.update)

    def update(self, reading):
        with self.lock:
            if reading is None or reading.age_upper() > MAX_AGE:
                self.current = None
                self.history.clear()
                self.last_match = None
                return
            d = reading.data
            if (not isinstance(d.get("session"), str) or type(d.get("seq")) is not int
                    or d.get("simulated") is not False or d.get("valid") is not True
                    or not number(d.get("distance_m")) or not .02 <= d["distance_m"] <= 4.0):
                self.current = reading
                self.history.clear()
                self.last_match = None
                return
            if self.history:
                previous = self.history[-1]
                if d["session"] == previous.data["session"]:
                    if d["seq"] == previous.data["seq"]:
                        return
                    if d["seq"] < previous.data["seq"]:
                        self.current = None
                        self.history.clear()
                        self.last_match = None
                        return
                else:
                    self.history.clear()
                    self.last_match = None
            self.history.append(reading)
            self.current = reading

    @staticmethod
    def project(reading, mono, wall):
        if reading is None or reading.age_upper(mono) > MAX_AGE:
            return dict(valid=False, distance_m=None, reason="no_fresh_pi_range")
        result = dict(reading.data)
        result["captured_at"] = wall + (reading.midpoint - mono)
        result["diagnostic"] = dict(
            reported_distance_m=result.get("distance_m"),
            reported_reason=result.get("reason"),
            source_age_ms=round(1000 * reading.age_upper(mono), 1),
            uncertainty_s=reading.uncertainty,
        )
        return result

    def snapshot_at(self, frame_stamp):
        with self.lock:
            current = self.current
            mono, wall = time.monotonic(), time.time()
            latest = self.project(current, mono, wall)
            if not latest["valid"] or not number(frame_stamp):
                return latest
            frame_mono = mono + frame_stamp - wall
            candidates = [r for r in self.history if r.age_upper(mono) <= MAX_AGE
                          and (self.last_match is None or r.data["seq"] >= self.last_match)
                          and abs(frame_mono - r.midpoint) + r.uncertainty <= .15]
            if candidates:
                best = min(candidates, key=lambda r: abs(frame_mono - r.midpoint) + r.uncertainty)
                self.last_match = best.data["seq"]
                return self.project(best, mono, wall)
            # keep a valid raw range visible even if it cannot be assigned to a person
            latest["diagnostic"]["association_uncertain"] = True
            return latest

    def close(self):
        self.poll.close()


def camera_target(fused):
    people = fused.get("people", [])
    if not fused.get("valid") or fused.get("camera_source") != "live" or fused.get("simulated"):
        return {"active": False, "reason": "waiting for live camera"}
    if len(people) != 1:
        return {"active": False, "reason": "need exactly one person in frame"}
    person = people[0]
    apparel = person.get("apparel")
    if apparel not in {"no_duke_cue", "unknown"}:
        return {"active": False, "reason": "Duke cue detected" if apparel == "duke_merch" else "waiting for an apparel label"}
    return {"active": True, "person_id": person["id"],
            "reason": "apparel uncertain" if apparel == "unknown" else "no Duke cue visible"}


class NoSonar:
    def __init__(self, *_):
        pass

    def snapshot_at(self, _):
        return dict(valid=False, reason="camera_only")

    def close(self):
        pass


class FusionOutput:
    """Called by the existing radar for each finished frame."""

    def __init__(self, port=OMEN, camera_only=False):
        self.camera_only = camera_only
        self.packet = None
        self.status = Poll(OMEN_PI, "/status", interval=.2)
        try:
            self.server = Server(port, {"/vision": self.vision})
        except OSError:
            self.status.close()
            raise

    def publish(self, fused):
        mono, wall = time.monotonic(), time.time()
        camera = fused.get("captured_at")
        if not number(camera) or not -.05 <= wall - camera <= MAX_AGE:
            self.packet = None
            return
        target = fused["zone_target"]
        sonar = fused.get("ultrasonic", {})
        result = dict(session=fused["session"], seq=fused["seq"],
                      active=False, reason=target.get("reason", "no_target"))
        camera_mono = mono - max(0., wall - camera)
        if self.camera_only:
            result.update(camera_target(fused), mode="camera_only")
            self.packet = (result, camera_mono, None)
            return
        ping = target.get("range_captured_at")
        ping_upper = None
        if target["active"] and number(ping):
            uncertainty = sonar.get("diagnostic", {}).get("uncertainty_s")
            if (number(uncertainty) and 0 <= uncertainty <= .09 and
                    abs(camera - ping) + uncertainty <= .15):
                ping_upper = mono - max(0., wall - ping + uncertainty)
                result.update(active=True, person_id=target["person_id"],
                              distance_m=target["distance_m"], bearing_deg=target["bearing_deg"],
                              sonar_session=sonar.get("session"), sonar_seq=target["sensor_seq"])
            else:
                result["reason"] = "camera_sonar_time_mismatch"
        self.packet = (result, camera_mono, ping_upper)

    def vision(self):
        packet = self.packet
        if packet is None:
            return sample(dict(active=False, reason="waiting_for_camera"))
        row, stamp, ping_upper = packet
        envelope = sample(dict(row), stamp)
        outgoing = envelope["data"]
        if envelope["age_s"] > MAX_AGE:
            outgoing.update(active=False, reason="camera_stale", distance_m=None, person_id=None)
        if outgoing["active"] and not self.camera_only:
            outgoing["sonar_age_upper_s"] = time.monotonic() - ping_upper
            if outgoing["sonar_age_upper_s"] > MAX_AGE:
                outgoing.update(active=False, reason="matched_sonar_stale", distance_m=None, person_id=None)
        return envelope

    def output_status(self):
        reading = self.status.get()
        return reading.data if reading is not None else dict(state="WAIT", reason="Pi link not ready")

    def close(self):
        self.server.close()
        self.status.close()


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--vision-dir", type=Path, required=True)
    args.add_argument("--camera", type=int, default=1)
    args.add_argument("--upright", action="store_true")
    args.add_argument("--aligned", action="store_true")
    args.add_argument("--camera-only", action="store_true")
    args.add_argument("--sim-lunge", action="store_true", help="animate a virtual arm in the desktop window")
    options = args.parse_args()
    if options.sim_lunge and not options.camera_only:
        args.error("--sim-lunge needs --camera-only")
    models = options.vision_dir.resolve()
    if not (models / "duke_vision_radar.py").is_file():
        args.error(f"missing duke_vision_radar.py in {models}")
    sys.path.insert(0, str(models))
    import duke_vision_radar as radar

    # let the radar display an unassigned raw range during uncertain timing
    original_update = radar.Fusion.update

    def guarded_update(self, people, objects, width, height, frame_stamp, sensor, **kwargs):
        if sensor.get("diagnostic", {}).get("association_uncertain") and sensor.get("valid"):
            # without an admissible ping, never let legacy fusion confirm a target
            packet = original_update(self, people, objects, width, height, frame_stamp,
                                     dict(sensor, valid=False, reason="camera_sonar_time_mismatch"), **kwargs)
            packet["ultrasonic"].update(distance_m=sensor["distance_m"], valid=True,
                                        reason="camera_sonar_time_mismatch")
            return packet
        return original_update(self, people, objects, width, height, frame_stamp, sensor, **kwargs)

    def draw_delivery(image, packet):
        status = packet.get("output_transport", {})
        state = status.get("state", "WAIT")
        distance = status.get("distance_m")
        text = (f"LAB OUTPUT: #{status.get('person_id')} | {distance:.2f} m | " +
                (f"mouth {status.get('face_reason', 'starting')}" if status.get("speech_requested") else "muted")
                if state == "ACTIVE" and number(distance)
                else f"LAB OUTPUT: no target | {state}: {status.get('reason', 'waiting')}")
        h, w = image.shape[:2]
        if h >= 775:
            radar.cv2.rectangle(image, (10, 690), (w-10, 775), (68,91,74), 1)
            radar.cv2.putText(image, text.replace("_", " ")[:88], (20, 723),
                              radar.cv2.FONT_HERSHEY_SIMPLEX, .44, (160, 220, 200), 1)
            if status.get("sonar_m") is not None:
                radar.cv2.putText(image, f"Pi sensor: {status['sonar_m']:.2f} m (raw target unassigned)",
                                  (20, 748), radar.cv2.FONT_HERSHEY_SIMPLEX, .42, (190, 180, 180), 1)

    import radar_view
    radar_view.draw_output_entry = draw_delivery
    radar.DistanceReader = TunnelSonar
    radar.RangeServer = FusionOutput
    radar.Fusion.update = guarded_update
    if options.camera_only:
        animation = None
        if options.sim_lunge:
            from sim_lunge import SimLunge
            animation = SimLunge()
        radar.DistanceReader = NoSonar
        radar.RangeServer = lambda port: FusionOutput(port, camera_only=True)
        radar.draw_sonar_guide = lambda *_: None
        radar.draw_range_status = lambda *_: None
        draw_label = radar.draw_person_label
        radar.draw_person_label = lambda img, box, title, color: draw_label(
            img, box, title.removesuffix(" | range unassigned"), color)

        def camera_view(image, packet, _hfov):
            status = packet.get("output_transport", {})
            line = f"{status.get('state', 'WAIT')}: {status.get('reason', 'waiting for Pi')}"
            y = image.shape[0] - 14
            radar.cv2.rectangle(image, (0, y - 24), (image.shape[1], image.shape[0]), (15, 15, 15), -1)
            radar.cv2.putText(image, line[:100], (10, y), radar.cv2.FONT_HERSHEY_SIMPLEX,
                              .55, (160, 220, 200), 1)
            if animation is not None:
                animation.draw(radar.cv2, image, status)
            return image

        radar.combined_view = camera_view
    sys.argv = [str(models / "duke_vision_radar.py"), "--engine", "cuda", "--camera", str(options.camera),
                "--parallel-detectors", "--serve-fusion", "--fusion-port", str(OMEN),
                "--range-port", str(OMEN_PI)]
    if options.aligned and not options.camera_only:
        sys.argv.append("--aligned")
    if not options.upright:
        sys.argv.append("--rotate180")
    radar.main()


if __name__ == "__main__":
    main()
