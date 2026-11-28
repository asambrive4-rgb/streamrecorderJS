@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PYW_EXE=C:\Users\joajo\AppData\Local\Programs\Python\Python312\pythonw.exe"
if not exist "%PYW_EXE%" set "PYW_EXE=pythonw"

start "" "%PYW_EXE%" "%~dp0server_app.py"
