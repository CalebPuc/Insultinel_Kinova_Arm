"""Scripted visitors for simulation runs (Gazebo + MoveIt), from Caleb's guard_robot work.

The team controller normally takes its targets from the live vision receiver,
and --demo uses a short script with a simulated arm. A scenario instead feeds
a looping, scripted visitor into the SAME behavior state machine while the arm
adapter can be the real ROS/MoveIt one, so the simulated Kinova in Gazebo
patrols, lunges and returns on camera without the Omen, Pi or webcam:

    python3 linux/run_insultinel.py --arm ros --face dry-run --scenario demo

Scenarios (each loops until Ctrl+C):
    demo     nobody 10 s, visitor 15 s, nobody 15 s
    flicker  visitor 6 s, label drops out 1 s, visitor 6 s, nobody 12 s
             (with release_s = 0.2 the 1 s dropout ends the encounter: this
             shows exactly what release_s does)
    duke     a Duke fan stands there the whole time: the arm must keep scanning
    always   a visitor who never leaves
    never    an empty room

The observations are marked live because they stand in for a working vision
pipeline; they never pass through FusionReader, whose live-data checks are
unchanged and still refuse simulated packets.
"""

from behavior import Observation

SCENARIOS = {
    "demo": [(10.0, "nobody"), (15.0, "visitor"), (15.0, "nobody")],
    "flicker": [(6.0, "visitor"), (1.0, "uncertain"), (6.0, "visitor"), (12.0, "nobody")],
    "duke": [(30.0, "duke_fan")],
    "always": [(30.0, "visitor")],
    "never": [(30.0, "nobody")],
}

# The vision receiver's own reason codes for each scripted state.
REASONS = {
    "visitor": "no_duke_cue_in_green_zone",
    "nobody": "no_unique_matched_person",
    "uncertain": "apparel_uncertain",
    "duke_fan": "duke_cue_detected",
}


def state_at(name, elapsed):
    """The scripted state of a looping scenario, elapsed seconds after it began."""
    steps = SCENARIOS[name]
    t = elapsed % sum(duration for duration, _ in steps)
    for duration, state in steps:
        if t < duration:
            return state
        t -= duration
    return steps[-1][1]


def scenario_observation(name, elapsed, tick):
    """An Observation for the behavior state machine at this moment of the scenario.

    Each visitor appearance gets its own visual track id, as a new person would.
    """
    state = state_at(name, elapsed)
    eligible = state == "visitor"
    cycle = int(elapsed // sum(duration for duration, _ in SCENARIOS[name]))
    return Observation(True, eligible, ("scenario", cycle + 1) if eligible else None,
                       ("scenario", tick), REASONS[state])
