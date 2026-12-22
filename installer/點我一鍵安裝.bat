@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
title BlindZhuyin Installer
if not exist "%~dp0BlindZhuyin.exe" (
    echo [ERROR] BlindZhuyin.exe was not found.
    echo Please extract the entire ZIP and keep this BAT next to BlindZhuyin.exe.
    pause
    exit /b 1
)
set "BLINDZHUYIN_BAT_PATH=%~f0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; try { $p=$env:BLINDZHUYIN_BAT_PATH; $s=[IO.File]::ReadAllText($p,[Text.Encoding]::UTF8); $part=[Environment]::NewLine+'# BLINDZHUYIN_POWERSHELL_PAYLOAD'+[Environment]::NewLine; $i=$s.LastIndexOf($part); if($i -ge 0) { & ([ScriptBlock]::Create($s.Substring($i+$part.Length))) } else { & (Join-Path (Split-Path -Parent $p) 'install.ps1') }; if($LASTEXITCODE) { exit $LASTEXITCODE }; exit 0 } catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }"
set "RESULT=%ERRORLEVEL%"
echo.
echo Installer result: %RESULT%
echo Installer log: %LOCALAPPDATA%\BlindZhuyin-install.log
pause
exit /b %RESULT%
