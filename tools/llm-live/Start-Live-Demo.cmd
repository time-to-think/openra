@echo off
setlocal
echo Starting the visible OpenRA LLM cooperation demonstration and live monitor.
echo This runs the four configured models for five minutes, then keeps the game open.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Run-Cooperation.ps1" -Seconds 300 -ShowGame -KeepGameOpen -ShowMonitor
if errorlevel 1 echo The run needs attention. Check the latest Support\llm-live\runs folder.
pause
