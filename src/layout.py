"""DaChen (大千) Zhuyin keyboard layout, physical coordinates, and syllable utilities."""

from __future__ import annotations

import math
from typing import Dict, List, Set, Tuple

# Standard DaChen key rows (index 0..3) used to recompute physical coordinates for any keyboard
_KEY_ROWS: Tuple[Tuple[str, ...], ...] = (
    ("1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-"),
    ("q", "w", "e", "r", "t", "y", "u", "i", "o", "p"),
    ("a", "s", "d", "f", "g", "h", "j", "k", "l", ";"),
    ("z", "x", "c", "v", "b", "n", "m", ",", ".", "/"),
)

# Physical ANSI staggered QWERTY coordinates (keycap units: 1.0 = standard 19.05mm key pitch).
KEY_COORDS: Dict[str, Tuple[float, float]] = {}

# Standard DaChen (大千) Zhuyin mapping: 41 symbol/tone keys + Space (1st tone)
KEY_TO_BPMF: Dict[str, str] = {
    # Row 0
    "1": "ㄅ",
    "2": "ㄉ",
    "3": "ˇ",
    "4": "ˋ",
    "5": "ㄓ",
    "6": "ˊ",
    "7": "˙",
    "8": "ㄚ",
    "9": "ㄞ",
    "0": "ㄢ",
    "-": "ㄦ",
    # Row 1
    "q": "ㄆ",
    "w": "ㄊ",
    "e": "ㄍ",
    "r": "ㄐ",
    "t": "ㄔ",
    "y": "ㄗ",
    "u": "ㄧ",
    "i": "ㄛ",
    "o": "ㄟ",
    "p": "ㄣ",
    # Row 2
    "a": "ㄇ",
    "s": "ㄋ",
    "d": "ㄎ",
    "f": "ㄑ",
    "g": "ㄕ",
    "h": "ㄘ",
    "j": "ㄨ",
    "k": "ㄜ",
    "l": "ㄠ",
    ";": "ㄤ",
    # Row 3
    "z": "ㄈ",
    "x": "ㄌ",
    "c": "ㄏ",
    "v": "ㄒ",
    "b": "ㄖ",
    "n": "ㄙ",
    "m": "ㄩ",
    ",": "ㄝ",
    ".": "ㄡ",
    "/": "ㄥ",
    # Space represents 1st tone (no visible mark in Zhuyin)
    " ": "",
}

BPMF_TO_KEY: Dict[str, str] = {v: k for k, v in KEY_TO_BPMF.items() if v}

# Sets of Zhuyin symbols by category
INITIALS: Set[str] = set("ㄅㄆㄇㄈㄉㄊㄋㄌㄍㄎㄏㄐㄑㄒㄓㄔㄕㄖㄗㄘㄙ")
MEDIALS: Set[str] = set("ㄧㄨㄩ")
FINALS: Set[str] = set("ㄚㄛㄜㄝㄞㄟㄠㄡㄢㄣㄤㄥㄦ")
TONES: Set[str] = set("ˊˇˋ˙")

TONE_KEYS: Set[str] = {" ", "3", "4", "6", "7"}
NON_SPACE_TONE_KEYS: Set[str] = {"3", "4", "6", "7"}
PHONETIC_KEYS: Set[str] = set(k for k in KEY_TO_BPMF if k not in TONE_KEYS)
ALL_ZHUYIN_KEYS: Set[str] = set(KEY_TO_BPMF.keys())

# Canonical ordering for Zhuyin symbols within a syllable body
_INITIAL_ORDER = {c: 0 for c in INITIALS}
_MEDIAL_ORDER = {c: 1 for c in MEDIALS}
_FINAL_ORDER = {c: 2 for c in FINALS}


def _symbol_slot(ch: str) -> int:
    if ch in _INITIAL_ORDER:
        return 0
    if ch in _MEDIAL_ORDER:
        return 1
    if ch in _FINAL_ORDER:
        return 2
    return 3


# Precompute 42 x 42 Euclidean physical distance matrix (mutated in-place when profile changes)
KEY_DISTANCE: Dict[Tuple[str, str], float] = {}
NEAREST_KEYS: Dict[str, List[Tuple[str, float]]] = {}
ACTIVE_PROFILE_INFO: Dict[str, object] = {
    "profile_id": "ansi_standard",
    "model_name": "標準 100% / TKL 機械鍵盤 (ANSI)",
    "key_pitch_mm": 19.05,
    "row_stagger": [0.0, 0.5, 0.75, 1.25],
    "row_pitch_y_ratio": 1.0,
    "top_row_reach_factor": 1.0,
    "is_hall_effect": False,
    "debounce_ms": 0,
    "has_dedicated_arrows": True,
}


def apply_keyboard_profile(profile=None) -> Dict[str, object]:
    """Recompute KEY_COORDS, KEY_DISTANCE, and NEAREST_KEYS in-place for a keyboard profile.

    Accepts a KeyboardProfile instance or None (resets to standard ANSI 19.05mm).
    """
    if profile is None:
        pitch_mm = 19.05
        stagger = [0.0, 0.5, 0.75, 1.25]
        y_ratio = 1.0
        top_reach = 1.0
        info = {
            "profile_id": "ansi_standard",
            "model_name": "標準 100% / TKL 機械鍵盤 (ANSI)",
            "key_pitch_mm": pitch_mm,
            "row_stagger": list(stagger),
            "row_pitch_y_ratio": y_ratio,
            "top_row_reach_factor": top_reach,
            "is_hall_effect": False,
            "debounce_ms": 0,
            "has_dedicated_arrows": True,
        }
    else:
        pitch_mm = float(getattr(profile, "key_pitch_mm", 19.05))
        raw_stagger = getattr(profile, "row_stagger", [0.0, 0.5, 0.75, 1.25])
        stagger = [float(v) for v in raw_stagger] if len(raw_stagger) == 4 else [0.0, 0.5, 0.75, 1.25]
        y_ratio = float(getattr(profile, "row_pitch_y_ratio", 1.0))
        top_reach = float(getattr(profile, "top_row_reach_factor", 1.0))
        info = {
            "profile_id": str(getattr(profile, "profile_id", "custom")),
            "model_name": str(getattr(profile, "model_name", "Custom")),
            "key_pitch_mm": pitch_mm,
            "row_stagger": list(stagger),
            "row_pitch_y_ratio": y_ratio,
            "top_row_reach_factor": top_reach,
            "is_hall_effect": bool(getattr(profile, "is_hall_effect", False)),
            "debounce_ms": int(getattr(profile, "debounce_ms", 0)),
            "has_dedicated_arrows": bool(getattr(profile, "has_dedicated_arrows", True)),
        }

    scale_x = pitch_mm / 19.05
    scale_y = scale_x * y_ratio

    KEY_COORDS.clear()
    for row_idx, row_keys in enumerate(_KEY_ROWS):
        if row_idx == 0:
            # Top number/tone row offset relative to row 1 (e.g. softer on 60% boards without F-row)
            y = (1.0 - top_reach) * scale_y
        else:
            y = float(row_idx) * scale_y
        x_off = stagger[row_idx]
        for col_idx, k in enumerate(row_keys):
            KEY_COORDS[k] = ((x_off + float(col_idx)) * scale_x, y)
    # Space bar center (1st tone)
    KEY_COORDS[" "] = ((stagger[3] + 4.0) * scale_x, 4.0 * scale_y)

    all_keys = list(KEY_COORDS.keys())
    KEY_DISTANCE.clear()
    for k1 in all_keys:
        x1, y1 = KEY_COORDS[k1]
        for k2 in all_keys:
            if k1 == k2:
                KEY_DISTANCE[(k1, k2)] = 0.0
            else:
                x2, y2 = KEY_COORDS[k2]
                KEY_DISTANCE[(k1, k2)] = math.hypot(x1 - x2, y1 - y2)

    NEAREST_KEYS.clear()
    for k1 in all_keys:
        pairs = [
            (k2, KEY_DISTANCE[(k1, k2)])
            for k2 in all_keys
            if k2 != k1 and k2 != " "
        ]
        pairs.sort(key=lambda item: item[1])
        NEAREST_KEYS[k1] = pairs

    ACTIVE_PROFILE_INFO.clear()
    ACTIVE_PROFILE_INFO.update(info)
    return dict(ACTIVE_PROFILE_INFO)


def get_active_profile_summary() -> str:
    m = ACTIVE_PROFILE_INFO
    he_tag = f" ｜ 磁軸防連點 {m['debounce_ms']}ms" if m.get("is_hall_effect") else ""
    arr_tag = " ｜ 60% 無方向鍵（用 [ / ] 選字）" if not m.get("has_dedicated_arrows", True) else ""
    st = m.get("row_stagger", [0.0, 0.5, 0.75, 1.25])
    return f"鍵距 {m['key_pitch_mm']:.2f}mm ｜ 錯位 {st}{he_tag}{arr_tag}"


# Initialize default ANSI geometry on import
apply_keyboard_profile(None)


def key_distance(k1: str, k2: str) -> float:
    """Return physical Euclidean distance in keycap units between two DaChen keys."""
    if k1 == k2:
        return 0.0
    d = KEY_DISTANCE.get((k1, k2))
    if d is not None:
        return d
    return 10.0


def normalize_bpmf(syl: str) -> str:
    """Normalize a single Zhuyin syllable to canonical form with trailing tone mark.

    McBopomofo places neutral tone '˙' at the start (e.g., '˙ㄉㄜ').
    This converts it to trailing form ('ㄉㄜ˙') and orders initial-medial-final.
    Returns '' if the syllable contains invalid characters or malformed tone marks.
    """
    syl = syl.strip()
    if not syl:
        return ""
    tone = ""
    body_chars: List[str] = []
    for ch in syl:
        if ch in TONES:
            if tone:
                return ""  # multiple tone marks
            tone = ch
        elif ch in INITIALS or ch in MEDIALS or ch in FINALS:
            body_chars.append(ch)
        else:
            return ""
    if not body_chars or len(body_chars) > 3:
        return ""
    # Ensure canonical order: initial, medial, final
    body_chars.sort(key=_symbol_slot)
    return "".join(body_chars) + tone


def bpmf_to_keys(syl: str) -> str:
    """Convert a Zhuyin syllable (e.g. '˙ㄉㄜ', 'ㄉㄜ˙', 'ㄐㄧㄢˋ', 'ㄅㄚ') to DaChen keys.

    1st tone ends with ' '. Neutral tone ends with '7'.
    Returns '' if invalid.
    """
    norm = normalize_bpmf(syl)
    if not norm:
        return ""
    tone = ""
    if norm[-1] in TONES:
        tone = norm[-1]
        body = norm[:-1]
    else:
        body = norm
    keys: List[str] = []
    for ch in body:
        k = BPMF_TO_KEY.get(ch)
        if k is None:
            return ""
        keys.append(k)
    tone_key = BPMF_TO_KEY[tone] if tone else " "
    keys.append(tone_key)
    return "".join(keys)


def keys_to_bpmf(keys: str) -> str:
    """Convert a canonical key sequence (e.g. '2k7', 'r8 ', 'ru94') to Zhuyin string."""
    out: List[str] = []
    for k in keys:
        if k == " ":
            continue
        b = KEY_TO_BPMF.get(k)
        if b is not None:
            out.append(b)
    return "".join(out)


def keys_to_bpmf_display(raw_keys: str) -> str:
    """Convert a raw typed key sequence (possibly incomplete or with mistyped tones) to Zhuyin."""
    out: List[str] = []
    for k in raw_keys:
        if k == " ":
            out.append("ˉ")
        else:
            b = KEY_TO_BPMF.get(k)
            out.append(b if b is not None else k)
    return "".join(out)


def split_body_tone(keys: str) -> Tuple[str, str]:
    """Split a typed or canonical key chunk into (body_keys, tone_key).

    If no tone key is at the end (e.g. live unfinished syllable), tone_key is ''.
    Note: if a chunk contains ONLY a single tone key (e.g. '3' typed by mistake),
    returns (keys, '').
    """
    if not keys:
        return "", ""
    if keys[-1] in TONE_KEYS:
        if len(keys) == 1:
            return keys, ""
        return keys[:-1], keys[-1]
    return keys, ""


def key_display(k: str) -> str:
    """Human-readable label for a key, e.g. 'e(ㄍ)' or 'Space(一聲)'."""
    if k == " ":
        return "Space(一聲)"
    b = KEY_TO_BPMF.get(k, "")
    return f"{k}({b})" if b else k


def canonical_order_keys(body_keys: str) -> str:
    """Sort body keys into canonical Zhuyin initial-medial-final order."""
    return "".join(sorted(body_keys, key=lambda k: _symbol_slot(KEY_TO_BPMF.get(k, ""))))


# Punctuation helpers when Shift/Ctrl is used while composing
PUNCT_MAP_SHIFT: Dict[str, str] = {
    "!": "！",
    "?": "？",
    ",": "，",
    ".": "。",
    ":": "：",
    ";": "；",
    "(": "（",
    ")": "）",
    "<": "，",
    ">": "。",
    "\"": "”",
    "'": "’",
}

PUNCT_MAP_CTRL: Dict[str, str] = {
    ",": "，",
    ".": "。",
    ";": "；",
    "'": "、",
    "/": "？",
    "[": "「",
    "]": "」",
}
