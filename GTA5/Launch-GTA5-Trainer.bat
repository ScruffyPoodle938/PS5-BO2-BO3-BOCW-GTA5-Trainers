@echo off
rem change to your PS5's IP
set PS5_IP=192.168.1.100
cd /d "%~dp0"
title GTA V PS5 Trainer
py -3 --version >nul 2>nul
if %errorlevel%==0 (
  py -3 trainer_server.py
  goto end
)
python --version >nul 2>nul
if %errorlevel%==0 (
  python trainer_server.py
  goto end
)
echo Python 3 was not found. Install it from https://www.python.org/downloads/
:end
pause
