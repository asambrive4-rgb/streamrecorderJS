@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo stop > "%~dp0.stop_signal"
timeout /t 2 /nobreak >nul
taskkill /IM streamlink.exe /F >nul 2>&1
