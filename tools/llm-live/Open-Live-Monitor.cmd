@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start-Monitor.ps1" -OpenBrowser
if errorlevel 1 (
    echo The monitor could not start. Check Support\llm-live\monitor logs.
    pause
)
