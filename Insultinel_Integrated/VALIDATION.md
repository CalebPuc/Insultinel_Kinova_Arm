# Software validation

From the package root, run `python3 -m unittest discover -s tests -v`. To exercise the installed pre-existing sonar JSON, vision fusion, and Pi mouth server protocols, set both of these environment variables as well:

- `INSULTINEL_TEST_RADAR`: path to the working FP16 `duke_radar` directory.
- `INSULTINEL_TEST_MOUTH`: path to the Pi's `say_insult.py` source.

The test injects data and uses real local sockets; it does not actuate any hardware. It checks measured distance reaching the outgoing lab status, active/disabled acknowledgments from the existing mouth protocol, rejection of a Duke cue, fresh echo loss, invalid park readiness, and camera expiry. Runs also cover time interval bounds, park re-confirmation and promotion only after continuous target eligibility.

The package was checked in a local Python environment. Actual Windows webcam/CUDA, external Ethernet/SSH links, Docker ROS graph, Kinova grip and audio playback still require the short bench run in START_HERE.md.
