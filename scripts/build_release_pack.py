"""Build BlindZhuyin.exe and package the one-click Windows installer resource pack ZIP."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.version import __version__


def build_exe() -> Path:
    spec = ROOT / "BlindZhuyin.spec"
    print(f"[1/2] 正在使用 PyInstaller 打包 {spec.name}...")
    proc = subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", str(spec)],
        cwd=str(ROOT),
    )
    if proc.returncode != 0:
        raise RuntimeError(f"PyInstaller 打包失敗 (exit={proc.returncode})")
    exe_path = ROOT / "dist" / "BlindZhuyin.exe"
    if not exe_path.exists():
        raise FileNotFoundError(f"找不到打包輸出：{exe_path}")
    return exe_path


def build_embedded_batch(template: Path, script_text: str, exe_hash: str = "") -> bytes:
    """Generate a standalone BAT with the complete PowerShell installer embedded."""
    if exe_hash:
        script_text = script_text.replace("__BLINDZHUYIN_EXE_SHA256__", exe_hash)
    text = template.read_text(encoding="ascii").rstrip() + "\n# BLINDZHUYIN_POWERSHELL_PAYLOAD\n" + script_text.lstrip("\ufeff")
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")


def package_installer_zip(exe_path: Path, version: str = __version__) -> Path:
    zip_path = ROOT / "dist" / f"BlindZhuyin-v{version}-Windows-Installer.zip"
    top_dir = f"BlindZhuyin-v{version}"
    files = [
        (exe_path, f"{top_dir}/BlindZhuyin.exe"),
        (ROOT / "README.md", f"{top_dir}/README.md"),
        (ROOT / "LICENSE", f"{top_dir}/LICENSE"),
        (ROOT / "data" / "LICENSE-McBopomofo.txt", f"{top_dir}/LICENSE-McBopomofo.txt"),
    ]
    for src, _ in files:
        if not src.exists():
            raise FileNotFoundError(f"缺少打包檔案：{src}")

    print(f"[2/2] 正在封裝資源包：{zip_path.name}...")
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with exe_path.open("rb") as executable:
        exe_hash = hashlib.file_digest(executable, "sha256").hexdigest()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for src, arcname in files:
            zf.write(src, arcname=arcname)
        for name, script in (("點我一鍵安裝.bat", "install.ps1"), ("點我移除盲打注音.bat", "uninstall.ps1")):
            payload = (ROOT / "installer" / script).read_text(encoding="utf-8-sig")
            zf.writestr(f"{top_dir}/{name}", build_embedded_batch(ROOT / "installer" / name, payload, exe_hash))

    # Verify archive integrity
    with zipfile.ZipFile(zip_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise RuntimeError(f"壓縮檔損毀：{bad}")
        for filename in ("點我一鍵安裝.bat", "點我移除盲打注音.bat"):
            batch = zf.read(f"{top_dir}/{filename}")
            if b"\r\n# BLINDZHUYIN_POWERSHELL_PAYLOAD\r\n" not in batch:
                raise RuntimeError(f"安裝腳本未內嵌：{filename}")
        total = len(zf.infolist())

    mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"完成！輸出：{zip_path} ({mb:.2f} MB, {total} 個檔案，完整性驗證通過)")
    return zip_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build BlindZhuyin standalone Windows installer ZIP")
    parser.add_argument("--skip-build", action="store_true", help="沿用既有的 dist/BlindZhuyin.exe")
    parser.add_argument("--version", default=__version__, help="覆寫打包版本號")
    args = parser.parse_args()

    exe_path = ROOT / "dist" / "BlindZhuyin.exe" if args.skip_build else build_exe()
    if not exe_path.exists():
        raise FileNotFoundError(f"找不到 {exe_path}，請移除 --skip-build 重新打包。")
    package_installer_zip(exe_path, version=args.version.lstrip("vV"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
