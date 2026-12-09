"""Close the gripper on the face once at startup (opt-in: config.json "gripper").

The team design leaves the gripper alone; this adds one optional command,
sent before any arm motion. It is OFF by default ("enabled": false). Turn it
on only after finding close_position for your face (STARTUP.md, "Gripper").

The gripper is never opened by this program, including at shutdown. Open it by
hand (Kinova Web App or RViz) after the controller has stopped.
"""

import math
import threading


def validate_gripper(settings):
    """Raise ValueError if the optional "gripper" section is malformed."""
    if not isinstance(settings, dict):
        raise ValueError("gripper must be an object")
    if not isinstance(settings.get("enabled"), bool):
        raise ValueError("gripper.enabled must be true or false")
    action = settings.get("action")
    if not isinstance(action, str) or not action.startswith("/"):
        raise ValueError("gripper.action must be an action name starting with /")
    for key, minimum in (("close_position", -math.inf), ("max_effort", 0), ("timeout_s", 0)):
        value = settings.get(key)
        if (not isinstance(value, (int, float)) or isinstance(value, bool)
                or not math.isfinite(value) or value < minimum):
            raise ValueError(f"gripper.{key} must be a finite number >= {minimum}")
    if settings["timeout_s"] == 0:
        raise ValueError("gripper.timeout_s must be > 0")
    return settings


def close_gripper(node, settings, log=print):
    """Send one GripperCommand goal and wait for it. Raises RuntimeError on failure.

    The node must already be spinning (RosArm spins it in a background thread).
    Success means the fingers reached the target OR stalled on the face, which
    is what gripping an object looks like.
    """
    from control_msgs.action import GripperCommand
    from rclpy.action import ActionClient

    client = ActionClient(node, GripperCommand, settings["action"])
    if not client.wait_for_server(timeout_sec=settings["timeout_s"]):
        raise RuntimeError(f"gripper action {settings['action']} is not available")
    goal = GripperCommand.Goal()
    goal.command.position = float(settings["close_position"])
    goal.command.max_effort = float(settings["max_effort"])
    done, outcome = threading.Event(), {}

    def on_result(future):
        outcome["result"] = future.result().result
        done.set()

    def on_goal(future):
        handle = future.result()
        if not handle.accepted:
            outcome["rejected"] = True
            done.set()
            return
        handle.get_result_async().add_done_callback(on_result)

    log(f"GRIPPER closing to {goal.command.position:.3f} (max effort {goal.command.max_effort:g})")
    client.send_goal_async(goal).add_done_callback(on_goal)
    if not done.wait(settings["timeout_s"]):
        raise RuntimeError("gripper did not finish closing in time")
    if outcome.get("rejected"):
        raise RuntimeError("gripper goal was rejected")
    result = outcome["result"]
    if not (result.reached_goal or result.stalled):
        raise RuntimeError(f"gripper stopped at {result.position:.3f} without gripping")
    log(f"GRIPPER closed at {result.position:.3f} "
        f"({'holding the face' if result.stalled else 'reached target'})")
    return result
