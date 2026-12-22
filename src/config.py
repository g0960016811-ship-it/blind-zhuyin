"""Persistent JSON configuration for BlindZhuyin."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional


def default_config_path() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home())
    d = Path(appdata) / "BlindZhuyin"
    d.mkdir(parents=True, exist_ok=True)
    return d / "config.json"


@dataclass
class AppConfig:
    enabled_on_startup: bool = True
    sync_with_windows_ime: bool = True
    toggle_hotkey: str = "ctrl+alt+z"
    right_shift_tap: bool = True
    injection_mode: str = "unicode"  # "unicode" or "clipboard"

    # External keyboard auto-detection & physical geometry
    auto_detect_keyboard: bool = True
    auto_enable_on_external_keyboard: bool = False
    active_keyboard_profile_id: str = ""
    active_keyboard_override_name: str = ""
    debounce_ms_override: Optional[int] = None

    # Hybrid AI semantic correction (defaults to self-contained local self-learning AI)
    ai_enabled: bool = True
    ai_provider: str = "local_ai"  # "local_ai", "gemini", "ollama", "openai_compat"
    ai_auto_on_pause: bool = True
    ai_pause_ms: int = 600
    ai_timeout_sec: float = 4.0

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash-lite"

    ollama_url: str = "http://localhost:11434/api/chat"
    ollama_model: str = "qwen2.5:3b"

    openai_base_url: str = "https://api.openai.com/v1/chat/completions"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    # Remembered floating bar coordinates when dragged by user
    pinned_position: Optional[List[int]] = None
    candidate_theme: str = "midnight"
    candidate_custom_bg: str = "#FFF0F6"
    candidate_custom_text: str = "#782D53"

    # Live AI / key-learning status box (right-edge collapsible arrow drawer)
    show_learning_box: bool = True
    learning_box_topmost: bool = True
    learning_box_position: Optional[List[int]] = None
    learning_box_collapsed: bool = True
    learning_box_edge_y: Optional[int] = None

    # GitHub Releases auto-update notification
    auto_check_updates: bool = True
    skipped_update_version: str = ""

    # Onboarding quick-start guide (shown once on brand-new installations)
    first_run_guide_shown: bool = False

    def effective_gemini_key(self) -> str:
        return (self.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")).strip()

    def effective_openai_key(self) -> str:
        return (self.openai_api_key or os.environ.get("OPENAI_API_KEY", "")).strip()

    def is_ai_ready(self) -> bool:
        if not self.ai_enabled:
            return False
        if self.ai_provider == "local_ai":
            return True
        if self.ai_provider == "gemini":
            return bool(self.effective_gemini_key())
        if self.ai_provider == "ollama":
            return bool(self.ollama_url.strip() and self.ollama_model.strip())
        if self.ai_provider == "openai_compat":
            return bool(self.openai_base_url.strip() and self.openai_model.strip())
        return False

    @classmethod
    def load(cls, path: Optional[Path | str] = None) -> AppConfig:
        p = Path(path) if path is not None else default_config_path()
        if not p.exists():
            cfg = cls()
            cfg.save(p)
            return cfg
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        # Existing users upgrading from earlier versions skip the brand-new welcome popup
        if "first_run_guide_shown" not in data:
            filtered["first_run_guide_shown"] = True
        return cls(**filtered)

    def save(self, path: Optional[Path | str] = None) -> None:
        p = Path(path) if path is not None else default_config_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
