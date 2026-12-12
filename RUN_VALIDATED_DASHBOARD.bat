@echo off
cd /d "%~dp0dashboard"
echo VALIDATED dashboard: http://127.0.0.1:5050
start "" "http://127.0.0.1:5050"
python app.py
pause
