@echo off
rem change to your PS5's IP
set PS5_IP=192.168.1.100
title Black Ops III (CUSA02624 01.33) Web Trainer - PS5 Pro
cd /d "%~dp0"
start "" "http://127.0.0.1:8761"
python bo3_trainer_server.py --ps5-host %PS5_IP% --ps5-port 744 --port 8761
pause
