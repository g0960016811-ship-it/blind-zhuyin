@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
title BlindZhuyin Uninstaller
set "BLINDZHUYIN_BAT_PATH=%~f0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; try { $p=$env:BLINDZHUYIN_BAT_PATH; $s=[IO.File]::ReadAllText($p,[Text.Encoding]::UTF8); $part=[Environment]::NewLine+'# BLINDZHUYIN_POWERSHELL_PAYLOAD'+[Environment]::NewLine; $i=$s.LastIndexOf($part); if($i -ge 0) { & ([ScriptBlock]::Create($s.Substring($i+$part.Length))) } else { & (Join-Path (Split-Path -Parent $p) 'uninstall.ps1') }; if($LASTEXITCODE) { exit $LASTEXITCODE }; exit 0 } catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }"
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%
