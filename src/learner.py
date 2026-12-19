"""Personal key-offset habit learner backed by SQLite + fast in-memory cache."""

from __future__ import annotations

import datetime as dt
import math
import os
import sqlite3
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.layout import KEY_COORDS, key_distance, split_body_tone
from src.lexicon import Lexicon

LEFT_HAND_KEYS = set("12345qwertasdfgzxcvb")
RIGHT_HAND_KEYS = set("67890-yuiophjkl;nm,./")


def _key_hand(k: str) -> str:
    if k in LEFT_HAND_KEYS:
        return "left"
    if k in RIGHT_HAND_KEYS:
        return "right"
    return ""


def default_db_path() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home())
    d = Path(appdata) / "BlindZhuyin"
    d.mkdir(parents=True, exist_ok=True)
    return d / "user_profile.db"


def _now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class HabitLearner:
    """Tracks personal blind-typing key substitutions and frequently used phrases."""

    MAX_CONFUSION_DIST = 2.35

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_schema()

        # In-memory caches for O(1) lookup during real-time decoding
        self._confusion_counts: Dict[Tuple[str, str], int] = {}
        self._phrase_counts: Dict[str, int] = {}
        self._custom_phrases: Dict[str, Tuple[str, int]] = {}  # phrase -> (reading_keys, count)
        # Explicit one-shot user choice overrides: canon_reading_keys -> (preferred_phrase, count)
        self._reading_overrides: Dict[str, Tuple[str, int]] = {}
        # Per-hand systematic 2D drift vectors: hand -> (dx, dy, total_count)
        self._hand_drift: Dict[str, Tuple[float, float, int]] = {
            "left": (0.0, 0.0, 0),
            "right": (0.0, 0.0, 0),
        }
        self._stats: Dict[str, int] = {
            "total_commits": 0,
            "total_chars": 0,
            "auto_corrected_chars": 0,
            "ai_corrections": 0,
        }
        self._last_event: Optional[Dict[str, object]] = None
        self._reload_caches()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS key_confusions (
                    pressed_key TEXT NOT NULL,
                    intended_key TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (pressed_key, intended_key)
                );
                CREATE TABLE IF NOT EXISTS user_phrases (
                    phrase TEXT NOT NULL,
                    reading_keys TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    is_custom INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (phrase, reading_keys)
                );
                CREATE TABLE IF NOT EXISTS stats (
                    key TEXT PRIMARY KEY,
                    value INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS reading_overrides (
                    reading_keys TEXT PRIMARY KEY,
                    phrase TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def _reload_caches(self) -> None:
        with self._lock:
            self._confusion_counts.clear()
            for pk, ik, cnt in self._conn.execute(
                "SELECT pressed_key, intended_key, count FROM key_confusions"
            ):
                self._confusion_counts[(pk, ik)] = int(cnt)

            self._phrase_counts.clear()
            self._custom_phrases.clear()
            for ph, rk, cnt, is_c in self._conn.execute(
                "SELECT phrase, reading_keys, count, is_custom FROM user_phrases"
            ):
                cnt = int(cnt)
                self._phrase_counts[ph] = self._phrase_counts.get(ph, 0) + cnt
                if is_c:
                    self._custom_phrases[ph] = (rk, cnt)

            for k, v in self._conn.execute("SELECT key, value FROM stats"):
                self._stats[k] = int(v)

            self._reading_overrides.clear()
            for rk, ph, cnt in self._conn.execute(
                "SELECT reading_keys, phrase, count FROM reading_overrides"
            ):
                self._reading_overrides[str(rk)] = (str(ph), int(cnt))

            self._recompute_hand_drift()

    def _recompute_hand_drift(self) -> None:
        sums = {"left": [0.0, 0.0, 0], "right": [0.0, 0.0, 0]}
        for (pk, ik), cnt in self._confusion_counts.items():
            h = _key_hand(ik)
            if not h or h != _key_hand(pk):
                continue
            p_xy = KEY_COORDS.get(pk)
            i_xy = KEY_COORDS.get(ik)
            if not p_xy or not i_xy:
                continue
            # Vector from intended -> pressed (where the user's hand drifts toward)
            sums[h][0] += (p_xy[0] - i_xy[0]) * cnt
            sums[h][1] += (p_xy[1] - i_xy[1]) * cnt
            sums[h][2] += cnt
        for h in ("left", "right"):
            sx, sy, tot = sums[h]
            if tot > 0:
                self._hand_drift[h] = (sx / tot, sy / tot, tot)
            else:
                self._hand_drift[h] = (0.0, 0.0, 0)

    def get_hand_drift(self, key: str) -> Tuple[float, float, int]:
        """Return (avg_dx, avg_dy, count) describing where the hand owning `key` drifts."""
        h = _key_hand(key)
        if not h:
            return (0.0, 0.0, 0)
        return self._hand_drift.get(h, (0.0, 0.0, 0))

    def get_hand_drift_summary(self) -> str:
        """Human-readable Traditional Chinese summary of systematic left/right-hand drift."""
        parts: List[str] = []
        for h, label in (("left", "左手"), ("right", "右手")):
            dx, dy, cnt = self._hand_drift.get(h, (0.0, 0.0, 0))
            if cnt < 4:
                continue
            dirs: List[str] = []
            if dx >= 0.25:
                dirs.append("偏右")
            elif dx <= -0.25:
                dirs.append("偏左")
            if dy >= 0.25:
                dirs.append("偏下")
            elif dy <= -0.25:
                dirs.append("偏上")
            if dirs:
                parts.append(f"{label}略{''.join(dirs)}")
        return " · ".join(parts)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get_confusion_bonus(self, pressed_key: str, intended_key: str) -> float:
        """Return bounded substitution penalty reduction for a learned personal slip."""
        if pressed_key == intended_key:
            return 0.0
        cnt = self._confusion_counts.get((pressed_key, intended_key), 0)
        if cnt <= 0:
            return 0.0
        return min(0.75, 0.25 * math.log1p(cnt))

    def get_phrase_bonus(self, phrase: str) -> float:
        """Return bounded log-prob boost for phrases the user commits often."""
        cnt = self._phrase_counts.get(phrase, 0)
        if cnt <= 0:
            return 0.0
        return min(2.4, 0.65 * math.log1p(cnt))

    def has_reading_overrides(self) -> bool:
        return bool(self._reading_overrides)

    def get_reading_override_bonus(
        self, canon_reading_keys: str, phrase: str, is_single_or_end: bool = True
    ) -> float:
        """O(1) bonus for explicit one-shot user choices on an exact reading."""
        entry = self._reading_overrides.get(canon_reading_keys)
        if entry is None or entry[0] != phrase:
            return 0.0
        if len(phrase) >= 2:
            return 4.8
        # Single-char override (e.g., modal particle) gets full strength standalone or at sentence end,
        # and gentle strength mid-word so real multi-char words like '拉麵' never break.
        return 3.5 if is_single_or_end else 0.8

    def record_key_slip(self, pressed_key: str, intended_key: str) -> None:
        """Directly record a self-corrected Backspace-and-retype neighbor slip."""
        if not pressed_key or not intended_key or pressed_key == intended_key:
            return
        if key_distance(pressed_key, intended_key) > self.MAX_CONFUSION_DIST:
            return
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO key_confusions(pressed_key, intended_key, count, updated_at) "
                "VALUES(?, ?, 1, ?) "
                "ON CONFLICT(pressed_key, intended_key) DO UPDATE SET "
                "count = count + 1, updated_at = excluded.updated_at",
                (pressed_key, intended_key, now),
            )
            self._confusion_counts[(pressed_key, intended_key)] = (
                self._confusion_counts.get((pressed_key, intended_key), 0) + 1
            )
            self._conn.execute(
                "INSERT INTO stats(key, value) VALUES('auto_corrected_chars', 1) "
                "ON CONFLICT(key) DO UPDATE SET value = value + 1"
            )
            self._stats["auto_corrected_chars"] = self._stats.get("auto_corrected_chars", 0) + 1
            self._conn.commit()
            self._recompute_hand_drift()
            self._last_event = {
                "text": "退格重打修正",
                "corrections": 1,
                "diff_pairs": [(pressed_key, intended_key)],
                "used_ai": False,
                "time": now,
            }

    def record_ai_correction(self) -> None:
        with self._lock:
            self._stats["ai_corrections"] = self._stats.get("ai_corrections", 0) + 1
            if self._last_event is not None:
                self._last_event["used_ai"] = True
            self._conn.execute(
                "INSERT INTO stats(key, value) VALUES(?, 1) "
                "ON CONFLICT(key) DO UPDATE SET value = value + 1",
                ("ai_corrections",),
            )
            self._conn.commit()

    def get_last_learning_event(self) -> Optional[Dict[str, object]]:
        with self._lock:
            if self._last_event is None:
                return None
            return dict(self._last_event)

    def get_learned_pair_count(self) -> int:
        with self._lock:
            return len(self._confusion_counts)

    def record_commit(
        self,
        raw_syllable_keys: List[str],
        committed_text: str,
        lexicon: Lexicon,
        aligned_syllable_keys: Optional[List[str]] = None,
        was_non_top_choice: bool = False,
        rejected_top_text: str = "",
    ) -> int:
        """Align committed text back to raw typed keys and update personal habit DB.

        Returns the number of character-level key corrections recorded.
        """
        if not committed_text:
            return 0

        now = _now_iso()
        target_keys_seq: Optional[List[str]] = None

        if aligned_syllable_keys and len(aligned_syllable_keys) == len(raw_syllable_keys):
            target_keys_seq = aligned_syllable_keys
        elif len(raw_syllable_keys) == len(committed_text):
            # Try to find the best matching canonical reading per character
            chosen: List[str] = []
            for raw_k, ch in zip(raw_syllable_keys, committed_text):
                options = lexicon.get_char_readings(ch)
                if not options:
                    target_keys_seq = None
                    break
                best_opt = min(options, key=lambda opt: self._chunk_pair_cost(raw_k, opt))
                chosen.append(best_opt)
            else:
                target_keys_seq = chosen

        corrections = 0
        diff_pairs: List[Tuple[str, str]] = []
        if target_keys_seq and len(target_keys_seq) == len(raw_syllable_keys):
            for raw_k, tgt_k in zip(raw_syllable_keys, target_keys_seq):
                pairs = self._extract_substitutions(raw_k, tgt_k)
                if pairs:
                    corrections += 1
                    diff_pairs.extend(pairs)

        reading_joined = " ".join(target_keys_seq) if target_keys_seq else " ".join(raw_syllable_keys)

        with self._lock:
            cur = self._conn.cursor()
            for pk, ik in diff_pairs:
                cur.execute(
                    "INSERT INTO key_confusions(pressed_key, intended_key, count, updated_at) "
                    "VALUES(?, ?, 1, ?) "
                    "ON CONFLICT(pressed_key, intended_key) DO UPDATE SET "
                    "count = count + 1, updated_at = excluded.updated_at",
                    (pk, ik, now),
                )
                self._confusion_counts[(pk, ik)] = self._confusion_counts.get((pk, ik), 0) + 1

            if len(committed_text) <= 6 and reading_joined:
                inc = 3 if was_non_top_choice else 1
                cur.execute(
                    "INSERT INTO user_phrases(phrase, reading_keys, count, is_custom, updated_at) "
                    "VALUES(?, ?, ?, 0, ?) "
                    "ON CONFLICT(phrase, reading_keys) DO UPDATE SET "
                    "count = count + excluded.count, updated_at = excluded.updated_at",
                    (committed_text, reading_joined, inc, now),
                )
                self._phrase_counts[committed_text] = self._phrase_counts.get(committed_text, 0) + inc

            # One-shot explicit override memory: remember picked phrase/particle immediately!
            learned_override = ""
            if was_non_top_choice and target_keys_seq and reading_joined and 1 <= len(committed_text) <= 6:
                cur.execute(
                    "INSERT INTO reading_overrides(reading_keys, phrase, count, updated_at) "
                    "VALUES(?, ?, 1, ?) "
                    "ON CONFLICT(reading_keys) DO UPDATE SET "
                    "phrase = excluded.phrase, "
                    "count = CASE WHEN phrase = excluded.phrase THEN count + 1 ELSE 1 END, "
                    "updated_at = excluded.updated_at",
                    (reading_joined, committed_text, now),
                )
                prev_ov = self._reading_overrides.get(reading_joined)
                new_cnt = (prev_ov[1] + 1) if (prev_ov and prev_ov[0] == committed_text) else 1
                self._reading_overrides[reading_joined] = (committed_text, new_cnt)
                learned_override = committed_text

                # Propagate single-char slot diffs (e.g., picking '好啦' over '好拉' also teaches x8 -> '啦')
                if (
                    rejected_top_text
                    and len(rejected_top_text) == len(committed_text) == len(target_keys_seq)
                ):
                    for idx_c in range(len(committed_text)):
                        c_new = committed_text[idx_c]
                        c_old = rejected_top_text[idx_c]
                        if c_new != c_old:
                            slot_k = target_keys_seq[idx_c]
                            cur.execute(
                                "INSERT INTO reading_overrides(reading_keys, phrase, count, updated_at) "
                                "VALUES(?, ?, 1, ?) "
                                "ON CONFLICT(reading_keys) DO UPDATE SET "
                                "phrase = excluded.phrase, "
                                "count = CASE WHEN phrase = excluded.phrase THEN count + 1 ELSE 1 END, "
                                "updated_at = excluded.updated_at",
                                (slot_k, c_new, now),
                            )
                            prev_s = self._reading_overrides.get(slot_k)
                            new_sc = (prev_s[1] + 1) if (prev_s and prev_s[0] == c_new) else 1
                            self._reading_overrides[slot_k] = (c_new, new_sc)

            for sk, delta in (
                ("total_commits", 1),
                ("total_chars", len(committed_text)),
                ("auto_corrected_chars", corrections),
            ):
                cur.execute(
                    "INSERT INTO stats(key, value) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = value + excluded.value",
                    (sk, delta),
                )
                self._stats[sk] = self._stats.get(sk, 0) + delta

            self._conn.commit()
            if diff_pairs:
                self._recompute_hand_drift()
            self._last_event = {
                "text": committed_text,
                "corrections": corrections,
                "diff_pairs": list(diff_pairs),
                "learned_override": learned_override,
                "used_ai": False,
                "time": now,
            }

        return corrections

    def _chunk_pair_cost(self, raw_k: str, tgt_k: str) -> float:
        rb, rt = split_body_tone(raw_k)
        tb, tt = split_body_tone(tgt_k)
        if len(rb) != len(tb):
            return 5.0 + abs(len(rb) - len(tb))
        cost = sum(key_distance(a, b) for a, b in zip(rb, tb))
        if rt and tt and rt != tt:
            cost += 0.5 * key_distance(rt, tt)
        return cost

    def _extract_substitutions(self, raw_k: str, tgt_k: str) -> List[Tuple[str, str]]:
        """Extract single-key neighbor substitutions between raw typed keys and canonical target."""
        rb, rt = split_body_tone(raw_k)
        tb, tt = split_body_tone(tgt_k)
        pairs: List[Tuple[str, str]] = []

        if len(rb) == len(tb):
            # Try best permutation match to handle Zhuyin out-of-order typing
            import itertools

            best_cost = float("inf")
            best_map: List[Tuple[str, str]] = []
            for perm in itertools.permutations(rb):
                c = 0.0
                valid = True
                cur_pairs: List[Tuple[str, str]] = []
                for pk, ik in zip(perm, tb):
                    if pk == ik:
                        continue
                    d = key_distance(pk, ik)
                    if d > self.MAX_CONFUSION_DIST:
                        valid = False
                        break
                    c += d * d
                    cur_pairs.append((pk, ik))
                if valid and c < best_cost:
                    best_cost = c
                    best_map = cur_pairs
            pairs.extend(best_map)

        # Tone key substitution (exclude space unless explicitly confused with 3/4/6/7? Skip space for clarity)
        if rt and tt and rt != tt and rt != " " and tt != " ":
            if key_distance(rt, tt) <= self.MAX_CONFUSION_DIST:
                pairs.append((rt, tt))

        return pairs

    def add_custom_phrase(self, phrase: str, reading_keys: str, lexicon: Optional[Lexicon] = None) -> bool:
        phrase = phrase.strip()
        reading_keys = reading_keys.strip()
        if not phrase or not reading_keys:
            return False
        if lexicon is not None:
            ok = lexicon.add_user_phrase(phrase, reading_keys, boost_lp=-6.5)
            if not ok:
                return False
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO user_phrases(phrase, reading_keys, count, is_custom, updated_at) "
                "VALUES(?, ?, 5, 1, ?) "
                "ON CONFLICT(phrase, reading_keys) DO UPDATE SET "
                "is_custom = 1, count = MAX(count, 5), updated_at = excluded.updated_at",
                (phrase, reading_keys, now),
            )
            self._conn.commit()
            self._custom_phrases[phrase] = (reading_keys, max(5, self._phrase_counts.get(phrase, 0)))
            self._phrase_counts[phrase] = max(5, self._phrase_counts.get(phrase, 0))
        return True

    def delete_custom_phrase(self, phrase: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM user_phrases WHERE phrase = ? AND is_custom = 1", (phrase,))
            self._conn.commit()
            self._custom_phrases.pop(phrase, None)

    def get_custom_phrases(self) -> List[Tuple[str, str, int]]:
        with self._lock:
            return [(ph, rk, cnt) for ph, (rk, cnt) in sorted(self._custom_phrases.items())]

    def apply_custom_phrases_to_lexicon(self, lexicon: Lexicon) -> int:
        count = 0
        for ph, rk, _ in self.get_custom_phrases():
            if lexicon.add_user_phrase(ph, rk, boost_lp=-6.5):
                count += 1
        return count

    def get_top_confusions(self, limit: int = 15) -> List[Tuple[str, str, int]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT pressed_key, intended_key, count FROM key_confusions "
                "ORDER BY count DESC, updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [(r[0], r[1], int(r[2])) for r in rows]

    def get_summary_stats(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._stats)

    def reset_learning(self) -> None:
        """Clear learned key confusions, non-custom phrase frequencies, and stats."""
        with self._lock:
            self._conn.executescript(
                """
                DELETE FROM key_confusions;
                DELETE FROM user_phrases WHERE is_custom = 0;
                DELETE FROM reading_overrides;
                DELETE FROM stats;
                """
            )
            self._conn.commit()
            self._last_event = None
            self._reload_caches()
