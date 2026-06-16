@echo off
rem Launch the King Soopers Scraper GUI.
cd /d "%~dp0"

if not exist "venv\Scripts\pythonw.exe" (
    echo.
    echo   Virtual environment not found.
    echo   Run setup first:  powershell -ExecutionPolicy Bypass -File setup.ps1
    echo.
    pause
    exit /b 1
)

start "" "venv\Scripts\pythonw.exe" gui.py
