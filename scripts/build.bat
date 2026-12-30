@echo off
rem Build the standalone executable. Extra arguments are passed to build.ps1.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1" %*
exit /b %ERRORLEVEL%
