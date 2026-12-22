"""Local crash evidence for windowed builds; no typed text or API keys are recorded."""
from __future__ import annotations

import faulthandler
import os
import sys
import time
import traceback

from src.config import default_config_path
from src.version import __version__

_stream = None


def enable() -> None:
    global _stream
    try:
        path = default_config_path().with_name("diagnostics.log")
        _stream = path.open("a", encoding="utf-8", buffering=1)
        _stream.write(f"\n{time.strftime('%Y-%m-%d %H:%M:%S')} start v{__version__} PID {os.getpid()}\n")
        faulthandler.enable(file=_stream, all_threads=True)
        sys.excepthook = report_exception
    except (OSError, RuntimeError):
        pass


def report_exception(exc_type, _exc_value, exc_tb) -> None:
    if _stream is None:
        return
    try:
        _stream.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {exc_type.__name__}\n")
        traceback.print_tb(exc_tb, file=_stream)
        _stream.flush()
    except (OSError, ValueError):
        pass
