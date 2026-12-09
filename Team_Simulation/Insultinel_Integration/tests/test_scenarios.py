"""Scripted Gazebo scenarios driven through the real Behavior state machine.

Uses DryArm on a simulated clock, so no ROS or waiting is needed.
"""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "linux"))
from arm_control import DryArm
from behavior import Behavior
from scenarios import SCENARIOS, scenario_observation, state_at
from test_behavior import FakeFace, config


def play(name, seconds, motion_s=1.0, hz=20):
    """Run a scenario; return [(time, state)] transitions and face-on intervals."""
    clock = [0.0]
    settings = config()
    arm = DryArm(settings["arm"], duration=motion_s, clock=lambda: clock[0])
    face = FakeFace()
    behavior = Behavior(arm, face, settings, log=lambda _line: None, now=0.0)
    transitions, face_on, previous_state, previous_face = [], [], None, False
    for tick in range(int(seconds * hz)):
        now = tick / hz
        clock[0] = now
        state = behavior.tick(scenario_observation(name, now, tick), True, now)
        if state != previous_state:
            transitions.append((now, state))
            previous_state = state
        if face.active != previous_face:
            face_on.append((now, face.active))
            previous_face = face.active
    return transitions, face_on


def first(transitions, state):
    return next((t for t, s in transitions if s == state), None)


class ScenarioTests(unittest.TestCase):
    def test_states_loop(self):
        self.assertEqual(state_at("demo", 0), "nobody")
        self.assertEqual(state_at("demo", 10.5), "visitor")
        self.assertEqual(state_at("demo", 26), "nobody")
        self.assertEqual(state_at("demo", 50.5), "visitor")
        self.assertEqual(set(SCENARIOS), {"demo", "flicker", "duke", "always", "never"})

    def test_new_visit_new_track(self):
        self.assertNotEqual(scenario_observation("demo", 12, 0).target_key,
                            scenario_observation("demo", 52, 1).target_key)

    def test_demo_full_cycle(self):
        transitions, face_on = play("demo", 40)
        self.assertIsNotNone(first(transitions, "scanning"))
        confirming = first(transitions, "confirming")
        self.assertAlmostEqual(confirming, 10.0, delta=0.1)          # visitor appears at 10 s
        lunging = first(transitions, "lunging")
        self.assertGreaterEqual(lunging - confirming, 2.0)           # confirm_s after the scan stops
        insulting = first(transitions, "insulting")
        self.assertGreater(insulting, lunging)                       # speech only after the lunge
        returning = first(transitions, "returning")
        self.assertAlmostEqual(returning, 25.2, delta=0.1)           # leaves at 25 s + release_s
        self.assertEqual([on for _, on in face_on], [True, False])
        self.assertAlmostEqual(face_on[0][0], insulting, delta=0.06)
        self.assertEqual(transitions[-1][1], "scanning")             # back to patrol

    def test_duke_fan_and_empty_room_are_ignored(self):
        for name in ("duke", "never"):
            transitions, face_on = play(name, 30)
            self.assertIsNone(first(transitions, "confirming"), name)
            self.assertEqual(face_on, [], name)

    def test_visitor_who_never_leaves(self):
        transitions, face_on = play("always", 30)
        self.assertEqual(transitions[-1][1], "insulting")
        self.assertEqual([on for _, on in face_on], [True])

    def test_flicker_shows_release_time(self):
        transitions, _ = play("flicker", 12)
        # With release_s = 0.2 the 1 s dropout at 6 s ends the encounter.
        self.assertAlmostEqual(first(transitions, "returning"), 6.2, delta=0.1)
        self.assertNotIn("fault", [s for _, s in transitions])


if __name__ == "__main__":
    unittest.main()
