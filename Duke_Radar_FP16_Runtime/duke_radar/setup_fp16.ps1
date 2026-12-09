param([string]$PythonExe = "")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not $PythonExe) {
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
        throw "Install 64-bit Python 3.13 or pass -PythonExe C:\path\to\python.exe."
    }
    $PythonExe = & py -3.13 -c 'import sys; print(sys.executable)'
    if ($LASTEXITCODE -ne 0) { throw "Python 3.13 was not found." }
}
$runtimePython = Join-Path $PSScriptRoot ".venv-cuda\Scripts\python.exe"
if (Test-Path $runtimePython) { throw "An environment already exists. Use it or choose a fresh extraction folder." }
& $PythonExe -m venv (Join-Path $PSScriptRoot ".venv-cuda")
if ($LASTEXITCODE -ne 0) { throw "Environment creation failed." }
& $runtimePython -m pip install -r (Join-Path $PSScriptRoot "requirements-omen-cuda.txt")
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
Write-Host "Setup finished. Run run_omen_fp16.ps1. OCR also requires a separate Tesseract installation."
