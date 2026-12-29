@echo off
rem change to your PS5's IP
set PS5_IP=192.168.1.100
title Black Ops Cold War (PPSA02050 01.042.000) Zombies Trainer - PS5 Pro
cd /d "%~dp0"
start "" "http://127.0.0.1:8762"
py -3 --version >nul 2>nul
if %errorlevel%==0 (
  py -3 bocw_trainer_server.py --no-browser
  goto end
)
python --version >nul 2>nul
if %errorlevel%==0 (
  python bocw_trainer_server.py --no-browser
  goto end
)
echo Python 3 was not found. Install it from https://www.python.org/downloads/
:end
pause
