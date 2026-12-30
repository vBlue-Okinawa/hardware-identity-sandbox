<#
.SYNOPSIS
    Runs the unit tests with the local virtual environment.

.DESCRIPTION
    Tests use temporary data folders, a mock CIM inventory, a mock host and a
    local PowerShell syntax check for exported scripts. They do not change
    hardware identifiers or firmware.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1
#>
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) {
    throw 'No .venv found. Run scripts\build.ps1 once, or create .venv and install requirements-build.txt.'
}
$oldPythonPath = $env:PYTHONPATH
try {
    $env:PYTHONPATH = 'src;tests'
    & $Python -m unittest discover -s tests -v
    $code = $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $oldPythonPath
}
exit $code
