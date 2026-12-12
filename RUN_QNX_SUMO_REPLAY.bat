@echo off
cd /d "%~dp0simulations\sumo"
if /I "%~1"=="adaptive" (set POLICY=adaptive) else (set POLICY=fixed)
echo Replaying recorded QNX %POLICY% commands in SUMO. This is offline simulation only.
python qnx_braking_replay.py --policy %POLICY% --demo-speed-kmh 40 --playback 1
pause
