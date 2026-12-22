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

$env:PYINSTALLER_RESET_ENVIRONMENT = '1'
$Token = [Guid]::NewGuid().ToString('N')
$Pending = "$ExeDst.install-$Token.tmp"
$Backup = "$ExeDst.install-$Token.bak"
$Failed = "$ExeDst.failed-$Token.bak"
$Replaced = $false
$Started = $null

function Get-InstallHash([string]$Path) {
    $Hash = [Security.Cryptography.SHA256]::Create()
    $Stream = [IO.File]::OpenRead($Path)
    try { [BitConverter]::ToString($Hash.ComputeHash($Stream)).Replace('-', '') }
    finally { $Stream.Dispose(); $Hash.Dispose() }
}

function Restore-Previous {
    if (Test-Path -LiteralPath $Backup -PathType Leaf) {
        for ($Attempt = 0; $Attempt -lt 20; $Attempt++) {
            try {
                if (Test-Path -LiteralPath $ExeDst -PathType Leaf) {
                    [IO.File]::Replace($Backup, $ExeDst, $Failed)
                } else {
                    [IO.File]::Move($Backup, $ExeDst)
                }
                break
            } catch {
                if ($Attempt -eq 19) { throw }
                Start-Sleep -Milliseconds 500
            }
        }
        Start-Process -FilePath $ExeDst -WorkingDirectory $InstallDir -WindowStyle Hidden
        Write-Host '已還原並啟動舊版程式。' -ForegroundColor Yellow
    }
}

try {
    Write-Host '[1/4] 驗證新版執行檔，保留目前的程式與學習資料...' -ForegroundColor Cyan
    $Check = Start-Process -FilePath $ExeSrc -ArgumentList '--self-check' -WorkingDirectory $SrcDir -WindowStyle Hidden -PassThru
    if (-not $Check.WaitForExit(45000)) {
        Stop-Process -Id $Check.Id -Force -ErrorAction SilentlyContinue
        throw '新版執行檔驗證逾時。'
    }
    if ($Check.ExitCode -ne 0) { throw '新版執行檔驗證失敗。' }
    if (-not (Test-Path -LiteralPath $InstallDir)) {
        New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
    }
    Copy-Item -LiteralPath $ExeSrc -Destination $Pending -ErrorAction Stop
    $ExpectedHash = Get-InstallHash $ExeSrc
    if ((Get-InstallHash $Pending) -ne $ExpectedHash) { throw '安裝檔案驗證失敗。' }

    Write-Host '[2/4] 關閉舊版程式並安全安裝至本機資料夾...' -ForegroundColor Cyan
    Get-Process -Name 'BlindZhuyin' -ErrorAction SilentlyContinue | Where-Object {
        try { $_.Path -and (($_.Path -ieq $ExeDst) -or ($_.Path -ieq $ExeSrc)) } catch { $false }
    } | Stop-Process -Force -ErrorAction SilentlyContinue
    for ($Attempt = 0; $Attempt -lt 30; $Attempt++) {
        try {
            if (Test-Path -LiteralPath $ExeDst -PathType Leaf) {
                [IO.File]::Replace($Pending, $ExeDst, $Backup)
            } else {
                [IO.File]::Move($Pending, $ExeDst)
            }
            $Replaced = $true
            break
        } catch {
            if ($Attempt -eq 29) { throw }
            Start-Sleep -Milliseconds 500
        }
    }
    if (-not $Replaced -or (Get-InstallHash $ExeDst) -ne $ExpectedHash) { throw '安裝後檔案驗證失敗。' }
    $files = @('README.md', 'LICENSE', 'LICENSE-McBopomofo.txt', '點我移除盲打注音.bat', 'uninstall.ps1')
    foreach ($f in $files) {
        $src = Join-Path $SrcDir $f
        if (Test-Path -LiteralPath $src -PathType Leaf) {
            Copy-Item -LiteralPath $src -Destination (Join-Path $InstallDir $f) -Force
        }
    }
} catch {
    Write-Host "[安裝失敗] $($_.Exception.Message)" -ForegroundColor Red
    try {
        Restore-Previous
        if (-not $Replaced -and (Test-Path -LiteralPath $ExeDst -PathType Leaf) -and
            -not @(Get-Process -Name 'BlindZhuyin' -ErrorAction SilentlyContinue | Where-Object { $_.Path -ieq $ExeDst }).Count) {
            Start-Process -FilePath $ExeDst -WorkingDirectory $InstallDir -WindowStyle Hidden
        }
    } catch { Write-Host "[回復失敗] $($_.Exception.Message)" -ForegroundColor Red }
    if (Test-Path -LiteralPath $Pending -PathType Leaf) { Remove-Item -LiteralPath $Pending -Force -ErrorAction SilentlyContinue }
    Write-Host '請保留原本的學習資料，並確認 Windows 安全性保護歷程是否有攔截紀錄。' -ForegroundColor Yellow
    Read-Host '請按 Enter 鍵結束'
    exit 1
}

try {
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

Write-Host '[4/4] 啟動 BlindZhuyin 並確認狀態...' -ForegroundColor Cyan
    $Started = Start-Process -FilePath $ExeDst -WorkingDirectory $InstallDir -WindowStyle Hidden -PassThru
    Start-Sleep -Seconds 8
    $Started.Refresh()
    if ($Started.HasExited -or -not (Test-Path -LiteralPath $ExeDst -PathType Leaf)) { throw '新版程式未能持續執行。' }
    if (Test-Path -LiteralPath $Backup -PathType Leaf) {
        try { Move-Item -LiteralPath $Backup -Destination "$ExeDst.previous.bak" -Force } catch {}
    }
    Write-Host ''
    Write-Host '================================================' -ForegroundColor Green
    Write-Host '  安裝完成！BlindZhuyin 已成功在背景啟動。' -ForegroundColor Green
    Write-Host '================================================' -ForegroundColor Green
} catch {
    Write-Host "[啟動失敗] $($_.Exception.Message)" -ForegroundColor Red
    if ($Started -and -not $Started.HasExited) {
        Stop-Process -Id $Started.Id -Force -ErrorAction SilentlyContinue
        Wait-Process -Id $Started.Id -Timeout 5 -ErrorAction SilentlyContinue
    }
    try { Restore-Previous } catch { Write-Host "[回復失敗] $($_.Exception.Message)" -ForegroundColor Red }
    Write-Host '請檢查 Windows 安全性保護歷程是否有攔截紀錄，並回報此錯誤。' -ForegroundColor Yellow
    Read-Host '請按 Enter 鍵結束'
    exit 1
}
Write-Host ''
Write-Host '【最重要】不用按 Win + 空白鍵 找新輸入法！' -ForegroundColor Yellow
Write-Host '  它不是獨立輸入法，而是直接疊加在你原本的「微軟注音」上運作：'
Write-Host '  1. 維持在 Windows「微軟注音（中）」直接打字 → 自動出現容錯候選列。'
Write-Host '  2. 亮燈位置：右下角系統匣（可能藏在「^」箭頭內）與螢幕右側小箭頭 ‹。'
Write-Host '     「中」模式會亮綠燈，「英」模式轉灰並 100% 放行正常打英文。'
Write-Host '  3. 已設定「開機自動啟動」，日後重開機免手動重開。'
Write-Host '  4. 支援自動更新提示：作者發布新版時，會自動跳出視窗讓你一鍵更新！'
Write-Host '  5. 想移除可執行「點我移除盲打注音.bat」（個人學習資料可選擇保留）。'
Write-Host ''
Write-Host "安裝位置：$InstallDir" -ForegroundColor Gray
Write-Host ''
Read-Host '請按 Enter 鍵關閉視窗'
