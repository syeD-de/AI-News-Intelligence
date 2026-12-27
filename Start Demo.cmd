@echo off
setlocal
cd /d "%~dp0"
title AI News Intelligence
echo.
echo   AI NEWS INTELLIGENCE   /   Live edition
echo   Starting Docker Desktop and checking n8n...
echo.
powershell.exe -NoProfile -File "%~dp0start-demo.ps1"
if errorlevel 1 pause
