param(
    [string]$PiSsh = "sentinel@172.28.184.107",
    [string]$PiKey = "$HOME\.ssh\insultinel_pi",
    [string]$VisionDir = "$HOME\Downloads\Duke_Radar_FP16_Runtime\duke_radar",
    [string]$PythonExe,
    [int]$Camera = 1,
    [switch]$Upright,
    [switch]$Aligned,
    [switch]$CameraOnly,
    [switch]$SimLunge
)
$ErrorActionPreference = "Stop"
if (-not $PythonExe) {
    $PythonExe = @(
        (Join-Path $VisionDir ".venv-cuda\Scripts\python.exe"),
        (Join-Path $HOME "Downloads\Duke_Radar_Fusion\duke_radar\.venv-cuda\Scripts\python.exe")
    ) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
}
if (-not $PythonExe -or -not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
    throw "CUDA Python is missing. Pass -PythonExe with the existing CUDA Python path."
}
if (-not (Test-Path -LiteralPath (Join-Path $VisionDir "duke_vision_radar.py") -PathType Leaf)) {
    throw "FP16 vision files are missing. Pass -VisionDir with the working duke_radar folder."
}
if (-not (Test-Path -LiteralPath $PiKey -PathType Leaf)) {
    throw "Pi SSH key is missing: $PiKey"
}
$VisionArgs = @("--pi", $PiSsh, "--key", $PiKey, "--vision-dir", $VisionDir, "--camera", "$Camera")
if ($Upright) { $VisionArgs += "--upright" }
if ($Aligned) { $VisionArgs += "--aligned" }
if ($CameraOnly -or $SimLunge) { $VisionArgs += "--camera-only" }
if ($SimLunge) { $VisionArgs += "--sim-lunge" }
& $PythonExe -u (Join-Path $PSScriptRoot "start_omen.py") @VisionArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
