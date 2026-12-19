@echo off
chcp 65001 >nul
title BlindZhuyin Installer
if not exist "%~dp0install.ps1" (
    echo [ERROR] Please extract the entire ZIP file before running this installer!
    echo         Please right-click the ZIP -> Extract All, then run again.
    echo.
    pause
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if errorlevel 1 (
    echo.
    pause
)
