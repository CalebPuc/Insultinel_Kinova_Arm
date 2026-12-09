import importlib.util
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.distance_receiver import DistanceReader
from core.face_client import FaceClient
from core.gate import Gate
from core.link import Poll, Reading, Server, read, sample
from linux.arm_station import JOINTS, ParkWatch
from pi import start_pi as hub_app
from windows import vision as omen


TARGET = dict(active=True, person_id=2, distance_m=1.25, bearing_deg=1.5,
              session="vision-session", seq=21, sonar_seq=15,
              sonar_session="sonar-session", sonar_age_upper_s=.1)
SONAR = dict(valid=True, simulated=False, session="sonar-session", seq=15, distance_m=1.25)
ARM = dict(ready=True, physical=True, park_id="park")


def reading(data, now, age=.04, lag=.01):
    return Reading(data, now - age, lag, now)


def wait_for(check, seconds=4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(.02)
    raise AssertionError("condition did not become true")


class TestLinks(unittest.TestCase):
    def test_ignores_remote_wall_clock_and_bounds_network_delay(self):
        origin = time.monotonic() - .2

        def reply():
            packet = sample({"captured_at": 4_000_000_000}, origin)
            time.sleep(.03)
            return packet

        server = Server(0, {"/test": reply})
        self.addCleanup(server.close)
        row = read(server.server_port, "/test")
        self.assertGreaterEqual(row.age_upper(), .229)
        self.assertLess(row.age_upper(), .4)
        self.assertGreaterEqual(2 * row.uncertainty, .028)

    def test_stale_reply_cannot_refresh_itself(self):
        stamp = time.monotonic() - .7
        server = Server(0, {"/test": lambda: sample({"active": True}, stamp)})
        self.addCleanup(server.close)
        listener = Poll(server.server_port, "/test")
        self.addCleanup(listener.close)
        wait_for(lambda: listener.latest)
        self.assertIsNone(listener.get())

    def test_age_uses_bound_and_matches_in_local_clock(self):
        sensor = omen.TunnelSonar("127.0.0.1", 1)
        self.addCleanup(sensor.close)
        sensor.poll.close()
        now = time.monotonic()
        local_clock = time.time() + 7200
        sensor.update(reading(SONAR, now, .04, .05))
        with patch.object(omen, "time", SimpleNamespace(monotonic=lambda: now, time=lambda: local_clock)):
            packet = sensor.snapshot_at(local_clock - .045)
            self.assertEqual(packet["distance_m"], 1.25)
            self.assertAlmostEqual(local_clock - packet["captured_at"], .04, places=4)
            self.assertNotIn("association_uncertain", packet["diagnostic"])
            # Point estimates agree within .15, but the full interval does not.
            packet = sensor.snapshot_at(local_clock - .16)
            self.assertTrue(packet["diagnostic"]["association_uncertain"])


class TestVirtualReaction(unittest.TestCase):
    def test_acknowledged_speech_triggers_one_pulse_then_rearms(self):
        from windows.sim_lunge import SimLunge
        sim = SimLunge()
        cue = dict(state="ACTIVE", association="camera_only", speech_requested=True, face_reason="enabled")
        self.assertEqual(sim.advance(dict(cue, face_reason="disabled"), 1.0), 0)
        self.assertEqual(sim.advance(cue, 2.0), 0)
        self.assertGreater(sim.advance(cue, 2.18), .99)
        self.assertEqual(sim.advance(cue, 3.1), 0)
        self.assertEqual(sim.advance(dict(cue, speech_requested=False), 3.9), 0)
        self.assertEqual(sim.advance(cue, 4.0), 0)
        self.assertGreater(sim.advance(cue, 4.18), .99)


class TestEligibility(unittest.TestCase):
    def test_wait_confirm_reset_and_mute(self):
        gate = Gate()

        def evaluate(n, *, vision=TARGET, sonar=SONAR, arm=ARM, face=True, muted=False):
            return gate.check(reading(arm, n), reading(vision, n), sonar, face, "disabled", now=n, muted=muted)

        self.assertEqual(evaluate(1)["state"], "CONFIRMING")
        self.assertIsNone(evaluate(2.9)["distance_m"])
        self.assertTrue(evaluate(3.01)["speech_requested"])
        for fault in (dict(vision=dict(TARGET, active=False, reason="duke_cue_detected")),
                      dict(vision=dict(TARGET, bearing_deg=8)),
                      dict(vision=dict(TARGET, distance_m=4.1)),
                      dict(vision=dict(TARGET, sonar_age_upper_s=.49)),
                      dict(sonar=dict(SONAR, valid=False)),
                      dict(arm=dict(ARM, ready=False)),
                      dict(arm=dict(ARM, physical=False)),
                      dict(face=False)):
            result = evaluate(3.02, **fault)
            self.assertFalse(result["speech_requested"], fault)
            self.assertIsNone(result["distance_m"], fault)
        self.assertEqual(evaluate(3.1)["state"], "CONFIRMING")
        row = evaluate(5.11, muted=True)
        self.assertTrue(row["active"])
        self.assertFalse(row["speech_requested"])
        self.assertEqual(evaluate(5.12, arm=dict(ARM, park_id="changed"))["state"], "CONFIRMING")


    def test_camera_only_without_a_range(self):
        live = dict(valid=True, camera_source="live", people=[{"id": 2, "apparel": "no_duke_cue"}])
        camera = dict(omen.camera_target(live), mode="camera_only", session="test", seq=3)
        gate = Gate()
        self.assertEqual(gate.check(reading(ARM, 1.), reading(camera, 1.), {}, True, "disabled",
                                    now=1., camera_only=True)["state"], "CONFIRMING")
        unsure = dict(live, people=[{"id": 2, "apparel": "unknown"}])
        camera.update(omen.camera_target(unsure), seq=4)
        row = gate.check(reading(ARM, 3.1), reading(camera, 3.1), {}, True, "disabled", now=3.1, camera_only=True)
        self.assertTrue(row["speech_requested"])
        self.assertIsNone(row["distance_m"])
        row = gate.check(reading(ARM, 3.2), None, {}, True, "enabled", now=3.2, camera_only=True)
        self.assertFalse(row["speech_requested"])
        for people in ([], [{"id": 2, "apparel": "duke_merch"}],
                       [{"id": 2}], live["people"] * 2):
            self.assertFalse(omen.camera_target(dict(live, people=people))["active"])

    def test_arm_disturbance_and_feedback_loss_require_reconfirmation(self):
        arm = ParkWatch()
        pose = (0.,) * len(JOINTS)
        arm.health("", 0.)
        arm.joints(pose, 0.)
        self.assertFalse(arm.confirm(.3)[0])
        for now in (.15, .30, .45, .55):
            arm.health("", now)
            arm.joints(pose, now)
        self.assertTrue(arm.confirm(.55)[0])
        self.assertFalse(arm.status(.81)["ready"])
        for now in (.85, 1.0, 1.18, 1.35):
            arm.health("", now)
            arm.joints(pose, now)
        self.assertFalse(arm.status(1.35)["ready"])
        self.assertTrue(arm.confirm(1.36)[0])
        arm.joints((.05,) + pose[1:], 1.37)
        self.assertFalse(arm.status(1.37)["ready"])
        self.assertIn("moved", arm.status(1.38)["reason"])
        arm.joints(pose, 1.39)
        self.assertFalse(arm.status(1.39)["ready"])


@unittest.skipUnless(os.getenv("INSULTINEL_TEST_RADAR") and os.getenv("INSULTINEL_TEST_MOUTH"),
                     "set INSULTINEL_TEST_RADAR and INSULTINEL_TEST_MOUTH to exercise the installed protocols")
class TestInstalledProtocols(unittest.TestCase):
    def test_full_path_to_existing_local_mouth_and_expiry(self):
        scripts = Path(os.environ["INSULTINEL_TEST_RADAR"]).resolve()
        from sys import path
        path.insert(0, str(scripts))
        try:
            from radar_fusion import Fusion, Geometry
            from ultrasonic_pi import RangeServer
        finally:
            path.remove(str(scripts))
        spec = importlib.util.spec_from_file_location("test_mouth", os.environ["INSULTINEL_TEST_MOUTH"])
        mouth = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mouth)
        local_mouth = mouth.CommandState(.5)
        local_mouth.ready = True
        # Real wire protocol and leases, without running the GPIO or audio worker.
        face_service = mouth.FaceServer(("127.0.0.1", 0), local_mouth)
        threading.Thread(target=face_service.serve_forever, kwargs={"poll_interval": .05}, daemon=True).start()
        self.addCleanup(face_service.server_close)
        self.addCleanup(face_service.shutdown)

        range_service = RangeServer(port=0)
        self.addCleanup(range_service.close)
        stop = threading.Event()
        self.addCleanup(stop.set)
        no_echo = threading.Event()
        show_duke = threading.Event()
        sonar_seq = 0

        def sensor_worker():
            nonlocal sonar_seq
            while not stop.is_set():
                sonar_seq += 1
                valid = not no_echo.is_set()
                range_service.publish(dict(v=1, type="ultrasonic_range", session="ping",
                                           seq=sonar_seq, captured_at=time.time(), valid=valid, simulated=False,
                                           reason="ok" if valid else "no_echo",
                                           distance_m=1.25 if valid else None, target_associated=False))
                stop.wait(.1)

        threading.Thread(target=sensor_worker, daemon=True).start()
        pi_sonar_port = range_service.server_address[1]
        pi_face_port = face_service.server_address[1]
        # Allocate independent endpoints on one machine to stand in for SSH loopbacks.
        holder = {}
        arm_ready = threading.Event()
        arm_ready.set()
        arm_server = Server(0, {"/arm": lambda: sample(dict(ARM, ready=arm_ready.is_set()))})
        self.addCleanup(arm_server.close)
        pi_server = Server(0, {"/sonar": lambda: holder["hub"].sonar_reply(),
                               "/status": lambda: holder["hub"].status_reply() if holder else sample({"active": False})})
        self.addCleanup(pi_server.close)
        with patch.object(omen, "OMEN_PI", pi_server.server_port):
            output = omen.FusionOutput(port=0)
        self.addCleanup(output.close)
        with patch.multiple(hub_app, OMEN=output.server.server_port, LAB=arm_server.server_port,
                            DistanceReader=lambda: DistanceReader(port=pi_sonar_port),
                            FaceClient=lambda: FaceClient(port=pi_face_port)):
            hub = hub_app.Hub(stop)
        holder["hub"] = hub
        self.addCleanup(hub.close)
        relay = omen.TunnelSonar("127.0.0.1", pi_server.server_port)
        self.addCleanup(relay.close)
        hub_thread = threading.Thread(target=hub.run, args=(None,), daemon=True)
        hub_thread.start()
        self.addCleanup(lambda: (stop.set(), hub_thread.join(timeout=1)))
        fusion = Fusion(Geometry(aligned=True))
        video_stop = threading.Event()

        def camera_worker():
            while not stop.is_set() and not video_stop.is_set():
                camera_stamp = time.time()
                sensor = relay.snapshot_at(camera_stamp)
                if not sensor.get("diagnostic", {}).get("association_uncertain"):
                    label = "Duke merch - shirt DUKE text" if show_duke.is_set() else "No Duke merch detected"
                    people = [{"id": 2, "label": label, "box": [200, 100, 440, 450]}]
                    output.publish(fusion.update(people, [], 640, 480, camera_stamp, sensor))
                stop.wait(.04)

        threading.Thread(target=camera_worker, daemon=True).start()
        wait_for(lambda: local_mouth.status()["active"])
        self.assertEqual(read(pi_server.server_port, "/status").data["distance_m"], 1.25)
        show_duke.set()
        wait_for(lambda: not local_mouth.status()["active"], seconds=1.0)
        show_duke.clear()
        wait_for(lambda: local_mouth.status()["active"])
        no_echo.set()
        wait_for(lambda: not local_mouth.status()["active"], seconds=1.0)
        no_echo.clear()
        wait_for(lambda: local_mouth.status()["active"])
        arm_ready.clear()
        wait_for(lambda: not local_mouth.status()["active"], seconds=1.0)
        arm_ready.set()
        wait_for(lambda: local_mouth.status()["active"])
        video_stop.set()
        wait_for(lambda: not local_mouth.status()["active"], seconds=1.0)
        self.assertFalse(read(pi_server.server_port, "/status").data["active"])


if __name__ == "__main__":
    unittest.main()
