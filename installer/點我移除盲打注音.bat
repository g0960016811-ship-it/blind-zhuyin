@echo off
chcp 65001 >nul
title BlindZhuyin Uninstaller
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall.ps1"
if errorlevel 1 (
    echo.
    pause
)
