# BlindZhuyin Uninstaller (UTF-8 BOM for PowerShell 5.1)
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$InstallDir = Join-Path $env:LOCALAPPDATA 'BlindZhuyin'
$DataDir = Join-Path $env:APPDATA 'BlindZhuyin'
$desktopDir = [Environment]::GetFolderPath('Desktop')
$programsDir = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$startupDir = Join-Path $programsDir 'Startup'

Write-Host ''
Write-Host '=== BlindZhuyin 盲打注音容錯助手 — 移除程式 ===' -ForegroundColor Yellow
Write-Host ''

Write-Host '[1/3] 關閉執行中的 BlindZhuyin...' -ForegroundColor Cyan
Get-Process -Name 'BlindZhuyin' -ErrorAction SilentlyContinue | Where-Object { try { $_.Path -ieq (Join-Path $InstallDir 'BlindZhuyin.exe') } catch { $false } } | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 700

Write-Host '[2/3] 移除桌面、開始功能表與開機自動啟動捷徑...' -ForegroundColor Cyan
@(
    (Join-Path $desktopDir '盲打注音 BlindZhuyin.lnk'),
    (Join-Path $programsDir '盲打注音 BlindZhuyin.lnk'),
    (Join-Path $startupDir 'BlindZhuyin.lnk')
) | ForEach-Object {
    if (Test-Path $_) { Remove-Item -Path $_ -Force }
}

function Remove-ProductDirectory([string]$Path, [string]$Base) {
    $Root = [IO.Path]::GetFullPath($Base).TrimEnd('\')
    $Full = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    if ([IO.Path]::GetDirectoryName($Full).TrimEnd('\') -ine $Root -or [IO.Path]::GetFileName($Full) -ine 'BlindZhuyin') { return }
    if (Test-Path -LiteralPath $Full -PathType Container) {
        $Item = Get-Item -LiteralPath $Full -Force
        if (-not ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { Remove-Item -LiteralPath $Full -Recurse -Force }
    }
}

Write-Host '[3/3] 刪除程式資料夾...' -ForegroundColor Cyan
if (Test-Path $InstallDir) {
    Remove-ProductDirectory $InstallDir $env:LOCALAPPDATA
}

if (Test-Path $DataDir) {
    $ans = Read-Host '是否一併刪除個人學習資料與設定（%APPDATA%\BlindZhuyin）？[y/N]'
    if ($ans -match '^(y|Y|yes|YES)$') {
        Remove-ProductDirectory $DataDir $env:APPDATA
        Write-Host '已刪除個人學習資料。' -ForegroundColor Green
    } else {
        Write-Host '已保留個人學習資料，日後重裝仍可繼續沿用。' -ForegroundColor Gray
    }
}

Write-Host ''
Write-Host 'BlindZhuyin 已完成移除。' -ForegroundColor Green
Read-Host '請按 Enter 鍵關閉視窗'
