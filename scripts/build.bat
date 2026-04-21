@echo off
title Desktop Tracker - Build EXE
echo.
echo  ========================================
echo    DESKTOP TRACKER - Generando .exe
echo  ========================================
echo.

:: Ensure we're in the project root
cd /d "%~dp0.."

:: Run PyInstaller via Poetry
poetry run pyinstaller --onefile --windowed --name DesktopTracker --add-data "src\desktop_tracker\assets;assets" src\desktop_tracker\desktop_tracker.py

if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Fallo al generar el .exe
    pause
    exit /b 1
)

echo.
echo [OK] Ejecutable generado en: dist\DesktopTracker.exe
echo.
pause
