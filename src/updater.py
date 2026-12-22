"""GitHub Releases update checker and one-click self-updater for BlindZhuyin."""

from __future__ import annotations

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
        if not url or "blindzhuyin" not in low:
            continue
        if low.endswith(".zip"):
            if best_zip is None or "installer" in low:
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

    dl_url, asset_name, asset_size = select_release_asset(data.get("assets") or [])
    info = UpdateInfo(
        version=remote_ver,
        title=str(data.get("name") or f"BlindZhuyin v{remote_ver}"),
        notes=str(data.get("body") or "").strip() or "（無額外更新說明）",
        html_url=str(data.get("html_url") or RELEASES_PAGE_URL),
        download_url=dl_url,
        asset_name=asset_name,
        asset_size=asset_size,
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

    stage_dir = Path(tempfile.gettempdir()) / "BlindZhuyin_update"
    try:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)
        stage_dir.mkdir(parents=True, exist_ok=True)

        asset_name = info.asset_name or "BlindZhuyin_update.zip"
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

        staged_exe = stage_dir / "BlindZhuyin_new.exe"
        if dl_path.suffix.lower() == ".zip":
            if not extract_exe_from_zip(dl_path, staged_exe):
                return False, "更新壓縮檔中找不到 BlindZhuyin.exe", None
        else:
            staged_exe = dl_path

        if not staged_exe.exists() or staged_exe.stat().st_size < MIN_VALID_EXE_BYTES:
            return False, "下載的更新檔案異常或損毀（檔案過小）", None

        return True, "", staged_exe
    except Exception as exc:
        return False, f"下載更新失敗：{exc}", None


def _ps_single_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def build_apply_update_ps1(
    staged_exe: Path,
    target_exe: Path,
    current_pid: int,
) -> str:
    """Build a silent PowerShell self-replace script (handles Unicode paths, no console children)."""
    stage_dir = staged_exe.parent
    src_q = _ps_single_quote(str(staged_exe))
    dst_q = _ps_single_quote(str(target_exe))
    dir_q = _ps_single_quote(str(stage_dir))
    return (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        f"$TargetPid = {int(current_pid)}\n"
        f"$Src = {src_q}\n"
        f"$Dst = {dst_q}\n"
        f"$WorkDir = {dir_q}\n"
        "\n"
        "Wait-Process -Id $TargetPid -Timeout 6 -ErrorAction SilentlyContinue\n"
        "if (Get-Process -Id $TargetPid -ErrorAction SilentlyContinue) {\n"
        "    Stop-Process -Id $TargetPid -Force -ErrorAction SilentlyContinue\n"
        "    Start-Sleep -Milliseconds 300\n"
        "}\n"
        "$DstNorm = $Dst.ToLowerInvariant()\n"
        "Get-Process -Name 'BlindZhuyin' -ErrorAction SilentlyContinue | ForEach-Object {\n"
        "    try {\n"
        "        if ($_.Path -and ($_.Path.ToLowerInvariant() -eq $DstNorm)) {\n"
        "            Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue\n"
        "        }\n"
        "    } catch {}\n"
        "}\n"
        "\n"
        "$copied = $false\n"
        "for ($i = 0; $i -lt 15; $i++) {\n"
        "    try {\n"
        "        Copy-Item -LiteralPath $Src -Destination $Dst -Force -ErrorAction Stop\n"
        "        $copied = $true\n"
        "        break\n"
        "    } catch {\n"
        "        Start-Sleep -Milliseconds 500\n"
        "    }\n"
        "}\n"
        "\n"
        "if ($copied) {\n"
        "    Unblock-File -LiteralPath $Dst -ErrorAction SilentlyContinue\n"
        "    $dstDir = Split-Path -Parent $Dst\n"
        "    Start-Process -FilePath $Dst -WorkingDirectory $dstDir\n"
        "    Start-Sleep -Seconds 1\n"
        "    Remove-Item -LiteralPath $WorkDir -Recurse -Force -ErrorAction SilentlyContinue\n"
        "}\n"
    )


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
            startupinfo=startupinfo,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True, ""
    except Exception as exc:
        return False, f"無法啟動更新程序：{exc}"
