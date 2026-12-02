@echo off
chcp 65001 >nul
title UNETI AI watchdog
REM Restart UNETI AI when /health stops answering. Use: uneti-watchdog.bat install | uninstall | check | status
REM Logic lives in uneti-watchdog.ps1 (per-user Task Scheduler task, no admin needed).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uneti-watchdog.ps1" %1
