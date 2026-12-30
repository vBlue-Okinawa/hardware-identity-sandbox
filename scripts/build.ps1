<#
.SYNOPSIS
    Builds dist\HWIdentitySandbox.exe and runs the automated test suite first.

.DESCRIPTION
    Creates .venv when missing, installs the pinned PyInstaller version, runs the
    mock-based unit tests, builds the standalone windowed executable with
    PyInstaller, then writes dist\README.txt, the versioned ZIP
    (HWIdentitySandbox-<version>-win64.zip, exe + README.txt) and
    dist\SHA256SUMS.txt. This script never changes hardware identifiers or
    firmware.

.PARAMETER SkipTests
    Skip the unit test run. The build still runs PyInstaller.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
#>
[CmdletBinding()]
param(
    [switch]$SkipTests
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root
$Python = Join-Path $Root '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $Python)) {
    Write-Host 'Creating local virtual environment in .venv ...'
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) {
        & py -3 -m venv .venv
    } else {
        & python -m venv .venv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the .venv virtual environment.' }
}

Write-Host 'Installing pinned build tool ...'
& $Python -m pip install --disable-pip-version-check -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw 'Could not install build requirements.' }

if (-not $SkipTests) {
    Write-Host 'Running unit tests ...'
    $oldPythonPath = $env:PYTHONPATH
    try {
        $env:PYTHONPATH = 'src;tests'
        & $Python -m unittest discover -s tests
        if ($LASTEXITCODE -ne 0) { throw 'Tests failed. The executable was not built.' }
    } finally {
        $env:PYTHONPATH = $oldPythonPath
    }
}

Write-Host 'Building dist\HWIdentitySandbox.exe ...'
& $Python -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyinstaller HWIdentitySandbox.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

$Exe = Join-Path $Root 'dist\HWIdentitySandbox.exe'
if (-not (Test-Path -LiteralPath $Exe)) { throw "Build finished but $Exe was not found." }
$SizeMb = [math]::Round((Get-Item -LiteralPath $Exe).Length / 1MB, 1)
Write-Host "Executable built: $Exe ($SizeMb MB)"

Write-Host 'Creating dist\README.txt, versioned ZIP and SHA256SUMS.txt ...'
& $Python (Join-Path $PSScriptRoot 'package_dist.py')
if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }
Write-Host 'Build complete.'
