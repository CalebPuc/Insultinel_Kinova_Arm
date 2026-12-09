"""Observe the real parked Kinova and publish its live demo status to ROS."""

import argparse
import json
import os
from pathlib import Path
import queue
import sys
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.link import LAB, LAB_PI, Poll, Server, number, sample

JOINTS = tuple(f"joint_{i}" for i in range(1, 7)) + ("right_finger_bottom_joint",)


class ParkWatch:
    def __init__(self):
        self.position = self.reference = self.still_reference = None
        self.park_id = None
        self.joint_time = self.health_time = self.still_since = float("-inf")
        self.problem = "waiting for one real Kinova driver"
        self.disarmed = "check the grip and pose, then type PARK on the lab PC"

    def health(self, problem, now):
        self.problem, self.health_time = problem, now

    def joints(self, positions, now):
        if (len(positions) != len(JOINTS) or not all(number(p) for p in positions)):
            self.position = None
            return
        if (self.still_reference is None or now - self.joint_time > .25
                or self.changed(positions, self.still_reference, .012)):
            self.still_reference, self.still_since = positions, now
        self.position, self.joint_time = positions, now

    @staticmethod
    def changed(a, b, limit):
        return any(abs(x - y) > limit for x, y in zip(a, b))

    def disarm(self, reason):
        self.reference = self.park_id = None
        self.disarmed = reason

    def status(self, now):
        problem = self.problem
        if now - self.health_time > .55:
            problem = "waiting for fresh Kinova controller feedback"
        if not problem and (self.position is None or now - self.joint_time > .25):
            problem = "waiting for fresh arm and gripper joint feedback"
        if problem and self.reference is not None:
            self.disarm("arm feedback interrupted; check the arm and type PARK again")
        if not problem and self.reference is not None and self.changed(self.position, self.reference, .035):
            self.disarm("arm or gripper moved; check the pose and type PARK again")
        return dict(ready=not problem and self.reference is not None, physical=not problem,
                    reason=problem or ("parked" if self.reference is not None else self.disarmed),
                    park_id=self.park_id)

    def confirm(self, now):
        report = self.status(now)
        if not report["physical"]:
            return False, report["reason"]
        if now - self.still_since < .5:
            return False, "arm and gripper must hold still for half a second"
        self.reference = self.position
        self.park_id = uuid.uuid4().hex
        return True, "park confirmed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-empty", action="store_true", help="stop before bringing up a duplicate ROS driver")
    parser.add_argument("--driver-pid", type=int)
    args = parser.parse_args()
    import rclpy
    from controller_manager_msgs.srv import ListHardwareComponents
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import JointState
    from std_msgs.msg import String

    rclpy.init()
    node = rclpy.create_node("insultinel_park_station")
    health_link = server = None
    try:
        if args.check_empty:
            until = time.monotonic() + 1.5
            while time.monotonic() < until:
                if ("controller_manager", "/") in node.get_node_names_and_namespaces():
                    raise SystemExit("A controller_manager is already running. Keep one driver; stop the old stack safely first.")
                rclpy.spin_once(node, timeout_sec=.1)
            return
        watch = ParkWatch()
        commands = queue.SimpleQueue()

        def console():
            while True:
                try:
                    commands.put(input().strip().upper())
                except EOFError:
                    commands.put("STOP")
                    return

        def on_joints(message):
            values = dict(zip(message.name, message.position))
            watch.joints(tuple(values.get(key) for key in JOINTS), time.monotonic())

        node.create_subscription(JointState, "/joint_states", on_joints,
                                 QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT))
        publisher = node.create_publisher(String, "/insultinel/target", 1)
        client = node.create_client(ListHardwareComponents, "/controller_manager/list_hardware_components")
        latest = (watch.status(time.monotonic()), time.monotonic())

        def arm_reply():
            row, stamp = latest
            return sample(row, stamp)

        server = Server(LAB, {"/arm": arm_reply})
        health_link = Poll(LAB_PI, "/status", interval=.1)
        print("Check the grip, forward aim and clearance. When ARM asks, type PARK then Enter.", flush=True)
        print("STOP disarms it. Ctrl+C exits. ROS data: /insultinel/target", flush=True)
        threading.Thread(target=console, daemon=True).start()
        pending, next_check, sent_at, next_pub, prev_arm, prev_target = None, 0., 0., 0., None, None
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=.05)
            now = time.monotonic()
            if args.driver_pid is not None:
                try:
                    os.kill(args.driver_pid, 0)
                except ProcessLookupError:
                    raise SystemExit("Kinova driver exited. See /tmp/insultinel-kinova.log in the lab container.")
            if pending is not None and pending.done():
                try:
                    hardware = pending.result().component
                    real = [h for h in hardware if h.plugin_name == "kortex_driver/KortexMultiInterfaceHardware"
                            and h.state.label == "active"]
                    managers = node.get_node_names_and_namespaces().count(("controller_manager", "/"))
                    streams = node.count_publishers("/joint_states")
                    problem = ("" if len(real) == 1 and managers == 1 and streams == 1
                               else f"need one active real Kinova, one manager, one joint stream ({len(real)}/{managers}/{streams})")
                    watch.health(problem, now)
                except Exception as error:
                    watch.health(f"Kinova hardware status unavailable: {error}", now)
                pending = None
            elif pending is not None and now - sent_at > .35:
                client.remove_pending_request(pending)
                watch.health("Kinova hardware status service timed out", now)
                pending = None
            if pending is None and now >= next_check:
                if client.service_is_ready():
                    pending, sent_at = client.call_async(ListHardwareComponents.Request()), now
                else:
                    watch.health("waiting for Kinova controller_manager", now)
                next_check = now + .2
            while not commands.empty():
                command = commands.get()
                if command == "PARK":
                    ok, reason = watch.confirm(now)
                    print(("OK: " if ok else "WAIT: ") + reason, flush=True)
                elif command == "STOP":
                    watch.disarm("stopped by lab operator; type PARK to enable again")
            arm = watch.status(now)
            latest = arm, now
            if arm["reason"] != prev_arm:
                print(f"ARM: {arm['reason']}", flush=True)
                prev_arm = arm["reason"]
            if now < next_pub:
                continue
            reply = health_link.get()
            target = (dict(reply.data) if reply is not None and reply.age_upper(now) <= .25
                      else dict(state="WAIT", active=False, reason="Pi status link not fresh"))
            if (not arm["ready"] or target.get("active") is not True
                    or target.get("park_id") != arm["park_id"]):
                target.update(active=False, distance_m=None, person_id=None, sensor_seq=None, speech_requested=False,
                              apparel=None, association=None, frame_id=None)
                if target["state"] == "ACTIVE":
                    target.update(state="WAIT", reason="waiting for current park confirmation")
                if not arm["ready"]:
                    target.update(state="WAIT", reason=arm["reason"])
            publisher.publish(String(data=json.dumps(target, allow_nan=False, separators=(",", ":"))))
            key = target["state"], target["reason"], target.get("person_id")
            if key != prev_target:
                value = target.get("distance_m")
                detail = f" | person #{target['person_id']} | {value:.2f} m" if target["active"] and number(value) else ""
                print(f"{target['state']}: {target['reason']}{detail}", flush=True)
                prev_target = key
            next_pub = now + .1
    except KeyboardInterrupt:
        pass
    finally:
        if server is not None:
            server.close()
        if health_link is not None:
            health_link.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
