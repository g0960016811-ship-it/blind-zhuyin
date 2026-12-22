"""Interactive author tool to bump version, rebuild, push to GitHub, and broadcast an update."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.updater import is_newer_version
from src.version import GITHUB_REPO, __version__


def _find_tool(name: str, fallback: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    if Path(fallback).exists():
        return fallback
    raise FileNotFoundError(f"找不到 {name}，請確認已安裝。")


def _build_env(git_exe: str) -> dict:
    env = dict(os.environ)
    git_dir = str(Path(git_exe).parent)
    if git_dir.lower() not in env.get("PATH", "").lower():
        env["PATH"] = git_dir + os.pathsep + env.get("PATH", "")
    return env


def _update_version_file(new_ver: str) -> None:
    vp = ROOT / "src" / "version.py"
    txt = vp.read_text(encoding="utf-8")
    updated = re.sub(r'__version__\s*=\s*"[^"]+"', f'__version__ = "{new_ver}"', txt, count=1)
    if updated == txt:
        raise RuntimeError("無法更新 src/version.py 中的 __version__")
    vp.write_text(updated, encoding="utf-8")


def main() -> int:
    print("===================================================")
    print("  BlindZhuyin — 作者一鍵發布新版本 / 推送更新提示")
    print("===================================================")
    print(f"目前版本：v{__version__}")
    print(f"目標倉庫：https://github.com/{GITHUB_REPO}")
    print()

    raw_ver = input("請輸入新版本號（例如 1.2.0，直接按 Enter 取消）：").strip().lstrip("vV")
    if not raw_ver:
        print("已取消。")
        return 0
    if not re.fullmatch(r"\d+\.\d+(\.\d+)?", raw_ver):
        print(f"版本號格式錯誤：{raw_ver}（請使用如 1.2.0 的格式）")
        return 1
    if not is_newer_version(raw_ver, __version__):
        print(f"警告：v{raw_ver} 沒有比目前 v{__version__} 新，使用者的自動更新不會跳提示！")
        confirm = input("仍要繼續嗎？[y/N]：").strip().lower()
        if confirm not in ("y", "yes"):
            return 0

    print("\n請輸入這次的更新說明（使用者彈窗會看到這段內容，可多行，直接按 Enter 空行結束）：")
    lines = []
    while True:
        ln = input()
        if not ln:
            break
        lines.append(ln)
    notes = "\n".join(lines).strip() or f"- 版本更新至 v{raw_ver}"

    git_exe = _find_tool("git", r"C:\Program Files\Git\cmd\git.exe")
    gh_exe = _find_tool("gh", r"C:\Program Files\GitHub CLI\gh.exe")
    env = _build_env(git_exe)

    print(f"\n[1/5] 更新版本號為 v{raw_ver}...")
    _update_version_file(raw_ver)
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    text = re.sub(r"(?:BlindZhuyin-v[0-9.]+-Windows-Installer|Windows-(?:Recovery|Update)-v[0-9.]+)\.zip",
                  f"Windows-Update-v{raw_ver}.zip", text)
    readme.write_text(text, encoding="utf-8")

    print("[2/5] 執行單元測試...")
    t_proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=str(ROOT), env=env)
    if t_proc.returncode != 0:
        print("單元測試失敗，已中止發布！請先修正問題。")
        return 1

    print("驗證 Windows 更新及安裝回復流程...")
    integration = subprocess.run([sys.executable, str(ROOT / "scripts" / "verify_windows_update.py")],
                                 cwd=str(ROOT), env=env)
    if integration.returncode != 0:
        print("Windows 更新整合測試失敗，已中止發布！")
        return 1

    print("[3/5] 打包免安裝一鍵安裝資源包...")
    b_proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_release_pack.py"), "--version", raw_ver],
        cwd=str(ROOT),
        env=env,
    )
    if b_proc.returncode != 0:
        print("打包失敗，已中止發布！")
        return 1

    zip_path = ROOT / "dist" / f"BlindZhuyin-v{raw_ver}-Windows-Installer.zip"
    if not zip_path.exists():
        print(f"找不到打包檔案：{zip_path}")
        return 1

    # Exercise the actual release executable, including all hidden settings tabs.
    checked = subprocess.run([str(ROOT / "dist" / "BlindZhuyin.exe"), "--self-check"],
                             cwd=str(ROOT), env=env, timeout=60,
                             creationflags=0x08000000 if sys.platform == "win32" else 0)
    if checked.returncode != 0:
        print("封裝後的 EXE 自我檢查失敗，已中止發布！")
        return 1

    # Legacy updaters ignore this name, preventing them from running the old unsafe script.
    safe_zip = zip_path.with_name(f"Windows-Update-v{raw_ver}.zip")
    shutil.copy2(zip_path, safe_zip)

    print("[4/5] 提交並推送原始碼到 GitHub...")
    subprocess.run([git_exe, "add", "."], cwd=str(ROOT), env=env, check=True)
    c_proc = subprocess.run([git_exe, "commit", "-m", f"Release v{raw_ver}"], cwd=str(ROOT), env=env)
    if c_proc.returncode != 0:
        print("沒有新的檔案變更需要 commit，繼續推送...")
    subprocess.run([git_exe, "push", "origin", "main"], cwd=str(ROOT), env=env, check=True)

    print(f"[5/5] 發布 GitHub Release v{raw_ver}（發布後所有使用者的更新提示立即生效）...")
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False) as tf:
        tf.write(f"## BlindZhuyin v{raw_ver}\n\n{notes}\n")
        notes_path = tf.name
    try:
        subprocess.run(
            [
                gh_exe,
                "release",
                "create",
                f"v{raw_ver}",
                str(safe_zip),
                "--title",
                f"BlindZhuyin v{raw_ver} (Windows 一鍵安裝資源包)",
                "--latest",
                "--notes-file",
                notes_path,
            ],
            cwd=str(ROOT),
            env=env,
            check=True,
        )
    finally:
        try:
            Path(notes_path).unlink(missing_ok=True)
        except Exception:
            pass

    print("\n===================================================")
    print(f"  發布成功！v{raw_ver} 已上線。")
    print(f"  下載頁：https://github.com/{GITHUB_REPO}/releases/tag/v{raw_ver}")
    print("  所有使用者的電腦下次啟動（或點「檢查更新」）就會跳出更新提示！")
    print("===================================================")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
