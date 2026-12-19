"""CLI installer for BlindZhuyin Desktop, Start Menu, and Windows Startup shortcuts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.autostart import install_all_shortcuts, uninstall_all_shortcuts


def main() -> int:
    parser = argparse.ArgumentParser(description="安裝或移除 BlindZhuyin Windows 捷徑與開機自動啟動")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true", help="建立桌面、開始功能表與開機自動啟動捷徑")
    group.add_argument("--no-autostart", action="store_true", help="僅建立桌面與開始功能表捷徑（不開機自啟）")
    group.add_argument("--uninstall", action="store_true", help="移除所有捷徑與開機自動啟動")
    args = parser.parse_args()

    if args.install:
        created = install_all_shortcuts(enable_autostart=True)
        print("[OK] 已建立以下捷徑：")
        for k, p in created.items():
            print(f"  - {k}: {p}")
    elif args.no_autostart:
        created = install_all_shortcuts(enable_autostart=False)
        print("[OK] 已建立桌面與開始功能表捷徑：")
        for k, p in created.items():
            print(f"  - {k}: {p}")
    else:
        removed = uninstall_all_shortcuts()
        print("[OK] 移除結果：")
        for k, ok in removed.items():
            print(f"  - {k}: {'已移除' if ok else '原本不存在'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
