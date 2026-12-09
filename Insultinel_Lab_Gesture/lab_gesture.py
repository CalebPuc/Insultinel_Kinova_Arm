"""Play one operator-authorized, pre-reviewed gesture on the local lab arm."""
import argparse
import json
import math
import sys
import time
from pathlib import Path

JOINTS = tuple(f"joint_{i}" for i in range(1, 7))
ACTION = "/joint_trajectory_controller/follow_joint_trajectory"


def load_plan(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("reviewed_with_payload") is not True:
        raise ValueError("Have the lab review the complete path with the mounted face before marking it reviewed.")
    poses = []
    for name in ("start_rad", "gesture_rad"):
        values = data.get(name)
        if not isinstance(values, list) or len(values) != len(JOINTS) or not all(
                type(v) in (int, float) and math.isfinite(v) for v in values):
            raise ValueError(f"{name}: provide six reviewed joint positions in radians")
        poses.append(values)
    if poses[0] == poses[1]:
        raise ValueError("Start and gesture positions must differ.")
    return poses


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    start, gesture = load_plan(args.plan)
    print(f"Reviewed joints (rad): {start} -> {gesture} -> {start}")
    if not args.execute:
        return
    if not sys.stdin.isatty():
        raise RuntimeError("execution requires the local operator's terminal")
    from action_msgs.msg import GoalStatus
    from builtin_interfaces.msg import Duration
    from control_msgs.action import FollowJointTrajectory
    from controller_manager_msgs.srv import ListHardwareComponents
    import rclpy
    from rclpy.action import ActionClient
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from rclpy.signals import SignalHandlerOptions
    from sensor_msgs.msg import JointState
    from trajectory_msgs.msg import JointTrajectoryPoint

    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = rclpy.create_node("insultinel_local_gesture")
    health = node.create_client(ListHardwareComponents, "/controller_manager/list_hardware_components")
    motion = ActionClient(node, FollowJointTrajectory, ACTION)
    latest = None
    handle = sent = result = None

    def on_joints(msg):
        nonlocal latest
        row = dict(zip(msg.name, msg.position))
        values = [row.get(name) for name in JOINTS]
        latest = (time.monotonic(), values) if all(v is not None and math.isfinite(v) for v in values) else None

    node.create_subscription(JointState, "/joint_states", on_joints,
                             QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT))

    def wait(future, timeout):
        rclpy.spin_until_future_complete(node, future, timeout_sec=timeout)
        if not future.done():
            raise RuntimeError("ROS reply timed out")
        return future.result()

    try:
        if input("Verify the lab exclusion area and approved path. Type GESTURE to execute once: ").strip() != "GESTURE":
            return
        if not health.wait_for_service(timeout_sec=2) or not motion.wait_for_server(timeout_sec=2):
            raise RuntimeError("Kinova hardware or trajectory controller not ready")
        hardware = wait(health.call_async(ListHardwareComponents.Request()), 2)
        real = [h for h in hardware.component if h.plugin_name == "kortex_driver/KortexMultiInterfaceHardware"
                and h.state.label == "active"]
        if (len(real) != 1 or node.count_publishers("/joint_states") != 1
                or node.get_node_names_and_namespaces().count(("controller_manager", "/")) != 1):
            raise RuntimeError("need exactly one active physical Kinova driver and joint stream")
        until = time.monotonic() + .6
        stable_since = None
        while time.monotonic() < until:
            rclpy.spin_once(node, timeout_sec=.05)
            now = time.monotonic()
            if latest and now-latest[0] < .2 and max(abs(a-b) for a,b in zip(start, latest[1])) < .015:
                stable_since = now if stable_since is None else stable_since
            else:
                stable_since = None
        if stable_since is None or time.monotonic()-stable_since < .3:
            raise RuntimeError("arm feedback is stale or arm is not settled at the approved start pose")
        goal = FollowJointTrajectory.Goal()
        goal.trajectory.joint_names = list(JOINTS)
        for seconds, pose in ((1, start), (4, gesture), (5, gesture), (8, start)):
            goal.trajectory.points.append(JointTrajectoryPoint(
                positions=[float(v) for v in pose], velocities=[0.] * len(JOINTS),
                time_from_start=Duration(sec=seconds)))
        sent = motion.send_goal_async(goal)
        handle = wait(sent, 2)
        if not handle.accepted:
            raise RuntimeError("controller rejected the trajectory")
        result = handle.get_result_async()
        until = time.monotonic() + 10
        while not result.done():
            rclpy.spin_once(node, timeout_sec=.05)
            now = time.monotonic()
            if now >= until or latest is None or now-latest[0] > .3:
                raise RuntimeError("gesture exceeded deadline or joint feedback was interrupted")
        response = result.result()
        if response.status != GoalStatus.STATUS_SUCCEEDED or response.result.error_code != 0:
            raise RuntimeError(f"trajectory did not complete: {response.result.error_string}")
        print("Gesture complete.")
    finally:
        if sent is not None and (result is None or not result.done()):
            try:
                handle = handle or wait(sent, 1)
                if handle.accepted:
                    canceled = wait(handle.cancel_goal_async(), 1)
                    if not canceled.goals_canceling:
                        print("Controller did not acknowledge cancel; use the lab stop procedure.", file=sys.stderr)
            except Exception:
                print("Cancellation could not be confirmed; use the lab stop procedure.", file=sys.stderr)
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
