@echo off
chcp 65001 >nul
title BlindZhuyin Release Publisher
cd /d "%~dp0"
python scripts\publish_release.py
echo.
pause
