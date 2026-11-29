@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PYW_EXE=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if exist "%PYW_EXE%" (
    start "" "%PYW_EXE%" "%~dp0server_app.py"
    exit /b 0
)

where pyw >nul 2>&1
if %errorlevel%==0 (
    start "" pyw "%~dp0server_app.py"
    exit /b 0
)

start "" pythonw "%~dp0server_app.py"
