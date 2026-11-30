@echo off
chcp 65001 >nul
cd /d "%~dp0"
title CreatorWatch
if not exist "%~dp0launcher.ps1" (
  echo [ERROR] launcher.ps1 is missing. Keep all files in the same folder.
  pause
  exit /b 1
)
set "PSEXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PSEXE%" set "PSEXE=powershell"
"%PSEXE%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0launcher.ps1"
