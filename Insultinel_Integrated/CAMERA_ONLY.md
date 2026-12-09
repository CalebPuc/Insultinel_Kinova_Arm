# Camera-only face demo

This mode uses the existing Omen CUDA model with the 180° correction for the upside-down Wyze (pass -Upright if mounted upright). The Pi starts only its existing mouth and audio worker. The lab still verifies that the Kinova is parked; this mode sends no movement commands and has no distance reading or idle movement.

Stop the old Pi hub and Omen radar before restarting them. Update the project files on the Omen and Pi from this archive. The lab station can stay running if it has already accepted PARK using the corrected Jazzy build.

On the Pi, keep pigpiod running. From the folder with core, windows, linux, and pi:

```bash
python3 -u pi/start_pi.py --camera-only
```

On the Omen, from that same project folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\windows\Start-Omen.ps1 -CameraOnly
```

If the lab program is not running, start it with the normal procedure in START_HERE.md. Once the face is secure and the arm is parked, enter PARK in the lab launcher. Keep the arm parked during the demo. Use a consenting participant outside the arm work area.

Show one person in frame. If the same tracked person alternates between “Unsure” and “No Duke cue” for two seconds, the mouth worker plays the insult. An explicit Duke cue, multiple people, a stale camera feed, or loss of the lab park signal blocks or stops the reaction. The overlay keeps the original apparel label. STOP in the lab terminal disarms it.
