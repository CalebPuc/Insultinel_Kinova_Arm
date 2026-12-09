param(
    [string]$PythonExe = "",
    [int]$Camera = 1,
    [int]$RangePort = 8876,
    [switch]$Upright,
    [switch]$Diagnostics,
    [switch]$NoFusionServer
)
$ErrorActionPreference = "Stop"
if (-not $PythonExe) {
    $candidates = @(
        (Join-Path $PSScriptRoot ".venv-cuda\Scripts\python.exe"),
        (Join-Path $env:USERPROFILE "Downloads\Duke_Radar_Fusion\duke_radar\.venv-cuda\Scripts\python.exe")
    )
    $PythonExe = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $PythonExe -or -not (Test-Path $PythonExe)) {
    throw "No CUDA Python environment found. Pass -PythonExe C:\path\to\python.exe or run setup_fp16.ps1."
}
$visionArgs = @((Join-Path $PSScriptRoot "duke_vision_radar.py"),
    "--camera", "$Camera", "--engine", "cuda", "--parallel-detectors", "--aligned", "--range-port", "$RangePort")
if (-not $Upright) { $visionArgs += "--rotate180" }
if ($Diagnostics) { $visionArgs += "--diagnostics" }
if (-not $NoFusionServer) { $visionArgs += "--serve-fusion" }
& $PythonExe @visionArgs
if ($LASTEXITCODE -ne 0) { throw "Vision stopped with an error. See the message above." }
