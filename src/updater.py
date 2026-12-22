"""GitHub Releases update checker and one-click self-updater for BlindZhuyin."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import requests

from src.version import RELEASES_API_URL, RELEASES_PAGE_URL, __version__

MIN_VALID_EXE_BYTES = 1_000_000


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    title: str
    notes: str
    html_url: str
    download_url: str
    asset_name: str
    asset_size: int = 0
    asset_digest: str = ""


def parse_version(version_str: str) -> Tuple[int, ...]:
    """Parse semantic version strings like 'v1.2.3' or '1.2' into integer tuples."""
    s = (version_str or "").strip()
    if s.lower().startswith("v"):
        s = s[1:]
    nums = [int(m) for m in re.findall(r"\d+", s)[:4]]
    return tuple(nums) if nums else (0,)


def is_newer_version(remote: str, current: str = __version__) -> bool:
    """Return True when remote version tuple is strictly greater than current."""
    r = parse_version(remote)
    c = parse_version(current)
    max_len = max(len(r), len(c))
    r_pad = r + (0,) * (max_len - len(r))
    c_pad = c + (0,) * (max_len - len(c))
    return r_pad > c_pad


def select_release_asset(assets: List[Dict]) -> Tuple[str, str, int]:
    """Choose the best Windows release asset (prefer BlindZhuyin .zip, then .exe)."""
    best_zip: Optional[Tuple[str, str, int]] = None
    best_exe: Optional[Tuple[str, str, int]] = None

    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        size = int(asset.get("size") or 0)
        low = name.lower()
        # The safe-update filename is recognized only by v1.3.1 and later.
        # Older clients must use the release webpage and a manual recovery install.
        guarded_update = low.startswith("windows-update-v") and low.endswith(".zip")
        if not url or ("blindzhuyin" not in low and not guarded_update):
            continue
        if low.endswith(".zip"):
            if best_zip is None or guarded_update or "installer" in low:
                best_zip = (url, name, size)
        elif low.endswith(".exe"):
            if best_exe is None:
                best_exe = (url, name, size)

    if best_zip is not None:
        return best_zip
    if best_exe is not None:
        return best_exe
    return "", "", 0


def check_for_updates_sync(
    current_version: str = __version__,
    timeout_sec: float = 5.0,
    api_url: str = RELEASES_API_URL,
) -> Tuple[Optional[UpdateInfo], Optional[str]]:
    """Check GitHub Releases for a newer version.

    Returns:
        (UpdateInfo, None) when a newer release exists.
        (None, None) when already up to date.
        (None, error_message) on network or parse error.
    """
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"BlindZhuyin/{current_version}",
    }
    try:
        resp = requests.get(api_url, headers=headers, timeout=timeout_sec)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        return None, str(exc)

    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return None, "GitHub API 未回傳版本號"

    remote_ver = tag[1:] if tag.lower().startswith("v") else tag
    if not is_newer_version(remote_ver, current_version):
        return None, None

    assets = data.get("assets") or []
    dl_url, asset_name, asset_size = select_release_asset(assets)
    digest = next((str(asset.get("digest") or "") for asset in assets
                   if isinstance(asset, dict) and asset.get("browser_download_url") == dl_url), "")
    info = UpdateInfo(
        version=remote_ver,
        title=str(data.get("name") or f"BlindZhuyin v{remote_ver}"),
        notes=str(data.get("body") or "").strip() or "（無額外更新說明）",
        html_url=str(data.get("html_url") or RELEASES_PAGE_URL),
        download_url=dl_url,
        asset_name=asset_name,
        asset_size=asset_size,
        asset_digest=digest,
    )
    return info, None


def extract_exe_from_zip(zip_path: Path, dest_exe: Path) -> bool:
    """Extract BlindZhuyin.exe from a release zip (supports nested folders)."""
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            target_member = None
            for name in zf.namelist():
                if Path(name).name.lower() == "blindzhuyin.exe":
                    target_member = name
                    break
            if not target_member:
                return False
            dest_exe.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(target_member, "r") as src, open(dest_exe, "wb") as dst:
                shutil.copyfileobj(src, dst)
        return dest_exe.exists() and dest_exe.stat().st_size > 0
    except Exception:
        return False


def download_and_stage_update(
    info: UpdateInfo,
    on_progress: Optional[Callable[[int, int], None]] = None,
    timeout_sec: float = 120.0,
) -> Tuple[bool, str, Optional[Path]]:
    """Download the release asset to %TEMP% and return the staged BlindZhuyin.exe path."""
    if not info.download_url:
        return False, "此版本未附上可直接下載的執行檔，請前往網頁手動下載。", None

    stage_dir = None
    staged_ok = False
    try:
        stage_dir = Path(tempfile.mkdtemp(prefix="BlindZhuyin_update_"))
        asset_name = Path(info.asset_name).name or "BlindZhuyin_update.zip"
        dl_path = stage_dir / asset_name
        headers = {"User-Agent": f"BlindZhuyin/{__version__}"}

        with requests.get(info.download_url, headers=headers, stream=True, timeout=timeout_sec) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length") or info.asset_size or 0)
            received = 0
            with open(dl_path, "wb") as fh:
                for chunk in resp.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    received += len(chunk)
                    if on_progress is not None:
                        on_progress(received, total)

        if total and received != total:
            return False, "更新下載不完整，舊版仍可正常使用。", None
        if info.asset_digest.startswith("sha256:"):
            with dl_path.open("rb") as fh:
                actual = hashlib.file_digest(fh, "sha256").hexdigest()
            if actual.lower() != info.asset_digest.split(":", 1)[1].lower():
                return False, "更新檔案雜湊驗證失敗，舊版仍可正常使用。", None

        staged_exe = stage_dir / "BlindZhuyin_new.exe"
        if dl_path.suffix.lower() == ".zip":
            if not extract_exe_from_zip(dl_path, staged_exe):
                return False, "更新壓縮檔中找不到 BlindZhuyin.exe", None
        else:
            staged_exe = dl_path

        if not staged_exe.exists() or staged_exe.stat().st_size < MIN_VALID_EXE_BYTES:
            return False, "下載的更新檔案異常或損毀（檔案過小）", None

        with staged_exe.open("rb") as fh:
            if fh.read(2) != b"MZ":
                return False, "更新檔案不是有效 Windows 執行檔。", None
        if sys.platform == "win32":
            process = subprocess.run(
                [str(staged_exe), "--self-check"],
                env=_restart_environment(), creationflags=0x08000000,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=45,
            )
            if process.returncode != 0:
                return False, "新版程式啟動驗證失敗，舊版仍可正常使用。", None
        staged_ok = True
        return True, "", staged_exe
    except Exception as exc:
        return False, f"下載或驗證更新失敗：{exc}", None
    finally:
        if stage_dir is not None and not staged_ok:
            shutil.rmtree(stage_dir, ignore_errors=True)


def _restart_environment() -> Dict[str, str]:
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _ps_single_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_apply_update_ps1(
    staged_exe: Path,
    target_exe: Path,
    current_pid: int,
) -> str:
    """Build a transactional, silent self-update with rollback and a failure log."""
    script = r'''$ErrorActionPreference = 'Stop'
$TargetPid = __PID__
$Src = __SRC__
$Dst = __DST__
$WorkDir = __WORK__
$DstDir = Split-Path -Parent $Dst
$Token = [Guid]::NewGuid().ToString('N')
$Pending = "$Dst.update-$Token.tmp"
$Backup = "$Dst.update-$Token.bak"
$Failed = "$Dst.failed-$Token.bak"
$LogPath = Join-Path $DstDir 'update.log'
$NewProcess = $null
$PreviousProcess = $null
$Replaced = $false
$Success = $false

function Write-UpdateLog([string]$Message) {
    try { Add-Content -LiteralPath $LogPath -Value "$(Get-Date -Format s) $Message" -Encoding UTF8 } catch {}
}

function Get-UpdateHash([string]$Path) {
    $Hash = [Security.Cryptography.SHA256]::Create()
    $Stream = [IO.File]::OpenRead($Path)
    try { [BitConverter]::ToString($Hash.ComputeHash($Stream)).Replace('-', '') }
    finally { $Stream.Dispose(); $Hash.Dispose() }
}

function Get-InstalledProcesses {
    $Name = [IO.Path]::GetFileNameWithoutExtension($Dst)
    @(Get-Process -Name $Name -ErrorAction SilentlyContinue | Where-Object {
        try { $_.Path -and ([IO.Path]::GetFullPath($_.Path) -ieq [IO.Path]::GetFullPath($Dst)) } catch { $false }
    })
}

function Start-Installed {
    # The old one-file bootloader and its extracted directory no longer exist.
    $env:PYINSTALLER_RESET_ENVIRONMENT = '1'
    Start-Process -FilePath $Dst -WorkingDirectory $DstDir -WindowStyle Hidden -PassThru -ErrorAction Stop
}

function Show-UpdateFailure([string]$Message) {
    try {
        $Shell = New-Object -ComObject WScript.Shell
        [void]$Shell.Popup($Message, 20, 'BlindZhuyin 更新提示', 48)
    } catch {}
}

try {
    Write-UpdateLog 'Preparing update.'
    if (-not (Test-Path -LiteralPath $Src -PathType Leaf)) { throw 'Staged executable is missing.' }
    if (-not (Test-Path -LiteralPath $Dst -PathType Leaf)) { throw 'Installed executable is missing.' }
    # Copy beside the existing EXE first. ReplaceFile can then switch both paths atomically.
    Copy-Item -LiteralPath $Src -Destination $Pending -ErrorAction Stop
    $ExpectedHash = (Get-UpdateHash $Src)
    if ((Get-UpdateHash $Pending) -ne $ExpectedHash) { throw 'Staged copy hash mismatch.' }
    Wait-Process -Id $TargetPid -Timeout 15 -ErrorAction SilentlyContinue
    for ($i = 0; $i -lt 60; $i++) {
        try {
            if (@(Get-InstalledProcesses).Count -gt 0) { throw 'Previous process still closing.' }
            [IO.File]::Replace($Pending, $Dst, $Backup)
            $Replaced = $true
            break
        } catch {
            if ($i -eq 59) { throw }
            Start-Sleep -Milliseconds 500
        }
    }
    if (-not $Replaced -or -not (Test-Path -LiteralPath $Backup -PathType Leaf)) { throw 'Atomic replacement did not complete.' }
    if ((Get-UpdateHash $Dst) -ne $ExpectedHash) { throw 'Installed hash mismatch.' }
    $NewProcess = Start-Installed
    Start-Sleep -Seconds 8
    $NewProcess.Refresh()
    if ($NewProcess.HasExited -or -not (Test-Path -LiteralPath $Dst -PathType Leaf)) { throw 'New application did not stay running.' }
    $Success = $true
    Write-UpdateLog 'Update successful; previous executable retained as backup.'
    try { Move-Item -LiteralPath $Backup -Destination "$Dst.previous.bak" -Force } catch {}
} catch {
    Write-UpdateLog ("Update failed: " + $_.Exception.Message)
    if ($NewProcess -and -not $NewProcess.HasExited) {
        Stop-Process -Id $NewProcess.Id -Force -ErrorAction SilentlyContinue
        Wait-Process -Id $NewProcess.Id -Timeout 5 -ErrorAction SilentlyContinue
    }
    try {
        if (Test-Path -LiteralPath $Backup -PathType Leaf) {
            for ($attempt = 0; $attempt -lt 20; $attempt++) {
                try {
                    if (Test-Path -LiteralPath $Dst -PathType Leaf) {
                        [IO.File]::Replace($Backup, $Dst, $Failed)
                    } else {
                        [IO.File]::Move($Backup, $Dst)
                    }
                    break
                } catch {
                    if ($attempt -eq 19) { throw }
                    Start-Sleep -Milliseconds 500
                }
            }
            Write-UpdateLog 'Previous executable restored.'
        }
        if (@(Get-InstalledProcesses).Count -eq 0 -and (Test-Path -LiteralPath $Dst -PathType Leaf)) {
            $PreviousProcess = Start-Installed
        }
    } catch { Write-UpdateLog ("Recovery failed: " + $_.Exception.Message) }
    Show-UpdateFailure '更新未成功。程式已嘗試恢復舊版；如仍無法啟動，請至 GitHub 下載完整安裝包，直接覆蓋安裝。個人學習資料未被刪除。'
} finally {
    if (Test-Path -LiteralPath $Pending -PathType Leaf) { Remove-Item -LiteralPath $Pending -Force -ErrorAction SilentlyContinue }
    # Only remove individual staging files after success. Never recursively delete a directory.
    if ($Success) {
        $StageFull = [IO.Path]::GetFullPath($WorkDir).TrimEnd('\')
        $TempFull = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
        $Prefix = $StageFull + '\'
        if ($StageFull.StartsWith($TempFull + '\', [StringComparison]::OrdinalIgnoreCase) -and
            (Split-Path -Leaf $StageFull).StartsWith('BlindZhuyin_update_') -and
            -not ([IO.Path]::GetFullPath($Dst).StartsWith($Prefix, [StringComparison]::OrdinalIgnoreCase))) {
            Get-ChildItem -LiteralPath $StageFull -File -ErrorAction SilentlyContinue | ForEach-Object {
                Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue
            }
            if (@(Get-ChildItem -LiteralPath $StageFull -Force -ErrorAction SilentlyContinue).Count -eq 0) {
                Remove-Item -LiteralPath $StageFull -Force -ErrorAction SilentlyContinue
            }
        }
    }
}
if (-not $Success) { exit 1 }
exit 0
'''
    return (script.replace("__PID__", str(int(current_pid)))
                  .replace("__SRC__", _ps_single_quote(str(staged_exe)))
                  .replace("__DST__", _ps_single_quote(str(target_exe)))
                  .replace("__WORK__", _ps_single_quote(str(staged_exe.parent))))


def launch_self_replace_and_restart(
    staged_exe: Path,
    target_exe: Path,
    current_pid: Optional[int] = None,
) -> Tuple[bool, str]:
    """Launch a 100% silent hidden PowerShell script to replace target_exe and restart."""
    if sys.platform != "win32":
        return False, "僅支援 Windows 自動更新"

    pid = int(current_pid if current_pid is not None else os.getpid())
    stage_dir = staged_exe.parent
    ps1_path = stage_dir / "apply_update.ps1"
    ps1_content = build_apply_update_ps1(staged_exe.resolve(), target_exe.resolve(), pid)

    try:
        # UTF-8 BOM ensures Windows PowerShell 5.1 reads Chinese/Unicode paths properly
        ps1_path.write_bytes(b"\xef\xbb\xbf" + ps1_content.encode("utf-8"))
    except Exception as exc:
        return False, f"無法建立更新腳本：{exc}"

    try:
        CREATE_NO_WINDOW = 0x08000000
        # IMPORTANT: Do NOT combine CREATE_NO_WINDOW with DETACHED_PROCESS on Windows 11,
        # otherwise Windows Terminal attaches and pops up a stuck black window.
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0  # SW_HIDE
        subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ps1_path),
            ],
            creationflags=CREATE_NO_WINDOW,
            env=_restart_environment(),
            startupinfo=startupinfo,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True, ""
    except Exception as exc:
        return False, f"無法啟動更新程序：{exc}"
