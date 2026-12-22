# BlindZhuyin One-Click Installer (UTF-8 BOM for PowerShell 5.1)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$SrcDir = if ($env:BLINDZHUYIN_BAT_PATH) { Split-Path -Parent $env:BLINDZHUYIN_BAT_PATH } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
$InstallDir = Join-Path $env:LOCALAPPDATA 'BlindZhuyin'
$ExeSrc = Join-Path $SrcDir 'BlindZhuyin.exe'
$ExeDst = Join-Path $InstallDir 'BlindZhuyin.exe'
$PackageHash = '__BLINDZHUYIN_EXE_SHA256__'
$LogPath = Join-Path $env:LOCALAPPDATA 'BlindZhuyin-install.log'

function Write-InstallLog([string]$Message) {
    try { Add-Content -LiteralPath $LogPath -Value "$(Get-Date -Format s) $Message" -Encoding UTF8 } catch {}
}
Write-InstallLog 'Installer started.'

Write-Host ''
Write-Host '================================================' -ForegroundColor Green
Write-Host '   BlindZhuyin 盲打注音容錯助手 — 一鍵安裝程式' -ForegroundColor Green
Write-Host '================================================' -ForegroundColor Green
Write-Host ''

if (-not (Test-Path $ExeSrc)) {
    Write-Host '[錯誤] 找不到 BlindZhuyin.exe！請先將整個壓縮檔解壓縮後再執行。' -ForegroundColor Red
    Write-Host "安裝紀錄：$LogPath" -ForegroundColor Gray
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

function Remove-OldProgramFiles {
    # The current executable and all user data under %APPDATA% are deliberately outside these lists.
    $ProgramRoot = [IO.Path]::GetFullPath($InstallDir).TrimEnd('\')
    $CleanupCount = 0
    $LegacyNames = @('install.ps1', 'uninstall.ps1', 'BlindZhuyin_new.exe', 'BlindZhuyin_old.exe',
                     'BlindZhuyin_backup.exe', 'BlindZhuyin.exe.bak', 'apply_update.ps1', 'apply_update.bat')
    Get-ChildItem -LiteralPath $ProgramRoot -File -Force -ErrorAction SilentlyContinue | ForEach-Object {
        if (($_.Name -in $LegacyNames -or $_.Name -match '^BlindZhuyin\.exe\.(?:previous\.bak|(?:update|install|failed)-[0-9a-fA-F]{32}\.(?:tmp|bak))$') -and
            [IO.Path]::GetFullPath($_.DirectoryName).TrimEnd('\') -ieq $ProgramRoot -and
            -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            try { Remove-Item -LiteralPath $_.FullName -Force -ErrorAction Stop; $CleanupCount++ } catch {}
        }
    }

    # Do not touch staging files if an old update script may still be running.
    try {
        $Active = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe' OR Name='cmd.exe'" -ErrorAction Stop | Where-Object {
            $_.ProcessId -ne $PID -and $_.CommandLine -match 'BlindZhuyin_update[^\r\n]*apply_update\.(?:ps1|bat)'
        })
        if ($Active.Count -gt 0) { return $CleanupCount }
    } catch { return $CleanupCount }

    $TempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
    Get-ChildItem -LiteralPath $TempRoot -Directory -Force -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -match '^BlindZhuyin_update(?:_[a-zA-Z0-9_-]+)?$' -and
        [IO.Path]::GetFullPath($_.Parent.FullName).TrimEnd('\') -ieq $TempRoot -and
        -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)
    } | ForEach-Object {
        $Stage = $_.FullName
        Get-ChildItem -LiteralPath $Stage -File -Force -ErrorAction SilentlyContinue | Where-Object {
            $_.Name -in @('BlindZhuyin_new.exe', 'BlindZhuyin.exe', 'BlindZhuyin_update.zip', 'apply_update.ps1', 'apply_update.bat') -or
            $_.Name -match '^(?:BlindZhuyin-v[0-9.]+-Windows(?:-Installer)?|Windows-(?:Update|Recovery)-v[0-9.]+)\.zip$'
        } | ForEach-Object {
            if (-not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                try { Remove-Item -LiteralPath $_.FullName -Force -ErrorAction Stop; $CleanupCount++ } catch {}
            }
        }
        if (@(Get-ChildItem -LiteralPath $Stage -Force -ErrorAction SilentlyContinue).Count -eq 0) {
            Remove-Item -LiteralPath $Stage -Force -ErrorAction SilentlyContinue
        }
    }
    return $CleanupCount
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
    $ExpectedHash = Get-InstallHash $ExeSrc
    $VerifiedPackage = $PackageHash -match '^[A-Fa-f0-9]{64}$'
    if ($VerifiedPackage -and $ExpectedHash -ine $PackageHash) { throw '安裝包 SHA-256 不符，請重新取得官方完整安裝包。' }
    $Header = [IO.File]::OpenRead($ExeSrc)
    try { if ($Header.ReadByte() -ne 77 -or $Header.ReadByte() -ne 90) { throw '無效的 Windows 執行檔。' } }
    finally { $Header.Dispose() }
    if (-not (Test-Path -LiteralPath $InstallDir)) {
        New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
    }
    Copy-Item -LiteralPath $ExeSrc -Destination $Pending -ErrorAction Stop
    if ((Get-InstallHash $Pending) -ne $ExpectedHash) { throw '安裝檔案驗證失敗。' }
    Write-InstallLog 'Source and staged file verified; no preliminary executable launch.'

    Write-Host '[2/4] 關閉舊版程式並安全安裝至本機資料夾...' -ForegroundColor Cyan
    Write-InstallLog 'Replacing previous executable.'
    Get-Process -Name 'BlindZhuyin' -ErrorAction SilentlyContinue | Where-Object {
        try { $_.Path -and [IO.Path]::GetFileName($_.Path) -ieq 'BlindZhuyin.exe' } catch { $false }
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
    # Match the original installer workflow: the verified official executable is installed
    # first, then its downloaded-file marker is cleared on this installed copy only.
    if ($VerifiedPackage) {
        try { Unblock-File -LiteralPath $ExeDst -ErrorAction Stop; Write-InstallLog 'Verified installed executable prepared for launch.' }
        catch { Write-InstallLog ('Windows file marker unchanged: ' + $_.Exception.Message) }
    }
    Write-InstallLog 'Installed file verified.'

    $files = @('README.md', 'LICENSE', 'LICENSE-McBopomofo.txt', '點我移除盲打注音.bat')
    foreach ($f in $files) {
        $src = Join-Path $SrcDir $f
        if (Test-Path -LiteralPath $src -PathType Leaf) {
            Copy-Item -LiteralPath $src -Destination (Join-Path $InstallDir $f) -Force
        }
    }
} catch {
    Write-InstallLog ("Installation failed: " + $_.Exception.Message)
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
    Write-Host "安裝紀錄：$LogPath" -ForegroundColor Gray
    exit 1
}

try {
Write-Host '[3/4] 建立桌面捷徑、開始功能表與開機自動啟動...' -ForegroundColor Cyan
Write-InstallLog 'Creating shortcuts.'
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
    try {
    $parent = Split-Path -Parent $sc.Path
    if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
    $lnk = $ws.CreateShortcut($sc.Path)
    $lnk.TargetPath = $ExeDst
    $lnk.Arguments = ''
    $lnk.WorkingDirectory = $InstallDir
    $lnk.IconLocation = "$ExeDst,0"
    $lnk.Description = $sc.Desc
    $lnk.Save()
    } catch { Write-Host "[捷徑提醒] $($sc.Path)：$($_.Exception.Message)" -ForegroundColor Yellow }
}

Write-Host '[4/4] 啟動 BlindZhuyin 並確認狀態...' -ForegroundColor Cyan
    Write-InstallLog 'Launching installed application.'
    $Started = Start-Process -FilePath $ExeDst -WorkingDirectory $InstallDir -PassThru
    Start-Sleep -Seconds 8
    $Started.Refresh()
    if ($Started.HasExited -or -not (Test-Path -LiteralPath $ExeDst -PathType Leaf)) {
        $ExitDetail = if ($Started.HasExited) { $Started.ExitCode } else { 'file missing' }
        throw "新版程式未能持續執行。結束代碼：$ExitDetail"
    }
    Write-InstallLog "Installed application running. PID=$($Started.Id)"

    # When the verified new program is running, obsolete backups and staging can be removed.
    try {
    $Removed = Remove-OldProgramFiles
    $Canonical = @($shortcuts | ForEach-Object { [IO.Path]::GetFullPath($_.Path) })
    foreach ($Folder in @($desktopDir, $programsDir, $startupDir)) {
        Get-ChildItem -LiteralPath $Folder -Filter '*.lnk' -File -ErrorAction SilentlyContinue | Where-Object {
            $_.BaseName -match 'BlindZhuyin|盲打注音' -and [IO.Path]::GetFullPath($_.FullName) -notin $Canonical
        } | ForEach-Object {
            try {
                $OldShortcut = $ws.CreateShortcut($_.FullName)
                if ($OldShortcut.TargetPath -and [IO.Path]::GetFileName($OldShortcut.TargetPath) -ieq 'BlindZhuyin.exe') {
                    Remove-Item -LiteralPath $_.FullName -Force -ErrorAction Stop
                    $Removed++
                }
            } catch {}
        }
    }
    Write-Host "已清理 $Removed 個舊版程式或暫存檔案。個人學習紀錄與設定已保留。" -ForegroundColor Green
    } catch { Write-Host "[清理提醒] $($_.Exception.Message)；新版程式已正常啟動。" -ForegroundColor Yellow }
    Write-Host ''
    Write-Host '================================================' -ForegroundColor Green
    Write-Host '  安裝完成！BlindZhuyin 已成功在背景啟動。' -ForegroundColor Green
    Write-Host '================================================' -ForegroundColor Green
} catch {
    Write-InstallLog ("Launch failed: " + $_.Exception.Message)
    Write-Host "[啟動失敗] $($_.Exception.Message)" -ForegroundColor Red
    if ($Started -and -not $Started.HasExited) {
        Stop-Process -Id $Started.Id -Force -ErrorAction SilentlyContinue
        Wait-Process -Id $Started.Id -Timeout 5 -ErrorAction SilentlyContinue
    }
    try { Restore-Previous } catch { Write-Host "[回復失敗] $($_.Exception.Message)" -ForegroundColor Red }
    Write-Host '請檢查 Windows 安全性保護歷程是否有攔截紀錄，並回報此錯誤。' -ForegroundColor Yellow
    Write-Host "安裝紀錄：$LogPath" -ForegroundColor Gray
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
Write-InstallLog 'Installation completed.'
Write-Host "安裝紀錄：$LogPath" -ForegroundColor Gray
