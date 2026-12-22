"""Entry point for BlindZhuyin (盲打注音容錯輸入助手).

Usage:
    python run.py              # Launch full system-wide assistant with tray & floating bar
    python run.py --settings   # Launch and open Settings window immediately
    python run.py --cli-test   # Interactive terminal decoder test (no OS hook)
    python run.py --self-check # Non-interactive smoke test & benchmark
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.config import AppConfig
from src.decoder import FuzzyDecoder
from src.learner import HabitLearner
from src.lexicon import Lexicon


def split_raw_input(raw: str) -> Tuple[List[str], str]:
    chunks: List[str] = []
    buf: List[str] = []
    for ch in raw.lower():
        buf.append(ch)
        if ch in (" ", "3", "4", "6", "7") and len(buf) > 1:
            chunks.append("".join(buf))
            buf = []
    return chunks, "".join(buf)


def run_self_check() -> int:
    print("=== BlindZhuyin Self-Check ===")
    t0 = time.perf_counter()
    lex = Lexicon.load()
    load_ms = (time.perf_counter() - t0) * 1000.0
    print(f"Loaded lexicon: {len(lex.syllables)} syllables, {lex.entry_count:,} entries in {load_ms:.1f} ms")

    import tempfile

    with tempfile.TemporaryDirectory() as td:
        learner = HabitLearner(Path(td) / "test.db")
        decoder = FuzzyDecoder(lex, learner)

        cases = [
            ("t8 ru04", "插件 (exact)"),
            ("r8 ru94", "插件 (typo: r→t, 9→0)"),
            ("t8 ru94", "插件 (typo: 9→0)"),
            ("ru04 q06", "鍵盤 (exact)"),
            ("eu04 q06", "鍵盤 (typo: e→r)"),
            ("2u04 so3", "電腦 (typo: o→l)"),
            ("2u04 sl3", "電腦 (exact)"),
            ("t/6 g4", "程式 (exact)"),
            ("ao6 u.3 5j4 up ", "沒有注音 (exact)"),
            ("ao6 u.3 5j4 uo ", "沒有注音 (typo: o→p)"),
            ("2u04 sl3 t/6 g4", "電腦程式 (exact)"),
            ("2u04 sl3 r/6 g4", "電腦程式 (typo: r→t)"),
        ]

        print("\nDecode samples:")
        for raw, label in cases:
            comp, act = split_raw_input(raw)
            ts = time.perf_counter()
            res = decoder.decode(comp, active_buffer=act, top_n=3)
            dt_ms = (time.perf_counter() - ts) * 1000.0
            top = [c.text for c in res.candidates[:3]]
            print(f"  {raw!r:20s} -> {top!s:30s} ({dt_ms:5.2f} ms)  [{label}]")

        if sys.platform == "win32":
            try:
                _check_settings_ui(lex, learner, decoder)
                print("Hidden settings UI check passed (all tabs).")
            finally:
                learner.close()
        else:
            learner.close()

    # Check Win32 structs
    import ctypes
    from src.win_hook import INPUT

    if sys.platform == "win32" and ctypes.sizeof(ctypes.c_void_p) == 8:
        sz = ctypes.sizeof(INPUT)
        print(f"\n64-bit INPUT struct size: {sz} bytes (expected 40)")
        assert sz == 40, f"Unexpected INPUT size: {sz}"

    print("\nSelf-check passed!")
    return 0


def _check_settings_ui(lex, learner, decoder) -> None:
    """Exercise the full settings window in the packaged app without taking focus."""
    import tkinter as tk
    from src.ai_corrector import AICorrector
    from src.local_ai import LocalTypingAI
    from src.ui_settings import SettingsWindow

    window = tk.Tk()
    window.withdraw()
    local = LocalTypingAI(db_path=learner.db_path)
    try:
        config = AppConfig()
        ai = AICorrector(config, local_ai=local)
        settings = SettingsWindow(window, config, lex, learner, decoder, ai,
                                  lambda: True, lambda enabled: None, lambda: None, lambda: None,
                                  local_ai=local)
        settings.show(0, display=False)
        tabs = settings._notebook.tabs()
        assert len(tabs) == 6, "Settings tabs did not build"
        for index in range(len(tabs)):
            settings.show(index, display=False)
            window.update_idletasks()
        settings.show(0, display=False)
    finally:
        local.close()
        window.destroy()


def run_cli_test() -> int:
    lex = Lexicon.load()
    learner = HabitLearner()
    learner.apply_custom_phrases_to_lexicon(lex)
    decoder = FuzzyDecoder(lex, learner)
    print("BlindZhuyin CLI 測試模式（輸入大千英文鍵位，空白代表一聲，輸入 q 離開）")
    print("範例：t8 ru04（插件）、t8 ru94（按偏測試）、eu04 q06（鍵盤按偏）\n")
    try:
        while True:
            raw = input("按鍵> ")
            if raw.strip().lower() in ("q", "quit", "exit"):
                break
            comp, act = split_raw_input(raw)
            t0 = time.perf_counter()
            res = decoder.decode(comp, active_buffer=act, top_n=5)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            print(f"  注音: {res.raw_bpmf_preview}  ({dt_ms:.1f} ms)")
            for i, c in enumerate(res.candidates, 1):
                print(f"  {i}. {c.text}  (score={c.score:.2f}, diffs={c.diffs})")
            print()
    finally:
        learner.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="BlindZhuyin 盲打注音容錯輸入助手")
    parser.add_argument("--settings", action="store_true", help="啟動時直接開啟設定視窗")
    parser.add_argument("--cli-test", action="store_true", help="終端機離線解碼測試模式")
    parser.add_argument("--self-check", action="store_true", help="非互動式自我檢查與速度測試")
    args = parser.parse_args()

    if args.self_check:
        return run_self_check()
    if args.cli_test:
        return run_cli_test()

    from src.diagnostics import enable
    enable()
    from src.app import BlindZhuyinApp

    cfg = AppConfig.load()
    app = BlindZhuyinApp(config=cfg)
    app.run(open_settings_on_start=args.settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
