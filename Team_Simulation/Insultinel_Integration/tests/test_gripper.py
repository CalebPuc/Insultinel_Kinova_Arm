"""Gripper close-on-startup, with stand-ins for rclpy.action and control_msgs (no ROS)."""

import copy
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "linux"))
from gripper import close_gripper, validate_gripper
from run_insultinel import validate_config


class Future:
    def __init__(self, value):
        self.value = value

    def result(self):
        return self.value

    def add_done_callback(self, callback):
        callback(self)


def fake_ros(server=True, accepted=True, reached=True, stalled=False, reply=True, sent=None):
    """Modules standing in for rclpy.action and control_msgs.action."""
    class Goal:
        def __init__(self):
            self.command = types.SimpleNamespace(position=None, max_effort=None)

    class ActionClient:
        def __init__(self, node, action_type, name):
            sent["name"] = name

        def wait_for_server(self, timeout_sec):
            return server

        def send_goal_async(self, goal):
            sent["goal"] = goal
            result = types.SimpleNamespace(position=goal.command.position,
                                           reached_goal=reached, stalled=stalled, effort=0.0)

            class Handle:
                def get_result_async(self):
                    if not reply:
                        return types.SimpleNamespace(add_done_callback=lambda cb: None)
                    return Future(types.SimpleNamespace(result=result))

            handle = Handle()
            handle.accepted = accepted
            return Future(handle)

    rclpy_action = types.ModuleType("rclpy.action")
    rclpy_action.ActionClient = ActionClient
    control_msgs = types.ModuleType("control_msgs")
    control_action = types.ModuleType("control_msgs.action")
    control_action.GripperCommand = types.SimpleNamespace(Goal=Goal)
    rclpy = sys.modules.get("rclpy") or types.ModuleType("rclpy")
    return {"rclpy": rclpy, "rclpy.action": rclpy_action,
            "control_msgs": control_msgs, "control_msgs.action": control_action}


SETTINGS = {"enabled": True, "action": "/gen3_lite_2f_gripper_controller/gripper_cmd",
            "close_position": 0.6, "max_effort": 40.0, "timeout_s": 0.3}


class GripperTests(unittest.TestCase):
    def run_close(self, **kwargs):
        sent, lines = {}, []
        with patch.dict(sys.modules, fake_ros(sent=sent, **kwargs)):
            result = close_gripper(object(), SETTINGS, log=lines.append)
        return result, sent, lines

    def test_sends_configured_goal(self):
        _, sent, lines = self.run_close()
        self.assertEqual(sent["name"], SETTINGS["action"])
        self.assertEqual(sent["goal"].command.position, 0.6)
        self.assertEqual(sent["goal"].command.max_effort, 40.0)
        self.assertIn("reached target", lines[-1])

    def test_stalling_on_the_face_counts_as_gripping(self):
        _, _, lines = self.run_close(reached=False, stalled=True)
        self.assertIn("holding the face", lines[-1])

    def test_failures_raise(self):
        cases = {"not available": dict(server=False),
                 "rejected": dict(accepted=False),
                 "without gripping": dict(reached=False, stalled=False),
                 "in time": dict(reply=False)}
        for message, kwargs in cases.items():
            with self.subTest(message), self.assertRaisesRegex(RuntimeError, message):
                self.run_close(**kwargs)

    def test_validation(self):
        validate_gripper(SETTINGS)
        for key, bad in (("enabled", "yes"), ("action", "no_slash"), ("close_position", float("nan")),
                         ("max_effort", -1), ("timeout_s", 0)):
            with self.subTest(key), self.assertRaises(ValueError):
                validate_gripper(dict(SETTINGS, **{key: bad}))

    def test_shipped_config_is_valid_and_off(self):
        config = json.loads((ROOT / "config.json").read_text())
        validate_config(copy.deepcopy(config))
        self.assertIs(config["gripper"]["enabled"], False)


if __name__ == "__main__":
    unittest.main()
