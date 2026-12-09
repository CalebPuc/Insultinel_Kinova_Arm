# Virtual lunge on the Omen

This is a display animation drawn beside the camera feed. It starts when the Pi acknowledges enabling the real mouth during a camera-only reaction. It extends and returns once per reaction. There are no arm commands or ROS motion messages.

Keep the existing Pi camera-only hub and the lab park monitor running. Quit the old Omen camera window with Q. Extract the new ZIP to its own folder and run the new Windows launcher:

```powershell
$Dest = "$HOME\Downloads\Insultinel_Sim_Lunge"
Expand-Archive -LiteralPath "$HOME\Downloads\Insultinel_Sim_Lunge.zip" -DestinationPath $Dest -Force
cd "$Dest\Insultinel_Integrated"
powershell -NoProfile -ExecutionPolicy Bypass -File .\windows\Start-Omen.ps1 -SimLunge
```

That switch includes camera-only mode and uses the 180-degree correction for the upside-down Wyze. Add -Upright only if the camera has been physically turned upright. Wait for the same camera-only speech reaction as before and look for the Virtual Arm panel. The animation is tied to the mouth-enable acknowledgment; it does not measure the exact onset of speaker playback.
