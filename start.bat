@echo off
setlocal
cd /d "%~dp0"
title KataGo Go Assistant

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m app.main
    exit /b 0
)

if exist ".venv\Scripts\python.exe" (
    start "" ".venv\Scripts\python.exe" -m app.main
    exit /b 0
)

echo [ERROR] Virtual environment .venv not found!
pause
exit /b 1

