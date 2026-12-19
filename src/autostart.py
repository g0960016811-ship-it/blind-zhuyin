"""Windows Startup, Desktop, and Start Menu shortcut management for BlindZhuyin."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, Tuple

from src.win_tray import write_ico_file

ROOT_DIR = Path(__file__).resolve().parent.parent
RUN_PYW = ROOT_DIR / "run.pyw"
ICON_PATH = ROOT_DIR / "data" / "blind_zhuyin.ico"


def get_pythonw_path() -> Path:
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    if candidate.exists():
        return candidate
    return exe


def get_shortcut_paths() -> Dict[str, Path]:
    appdata = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    userprofile = Path(os.environ.get("USERPROFILE", str(Path.home())))
    startup_dir = appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    programs_dir = appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    desktop_dir = userprofile / "Desktop"
    return {
        "startup": startup_dir / "BlindZhuyin.lnk",
        "desktop": desktop_dir / "盲打注音 BlindZhuyin.lnk",
        "start_menu": programs_dir / "盲打注音 BlindZhuyin.lnk",
    }


def get_launch_command() -> Tuple[Path, str, Path]:
    """Return (target_exe, arguments, working_dir) for source or frozen PyInstaller builds."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return exe, "", exe.parent
    return get_pythonw_path(), f'"{RUN_PYW}"', ROOT_DIR


def ensure_icon() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    if not ICON_PATH.exists() or ICON_PATH.stat().st_size == 0:
        write_ico_file(ICON_PATH, active=True)
    return ICON_PATH


def _ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _create_shortcut(lnk_path: Path, target: Path, args: str, work_dir: Path, icon: Path, desc: str) -> None:
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut({_ps_quote(str(lnk_path))}); "
        f"$s.TargetPath = {_ps_quote(str(target))}; "
        f"$s.Arguments = {_ps_quote(args)}; "
        f"$s.WorkingDirectory = {_ps_quote(str(work_dir))}; "
        f"$s.IconLocation = {_ps_quote(str(icon) + ',0')}; "
        f"$s.Description = {_ps_quote(desc)}; "
        "$s.Save()"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        creationflags=0x08000000 if sys.platform == "win32" else 0,  # CREATE_NO_WINDOW
    )
    if proc.returncode != 0:
        raise RuntimeError(f"建立捷徑失敗 ({lnk_path}): {proc.stderr.strip() or proc.stdout.strip()}")


def is_autostart_enabled() -> bool:
    return get_shortcut_paths()["startup"].exists()


def set_autostart(enabled: bool) -> Tuple[bool, str]:
    startup_lnk = get_shortcut_paths()["startup"]
    try:
        if enabled:
            icon = ensure_icon()
            target, args, work_dir = get_launch_command()
            _create_shortcut(
                startup_lnk,
                target,
                args,
                work_dir,
                icon,
                "BlindZhuyin 盲打注音容錯助手",
            )
            return True, f"已開啟開機自動啟動：{startup_lnk}"
        else:
            if startup_lnk.exists():
                startup_lnk.unlink()
            return True, "已關閉開機自動啟動"
    except Exception as exc:
        return False, str(exc)


def install_all_shortcuts(enable_autostart: bool = True) -> Dict[str, Path]:
    paths = get_shortcut_paths()
    target, args, work_dir = get_launch_command()
    icon = ensure_icon()
    desc = "BlindZhuyin 盲打注音容錯助手（跟隨 Windows 中／英自動切換）"
    created: Dict[str, Path] = {}

    for key in ("desktop", "start_menu"):
        _create_shortcut(paths[key], target, args, work_dir, icon, desc)
        created[key] = paths[key]

    if enable_autostart:
        _create_shortcut(paths["startup"], target, args, work_dir, icon, desc)
        created["startup"] = paths["startup"]
    elif paths["startup"].exists():
        paths["startup"].unlink()

    return created


def uninstall_all_shortcuts() -> Dict[str, bool]:
    paths = get_shortcut_paths()
    removed: Dict[str, bool] = {}
    for key, p in paths.items():
        if p.exists():
            p.unlink()
            removed[key] = True
        else:
            removed[key] = False
    return removed
