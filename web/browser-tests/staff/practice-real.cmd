@echo off
setlocal
title Parvarish staff practice - invented cards only
cd /d "%~dp0..\..\.."
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0practice-real.ps1" %*
if errorlevel 1 (
  echo Practice stopped. Check the message above.
  pause
  exit /b 1
)
