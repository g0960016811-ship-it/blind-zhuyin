"""Ultra-compact bit-packed flat-prefix Lexicon for fast, low-memory fuzzy Zhuyin decoding."""

from __future__ import annotations

import gc
import gzip
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.layout import bpmf_to_keys, normalize_bpmf, split_body_tone

_BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
DEFAULT_LEXICON_PATH = _BASE_DIR / "data" / "lexicon.tsv.gz"

# Bit-packing: 11 bits per syllable ID (supports up to 2,046 distinct syllables; currently 1,416)
SID_SHIFT = 11


def pack_step(prefix_key: int, sid: int) -> int:
    """Append a syllable ID to a packed integer prefix key (0 = root)."""
    return (prefix_key << SID_SHIFT) | (sid + 1)


@dataclass(frozen=True, slots=True)
class SyllableInfo:
    id: int
    bpmf: str   # normalized Zhuyin with trailing tone mark (empty for 1st tone)
    keys: str   # canonical DaChen key sequence (trailing ' ' for 1st tone)
    body: str   # phonetic keys without tone
    tone: str   # tone key: ' ', '3', '4', '6', or '7'


class Lexicon:
    """Memory-efficient syllable table, bit-packed flat prefix map, and single-char index."""

    def __init__(self) -> None:
        self.syllables: List[SyllableInfo] = []
        self.bpmf_to_id: Dict[str, int] = {}
        self.keys_to_id: Dict[str, int] = {}
        # Flat prefix map:
        #   key absent  -> dead branch
        #   value None  -> valid intermediate prefix (no phrase ends here)
        #   value tuple -> alternating (phrase1, lp1, phrase2, lp2, ...) sorted descending by lp
        self.trie_map: Dict[int, Optional[Tuple[object, ...]]] = {}
        # Single-character reverse reading map ONLY (saves ~133k multi-char phrase entries!)
        self.char_to_readings: Dict[str, Tuple[str, ...]] = {}
        self.max_phrase_len: int = 6
        self.entry_count: int = 0
        self.user_phrase_base_lp: float = -8.5

    def _intern_syllable(self, bpmf: str) -> Optional[int]:
        sid = self.bpmf_to_id.get(bpmf)
        if sid is not None:
            return sid
        keys = bpmf_to_keys(bpmf)
        if not keys:
            return None
        body, tone = split_body_tone(keys)
        if not body:
            return None
        sid = len(self.syllables)
        if sid >= (1 << SID_SHIFT) - 1:
            return None
        info = SyllableInfo(id=sid, bpmf=bpmf, keys=keys, body=body, tone=tone)
        self.syllables.append(info)
        self.bpmf_to_id[bpmf] = sid
        self.keys_to_id[keys] = sid
        return sid

    def insert_entry(self, reading_bpmf_list: List[str], phrase: str, log_prob: float) -> bool:
        if not reading_bpmf_list or not phrase:
            return False
        sids: List[int] = []
        for s in reading_bpmf_list:
            sid = self._intern_syllable(s)
            if sid is None:
                return False
            sids.append(sid)

        tmap = self.trie_map
        key = 0
        for sid in sids:
            key = (key << SID_SHIFT) | (sid + 1)
            if key not in tmap:
                tmap[key] = None

        existing = tmap[key]
        if existing is None:
            tmap[key] = (phrase, log_prob)
            self.entry_count += 1
        else:
            pairs: List[Tuple[str, float]] = []
            found = False
            for i in range(0, len(existing), 2):
                ph_i = str(existing[i])
                lp_i = float(existing[i + 1])  # type: ignore[arg-type]
                if ph_i == phrase:
                    found = True
                    pairs.append((ph_i, lp_i if lp_i >= log_prob else log_prob))
                else:
                    pairs.append((ph_i, lp_i))
            if not found:
                pairs.append((phrase, log_prob))
                self.entry_count += 1
            pairs.sort(key=lambda x: x[1], reverse=True)
            flat: List[object] = []
            for p_i, l_i in pairs:
                flat.append(p_i)
                flat.append(l_i)
            tmap[key] = tuple(flat)

        if len(sids) == 1 and len(phrase) == 1:
            k0 = self.syllables[sids[0]].keys
            cur = self.char_to_readings.get(phrase)
            if cur is None:
                self.char_to_readings[phrase] = (k0,)
            elif k0 not in cur and len(cur) < 6:
                self.char_to_readings[phrase] = cur + (k0,)
        return True

    def add_user_phrase(self, phrase: str, reading_bpmf_or_keys: str, boost_lp: float = -7.5) -> bool:
        """Add or boost a custom user phrase. Accepts space-separated Zhuyin or key chunks."""
        raw_parts = reading_bpmf_or_keys.strip().split()
        if not raw_parts:
            return False
        bpmf_parts: List[str] = []
        for part in raw_parts:
            if part in self.bpmf_to_id:
                bpmf_parts.append(part)
                continue
            if part in self.keys_to_id:
                bpmf_parts.append(self.syllables[self.keys_to_id[part]].bpmf)
                continue
            if (part + " ") in self.keys_to_id:
                bpmf_parts.append(self.syllables[self.keys_to_id[part + " "]].bpmf)
                continue
            nb = normalize_bpmf(part)
            if nb and bpmf_to_keys(nb):
                bpmf_parts.append(nb)
            else:
                return False
        return self.insert_entry(bpmf_parts, phrase, boost_lp)

    def lookup_exact(self, reading_keys_list: List[str]) -> List[Tuple[str, float]]:
        key = 0
        for k in reading_keys_list:
            sid = self.keys_to_id.get(k)
            if sid is None:
                return []
            key = (key << SID_SHIFT) | (sid + 1)
            if key not in self.trie_map:
                return []
        val = self.trie_map[key]
        if not val:
            return []
        return [(str(val[i]), float(val[i + 1])) for i in range(0, len(val), 2)]  # type: ignore[arg-type]

    def get_char_readings(self, ch: str) -> List[str]:
        """Return possible canonical key sequences for a single character."""
        seq = self.char_to_readings.get(ch)
        return list(seq) if seq else []

    @classmethod
    def load(cls, path: Path | str = DEFAULT_LEXICON_PATH) -> Lexicon:
        """Fast grouped bulk loader (lexicon.tsv.gz is already sorted by reading & desc log_prob)."""
        lex = cls()
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(
                f"找不到詞庫檔案 {p}，請先執行 python scripts/build_dict.py"
            )
        opener = gzip.open if p.suffix == ".gz" else open

        tmap = lex.trie_map
        char_map: Dict[str, List[str]] = {}
        entry_count = 0
        max_len = lex.max_phrase_len
        intern = lex._intern_syllable
        syls_tbl = lex.syllables

        cur_reading = ""
        cur_key = 0
        cur_is_single = False
        cur_flat: List[object] = []

        def _flush() -> None:
            if cur_flat:
                tmap[cur_key] = tuple(cur_flat)
                cur_flat.clear()

        with opener(p, "rt", encoding="utf-8") as f:
            for line in f:
                line = line.rstrip("\n")
                if not line:
                    continue
                parts = line.split("\t")
                if len(parts) != 3:
                    continue
                reading_str, phrase, lp_str = parts
                if reading_str != cur_reading:
                    _flush()
                    cur_reading = reading_str
                    syls = reading_str.split()
                    if not syls or len(syls) > max_len:
                        cur_key = -1
                        continue
                    key = 0
                    ok = True
                    for s in syls:
                        sid = intern(s)
                        if sid is None:
                            ok = False
                            break
                        key = (key << SID_SHIFT) | (sid + 1)
                        if key not in tmap:
                            tmap[key] = None
                    if not ok:
                        cur_key = -1
                        continue
                    cur_key = key
                    cur_is_single = len(syls) == 1
                if cur_key < 0:
                    continue
                try:
                    lp = float(lp_str)
                except ValueError:
                    continue
                cur_flat.append(phrase)
                cur_flat.append(lp)
                entry_count += 1
                if cur_is_single and len(phrase) == 1:
                    k0 = syls_tbl[cur_key - 1].keys
                    lst = char_map.get(phrase)
                    if lst is None:
                        char_map[phrase] = [k0]
                    elif k0 not in lst and len(lst) < 6:
                        lst.append(k0)

        _flush()
        lex.entry_count = entry_count
        lex.char_to_readings = {ch: tuple(v) for ch, v in char_map.items()}
        char_map.clear()
        gc.collect()
        return lex
