# Change: Gazebo simulation with a scripted visitor

Contributed from Caleb's guard_robot simulation work.

| File | Change |
|---|---|
| `linux/scenarios.py` | New. Five looping scripted visitors (demo, flicker, duke, always, never) as `Observation`s for the existing `Behavior` state machine |
| `linux/run_insultinel.py` | New `--scenario NAME` option: replaces live vision input; works with `--arm ros`, so the simulated arm moves in Gazebo. Prints `SCENE` lines. Cannot be combined with `--demo` |
| `linux/start_linux.py` | Passes `--scenario` through to the controller |
| `tests/test_scenarios.py` | New. Runs each scenario through `Behavior` with `DryArm` on a simulated clock |
| `README.md`, `STARTUP.md` | Document the option ("Simulation in Gazebo") |
| `MANIFEST.sha256` | Regenerated for the changed files |

Unchanged: `behavior.py`, `arm_control.py`, `face_client.py`, the vision
receiver and policy, every Pi file, the Windows launcher, and `config.json`.
All 56 original tests still pass; 62 in total.

# Change: optional gripper close at startup

| File | Change |
|---|---|
| `linux/gripper.py` | New. `close_gripper()` sends one GripperCommand goal and waits; `validate_gripper()` checks the settings |
| `linux/run_insultinel.py` | Validates an optional `gripper` section; with `--arm ros` and `gripper.enabled`, closes the gripper before any motion |
| `config.json` | New `gripper` section, `"enabled": false` |
| `tests/test_gripper.py` | New. Goal contents, stall-as-grip, failures (no server, rejected, no grip, timeout), validation |
| `insultinel_env.sh` | New. One-line environment setup for each container terminal |
| `QUICKSTART_SIMULATION.md` | New. Full Gazebo startup sequence |
| `README.md`, `STARTUP.md` | Document the gripper setting |

67 tests in total (56 original), all passing.

