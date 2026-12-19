# BlindZhuyin One-Click Installer (UTF-8 BOM for PowerShell 5.1)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$SrcDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$InstallDir = Join-Path $env:LOCALAPPDATA 'BlindZhuyin'
$ExeSrc = Join-Path $SrcDir 'BlindZhuyin.exe'
$ExeDst = Join-Path $InstallDir 'BlindZhuyin.exe'

Write-Host ''
Write-Host '================================================' -ForegroundColor Green
Write-Host '   BlindZhuyin 盲打注音容錯助手 — 一鍵安裝程式' -ForegroundColor Green
Write-Host '================================================' -ForegroundColor Green
Write-Host ''

if (-not (Test-Path $ExeSrc)) {
    Write-Host '[錯誤] 找不到 BlindZhuyin.exe！請先將整個壓縮檔解壓縮後再執行。' -ForegroundColor Red
    Read-Host '請按 Enter 鍵結束'
    exit 1
}

Write-Host '[1/4] 關閉舊版程式（如果有在執行中）...' -ForegroundColor Cyan
Get-Process -Name 'BlindZhuyin' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 600

Write-Host '[2/4] 安裝程式檔案至本機資料夾...' -ForegroundColor Cyan
if (-not (Test-Path $InstallDir)) {
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
}
$files = @(
    'BlindZhuyin.exe',
    'README.md',
    'LICENSE',
    'LICENSE-McBopomofo.txt',
    '點我移除盲打注音.bat',
    'uninstall.ps1'
)
foreach ($f in $files) {
    $src = Join-Path $SrcDir $f
    if (Test-Path $src) {
        Copy-Item -Path $src -Destination (Join-Path $InstallDir $f) -Force
    }
}

Write-Host '[3/4] 建立桌面捷徑、開始功能表與開機自動啟動...' -ForegroundColor Cyan
$ws = New-Object -ComObject WScript.Shell
$desktopDir = [Environment]::GetFolderPath('Desktop')
$programsDir = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$startupDir = Join-Path $programsDir 'Startup'

$shortcuts = @(
    @{ Path = (Join-Path $desktopDir '盲打注音 BlindZhuyin.lnk'); Desc = 'BlindZhuyin 盲打注音容錯助手' },
    @{ Path = (Join-Path $programsDir '盲打注音 BlindZhuyin.lnk'); Desc = 'BlindZhuyin 盲打注音容錯助手' },
    @{ Path = (Join-Path $startupDir 'BlindZhuyin.lnk'); Desc = 'BlindZhuyin 開機自動啟動' }
)
foreach ($sc in $shortcuts) {
    $parent = Split-Path -Parent $sc.Path
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    $lnk = $ws.CreateShortcut($sc.Path)
    $lnk.TargetPath = $ExeDst
    $lnk.Arguments = ''
    $lnk.WorkingDirectory = $InstallDir
    $lnk.IconLocation = "$ExeDst,0"
    $lnk.Description = $sc.Desc
    $lnk.Save()
}

Write-Host '[4/4] 啟動 BlindZhuyin...' -ForegroundColor Cyan
Start-Process -FilePath $ExeDst -WorkingDirectory $InstallDir

Write-Host ''
Write-Host '================================================' -ForegroundColor Green
Write-Host '  安裝完成！BlindZhuyin 已在背景啟動。' -ForegroundColor Green
Write-Host '================================================' -ForegroundColor Green
Write-Host ''
Write-Host '使用重點：' -ForegroundColor Yellow
Write-Host '  1. 切換到 Windows「中」模式 → 右下角圖示與右側小箭頭 ‹ 亮綠燈，自動接手盲打容錯。'
Write-Host '  2. 切換到 Windows「英」模式 → 燈號轉灰，100% 放行直接打英文。'
Write-Host '  3. 已設定「開機自動啟動」，日後重開機免手動重開。'
Write-Host '  4. 支援自動更新提示：作者發布新版時，會自動跳出視窗讓你一鍵更新！'
Write-Host '  5. 個人學習資料只存在你的電腦，若想移除可執行「點我移除盲打注音.bat」。'
Write-Host ''
Write-Host "安裝位置：$InstallDir" -ForegroundColor Gray
Write-Host ''
Read-Host '請按 Enter 鍵關閉視窗'
