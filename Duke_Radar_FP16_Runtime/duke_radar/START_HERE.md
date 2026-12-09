# FP16 full-head runtime

Full Wyze USB video + Pi HC-SR04 + Omen GPU apparel recognition + radar + fusion server.
Four FP16 ONNX models are included, with FP32 inputs and outputs. Original FP32 weights,
virtual environments, captured images, dataset listings and test previews are omitted.
This is a separate runtime; extract into a NEW folder, not over the working FP32 install.

## Omen startup

Close Windows Camera and the previous vision program. The default launcher selects
Wyze camera index 1, rotates it 180 degrees, and uses CUDA with parallel detectors.
It tries the new folder's .venv-cuda, then your existing original installation's CUDA
Python at Downloads/Duke_Radar_Fusion/duke_radar/.venv-cuda/Scripts/python.exe.
No reinstall is needed when reusing that working environment.

Run from the new duke_radar folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_omen_fp16.ps1
```

Options: -Camera 0 (other webcam index), -Upright (disable 180-degree rotation),
-Diagnostics (show extra capture/fusion guides), -RangePort 8876,
-PythonExe "C:\path\to\python.exe", -NoFusionServer (observation only).
Default display omits the optional diagnostics overlay. Other existing radar display
content is preserved; no redesign or reduction of detection features has been made.

For a new NVIDIA Windows computer: install Python 3.13 64-bit and a compatible NVIDIA
driver, then run setup_fp16.ps1 to create its own environment. Install Tesseract
separately if OCR is needed; without it the app reports OCR unavailable.

## Sensor and tunnel

Pi terminal (existing sensor service):
```bash
python3 ~/ultrasonic_pi.py --serve
```

Separate Omen PowerShell window:
```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8876:127.0.0.1:8766 sentinel@172.28.184.107
```

The address is the last known Pi address; use its current IP if it changed.
The Pi sensor service uses physical pin 16/GPIO23 TRIG and physical pin 18/GPIO24
ECHO through the existing voltage divider. It does not load the FP16 vision models.
--aligned assumes camera and ultrasound are mounted together, aimed the same way.
Keep the Wyze pan/tilt position fixed. Never run two camera applications simultaneously.

## Fusion and robot integration

The fusion server is on Omen localhost:8767. It does not itself establish Caleb's SSH
connection, control servos or move the robot arm. LINUX_ZONE_HANDOFF.md covers the
receiver. Data contract and gating are preserved: measured range, ambiguity/freshness
checks, no_duke_cue only, forward +/-7.5 degree cone, 0.5-4 m zone.
Apparel cues do not verify enrollment or fandom. Range association remains tentative.

## Validation and rollback

The user reported the full FP16 head test looked good. Conversion structure checks,
ONNX Runtime graph loading and finite zero-input inference passed here for all four
models. Controlled real-image accuracy equivalence and Omen benchmark reports were
not supplied. This package does not claim identical accuracy or measured speedup.
The .onnx model hashes are in MODEL_INVENTORY.json. Models use the same thresholds
and full detection/accessory/OCR logic as the original program.

Quit with Q. To roll back, start your original FP32 installation. Keep it intact.
For another chat, run pack_for_chat.py in this folder to generate a small source-only
archive. Keep models and virtual environments locally during code review.

Third-party notices and licenses are included. Any redistribution must retain them.
