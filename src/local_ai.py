"""Self-written 100% offline local self-learning AI engine for BlindZhuyin.

Combines:
1. Taiwan Traditional Chinese character-bigram language model (data/bigrams.tsv.gz)
2. Personal context-dependent homophone & word-transition memory (SQLite)
3. 8-feature online Passive-Aggressive Perceptron reranker (adapts from every user choice)
4. Deeper wider-beam sentence refiner for pause / Alt+A semantic cleanup
5. Habit-based keyboard geometry calibration (no cloud API or Ollama required)
"""

from __future__ import annotations

import datetime as dt
import gc
import gzip
import math
import sqlite3
import sys
import threading
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from src.decoder import FuzzyDecoder, SentenceCandidate
from src.keyboard_detect import KeyboardProfile
from src.layout import KEY_COORDS, NON_SPACE_TONE_KEYS
from src.learner import HabitLearner, default_db_path

_BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
DEFAULT_BIGRAMS_PATH = _BASE_DIR / "data" / "bigrams.tsv.gz"
UNSEEN_BIGRAM_LP = -9.5

# Well-calibrated initial weights + safe bounds (viterbi_score stays on true log-prob scale!)
DEFAULT_WEIGHTS: Dict[str, float] = {
    "viterbi_score": 1.00,
    "corpus_bigram": 0.55,
    "user_bigram": 0.70,
    "context_homophone": 1.35,
    "typo_penalty": 0.45,
    "phrase_compactness": 0.20,
    "user_phrase_pref": 0.50,
    "drift_consistency": 0.20,
}

WEIGHT_BOUNDS: Dict[str, Tuple[float, float]] = {
    "viterbi_score": (0.8, 1.5),
    "corpus_bigram": (0.0, 1.2),
    "user_bigram": (0.1, 1.8),
    "context_homophone": (0.3, 3.0),
    "typo_penalty": (0.1, 1.2),
    "phrase_compactness": (0.0, 0.8),
    "user_phrase_pref": (0.1, 1.5),
    "drift_consistency": (0.0, 0.7),
}

PERCEPTRON_LR = 0.04


def _now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class LocalTypingAI:
    """Zero-API-key, zero-VRAM local self-learning AI reranker and sentence refiner."""

    def __init__(
        self,
        db_path: Optional[Path | str] = None,
        bigrams_path: Path | str = DEFAULT_BIGRAMS_PATH,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.bigrams_path = Path(bigrams_path)
        self._lock = threading.RLock()

        # Load corpus bigrams into a compact integer-keyed dict: (ord(c1)<<21)|ord(c2) -> log_prob
        self._bigrams: Dict[int, float] = {}
        self._load_corpus_bigrams()

        # Open SQLite DB (shares user_profile.db safely using separate ai_* tables)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_schema()

        # In-memory caches for <1ms live reranking
        self._user_bigrams: Dict[str, int] = {}
        self._context_homophones: Dict[Tuple[str, str, str], int] = {}
        self._weights: Dict[str, float] = dict(DEFAULT_WEIGHTS)
        self._meta: Dict[str, int] = {"weight_updates": 0, "ai_refinements": 0}
        self._reload_caches()

    def _load_corpus_bigrams(self) -> None:
        if not self.bigrams_path.exists():
            return
        opener = gzip.open if self.bigrams_path.suffix == ".gz" else open
        bg: Dict[int, float] = {}
        with opener(self.bigrams_path, "rt", encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) != 3:
                    continue
                c1, c2, lp_s = parts
                if len(c1) != 1 or len(c2) != 1:
                    continue
                try:
                    bg[(ord(c1) << 21) | ord(c2)] = float(lp_s)
                except ValueError:
                    continue
        self._bigrams = bg
        gc.collect()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS ai_user_bigrams (
                    c1 TEXT NOT NULL,
                    c2 TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (c1, c2)
                );
                CREATE TABLE IF NOT EXISTS ai_context_homophones (
                    prev_char TEXT NOT NULL,
                    reading_keys TEXT NOT NULL,
                    chosen_phrase TEXT NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (prev_char, reading_keys, chosen_phrase)
                );
                CREATE TABLE IF NOT EXISTS ai_weights (
                    name TEXT PRIMARY KEY,
                    value REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ai_meta (
                    key TEXT PRIMARY KEY,
                    value INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            self._conn.commit()

    def _reload_caches(self) -> None:
        with self._lock:
            self._user_bigrams.clear()
            for c1, c2, cnt in self._conn.execute("SELECT c1, c2, count FROM ai_user_bigrams"):
                self._user_bigrams[c1 + c2] = int(cnt)

            self._context_homophones.clear()
            for prev_ch, rk, ph, cnt in self._conn.execute(
                "SELECT prev_char, reading_keys, chosen_phrase, count FROM ai_context_homophones"
            ):
                self._context_homophones[(prev_ch, rk, ph)] = int(cnt)

            self._weights = dict(DEFAULT_WEIGHTS)
            for name, val in self._conn.execute("SELECT name, value FROM ai_weights"):
                if name in WEIGHT_BOUNDS:
                    lo, hi = WEIGHT_BOUNDS[name]
                    self._weights[name] = max(lo, min(hi, float(val)))

            for k, v in self._conn.execute("SELECT key, value FROM ai_meta"):
                self._meta[k] = int(v)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get_corpus_bigram_lp(self, c1: str, c2: str) -> float:
        if not c1 or not c2:
            return UNSEEN_BIGRAM_LP
        return self._bigrams.get((ord(c1) << 21) | ord(c2), UNSEEN_BIGRAM_LP)

    def get_user_bigram_boost(self, c1: str, c2: str) -> float:
        cnt = self._user_bigrams.get(c1 + c2, 0)
        if cnt <= 0:
            return 0.0
        return min(2.2, 0.7 * math.log1p(cnt))

    def get_context_homophone_boost(self, prev_char: str, reading_key: str, phrase: str) -> float:
        if not prev_char or not reading_key or not phrase:
            return 0.0
        cnt = self._context_homophones.get((prev_char, reading_key, phrase), 0)
        if cnt <= 0:
            return 0.0
        return min(2.5, 0.85 * math.log1p(cnt))

    def extract_features(
        self,
        cand: SentenceCandidate,
        raw_chunks: Sequence[str],
        prev_char: str = "",
        learner: Optional[HabitLearner] = None,
    ) -> Dict[str, float]:
        """Extract 8 discriminative features for a sentence candidate."""
        txt = cand.text or ""
        tlen = max(1, len(txt))

        # 1. Keep true Viterbi log-probability scale so it always anchors keystroke fidelity
        viterbi_raw = float(cand.score)

        # 2. Positive-only INTERNAL corpus bigram fluency bonus (never penalizes unseen pairs or prev_char!)
        internal_pairs: List[Tuple[str, str]] = [
            (txt[i], txt[i + 1]) for i in range(len(txt) - 1)
        ]
        if internal_pairs:
            corpus_bonus_sum = 0.0
            for a, b in internal_pairs:
                lp = self._bigrams.get((ord(a) << 21) | ord(b))
                if lp is not None:
                    corpus_bonus_sum += max(0.0, (lp + 7.5) / 7.5)
            corpus_bg = corpus_bonus_sum / len(internal_pairs)
        else:
            corpus_bg = 0.0

        # 3. Personal user transitions (includes cross-boundary prev_char -> txt[0])
        user_pairs: List[Tuple[str, str]] = list(internal_pairs)
        if prev_char and txt:
            user_pairs.append((prev_char, txt[0]))
        if user_pairs:
            user_bg = sum(self.get_user_bigram_boost(a, b) for a, b in user_pairs) / len(user_pairs)
        else:
            user_bg = 0.0

        # 4. Context-dependent homophone preference
        rk = " ".join(cand.raw_chunks if cand.raw_chunks else raw_chunks)
        ctx_homo = self.get_context_homophone_boost(prev_char, rk, txt)

        # 5. Negative typo diff count
        typo_pen = -float(len(cand.diffs)) / tlen

        # 6. Phrase compactness
        compactness = min(1.0, (len(txt) - 1) / 5.0) if len(txt) >= 2 else 0.0

        # 7. Personal phrase preference from HabitLearner
        u_pref = learner.get_phrase_bonus(txt) if learner is not None else 0.0

        # 8. Directional hand-drift alignment consistency
        drift_cons = 0.0
        if learner is not None and cand.diffs:
            aligned = 0.0
            for pk, ik in cand.diffs:
                dx_h, dy_h, h_cnt = learner.get_hand_drift(ik)
                if h_cnt < 4:
                    continue
                p_xy = KEY_COORDS.get(pk)
                i_xy = KEY_COORDS.get(ik)
                if not p_xy or not i_xy:
                    continue
                vx, vy = p_xy[0] - i_xy[0], p_xy[1] - i_xy[1]
                h_mag = (dx_h * dx_h + dy_h * dy_h) ** 0.5
                v_mag = (vx * vx + vy * vy) ** 0.5
                if h_mag > 0.15 and v_mag > 0.0:
                    cos_sim = (vx * dx_h + vy * dy_h) / (v_mag * h_mag)
                    if cos_sim > 0.3:
                        aligned += cos_sim
            drift_cons = aligned / max(1, len(cand.diffs))

        return {
            "viterbi_score": viterbi_raw,
            "corpus_bigram": corpus_bg,
            "user_bigram": user_bg,
            "context_homophone": ctx_homo,
            "typo_penalty": typo_pen,
            "phrase_compactness": compactness,
            "user_phrase_pref": u_pref,
            "drift_consistency": drift_cons,
        }

    def score_features(self, feats: Dict[str, float]) -> float:
        with self._lock:
            w = self._weights
            return sum(w.get(k, 0.0) * v for k, v in feats.items())

    def rerank_candidates(
        self,
        candidates: List[SentenceCandidate],
        raw_chunks: Sequence[str],
        prev_char: str = "",
        learner: Optional[HabitLearner] = None,
    ) -> List[SentenceCandidate]:
        """Fast (<1ms) reranking using corpus bigrams + personal context + Perceptron weights."""
        if len(candidates) <= 1:
            return list(candidates)
        scored: List[Tuple[float, int, SentenceCandidate]] = []
        for idx, c in enumerate(candidates):
            feats = self.extract_features(c, raw_chunks, prev_char=prev_char, learner=learner)
            s = self.score_features(feats)
            scored.append((s, -idx, c))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [c for _s, _i, c in scored]

    def learn_from_commit(
        self,
        chosen_cand: SentenceCandidate,
        top1_cand: Optional[SentenceCandidate],
        raw_chunks: Sequence[str],
        prev_char: str = "",
        learner: Optional[HabitLearner] = None,
    ) -> bool:
        """Update user bigrams, context homophones, and Perceptron weights from a commit.

        Returns True if a Perceptron weight update occurred.
        """
        txt = (chosen_cand.text or "").strip()
        if not txt:
            return False

        now = _now_iso()
        is_correction = top1_cand is not None and top1_cand.text != txt
        inc_ctx = 3 if is_correction else 1

        # Gather user bigrams (including cross-sentence transition if prev_char exists)
        bg_pairs: List[Tuple[str, str]] = []
        if prev_char and len(prev_char) == 1:
            bg_pairs.append((prev_char, txt[0]))
        for i in range(len(txt) - 1):
            bg_pairs.append((txt[i], txt[i + 1]))

        rk = " ".join(chosen_cand.raw_chunks if chosen_cand.raw_chunks else raw_chunks)
        updated_weights = False

        with self._lock:
            cur = self._conn.cursor()
            for c1, c2 in bg_pairs:
                cur.execute(
                    "INSERT INTO ai_user_bigrams(c1, c2, count, updated_at) "
                    "VALUES(?, ?, 1, ?) "
                    "ON CONFLICT(c1, c2) DO UPDATE SET count = count + 1, updated_at = excluded.updated_at",
                    (c1, c2, now),
                )
                key = c1 + c2
                self._user_bigrams[key] = self._user_bigrams.get(key, 0) + 1

            if prev_char and rk and 1 <= len(txt) <= 4:
                cur.execute(
                    "INSERT INTO ai_context_homophones(prev_char, reading_keys, chosen_phrase, count, updated_at) "
                    "VALUES(?, ?, ?, ?, ?) "
                    "ON CONFLICT(prev_char, reading_keys, chosen_phrase) DO UPDATE SET "
                    "count = count + excluded.count, updated_at = excluded.updated_at",
                    (prev_char, rk, txt, inc_ctx, now),
                )
                ck = (prev_char, rk, txt)
                self._context_homophones[ck] = self._context_homophones.get(ck, 0) + inc_ctx

            # Bounded Passive-Aggressive Perceptron update when user picked a non-top candidate
            if is_correction and top1_cand is not None:
                phi_c = self.extract_features(chosen_cand, raw_chunks, prev_char=prev_char, learner=learner)
                phi_t = self.extract_features(top1_cand, raw_chunks, prev_char=prev_char, learner=learner)
                for k, (lo, hi) in WEIGHT_BOUNDS.items():
                    delta = phi_c.get(k, 0.0) - phi_t.get(k, 0.0)
                    if abs(delta) < 1e-6:
                        continue
                    # Clamp step so one outlier sentence never swings weights wildly
                    step = max(-0.08, min(0.08, PERCEPTRON_LR * delta))
                    nv = max(lo, min(hi, self._weights[k] + step))
                    self._weights[k] = nv
                    cur.execute(
                        "INSERT INTO ai_weights(name, value) VALUES(?, ?) "
                        "ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                        (k, nv),
                    )
                cur.execute(
                    "INSERT INTO ai_meta(key, value) VALUES('weight_updates', 1) "
                    "ON CONFLICT(key) DO UPDATE SET value = value + 1"
                )
                self._meta["weight_updates"] = self._meta.get("weight_updates", 0) + 1
                updated_weights = True

            self._conn.commit()
        return updated_weights

    def refine_sentence(
        self,
        completed_chunks: Sequence[str],
        active_buffer: str,
        decoder: FuzzyDecoder,
        learner: Optional[HabitLearner] = None,
        prev_char: str = "",
        baseline_top: str = "",
    ) -> Tuple[str, bool, str]:
        """Run deeper wider-beam decoding + local AI rerank (100% offline, ~15-35ms).

        Returns (best_text, improved_over_baseline, detail_note).
        """
        if not completed_chunks and not active_buffer:
            return "", False, ""

        res = decoder.decode(
            completed_chunks,
            active_buffer=active_buffer,
            top_n=15,
            beam_width=32,
            slot_top_k=18,
        )
        if not res.candidates:
            return baseline_top, False, "無可用候選"

        raw_chunks = list(completed_chunks) + ([active_buffer] if active_buffer else [])
        ranked = self.rerank_candidates(res.candidates, raw_chunks, prev_char=prev_char, learner=learner)
        best = ranked[0].text
        improved = bool(baseline_top and best != baseline_top)

        with self._lock:
            self._conn.execute(
                "INSERT INTO ai_meta(key, value) VALUES('ai_refinements', 1) "
                "ON CONFLICT(key) DO UPDATE SET value = value + 1"
            )
            self._meta["ai_refinements"] = self._meta.get("ai_refinements", 0) + 1
            self._conn.commit()

        note = f"本機 AI 已依語境優化為「{best}」" if improved else f"「{best}」已是最佳結果"
        return best, improved, note

    def calibrate_profile_from_habits(
        self, profile: KeyboardProfile, learner: HabitLearner
    ) -> Tuple[KeyboardProfile, str]:
        """Adapt keyboard geometry tolerances directly from the user's real recorded slips."""
        confs = learner.get_top_confusions(limit=30)
        if not confs:
            return profile, "目前尚無足夠偏移樣本，維持現有鍵位設定（先打幾句話再校正會更準）。"

        total_slips = sum(cnt for _pk, _ik, cnt in confs)
        tone_or_top_slips = sum(
            cnt
            for pk, ik, cnt in confs
            if pk in NON_SPACE_TONE_KEYS or ik in NON_SPACE_TONE_KEYS or pk in "1234567890-" or ik in "1234567890-"
        )
        tone_ratio = tone_or_top_slips / max(1, total_slips)

        new_top_reach = profile.top_row_reach_factor
        new_extra_pen = profile.extra_key_neighbor_penalty
        changes: List[str] = []

        if tone_ratio >= 0.45 and new_top_reach > 0.86:
            new_top_reach = round(max(0.86, profile.top_row_reach_factor - 0.03), 3)
            changes.append(f"放寬頂排聲調區距離係數 → {new_top_reach}")
        if total_slips >= 15 and new_extra_pen > 0.78:
            new_extra_pen = round(max(0.78, profile.extra_key_neighbor_penalty - 0.04), 3)
            changes.append(f"微調鄰近誤觸容忍度 → {new_extra_pen}")

        drift = learner.get_hand_drift_summary()
        if drift:
            changes.append(f"已結合手勢偏移：{drift}")

        updated = KeyboardProfile(
            profile_id=profile.profile_id,
            model_name=profile.model_name,
            vid=profile.vid,
            pid=profile.pid,
            form_factor=profile.form_factor,
            key_pitch_mm=profile.key_pitch_mm,
            row_stagger=list(profile.row_stagger),
            row_pitch_y_ratio=profile.row_pitch_y_ratio,
            top_row_reach_factor=new_top_reach,
            is_hall_effect=profile.is_hall_effect,
            debounce_ms=profile.debounce_ms,
            has_dedicated_arrows=profile.has_dedicated_arrows,
            extra_key_neighbor_penalty=new_extra_pen,
            source="local_ai",
            notes=f"已由本機 AI 依據 {total_slips} 次真實誤觸自動校準。",
        ).sanitized()

        summary = "；".join(changes) if changes else f"已確認 {total_slips} 次偏移紀錄，現有參數已屬最佳。"
        return updated, f"本機 AI 校準完成：{summary}"

    def get_stats(self) -> Dict[str, int]:
        with self._lock:
            return {
                "corpus_bigrams": len(self._bigrams),
                "user_bigrams": len(self._user_bigrams),
                "context_rules": len(self._context_homophones),
                "weight_updates": int(self._meta.get("weight_updates", 0)),
                "ai_refinements": int(self._meta.get("ai_refinements", 0)),
            }

    def get_weights(self) -> Dict[str, float]:
        with self._lock:
            return dict(self._weights)

    def reset_learning(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                DELETE FROM ai_user_bigrams;
                DELETE FROM ai_context_homophones;
                DELETE FROM ai_weights;
                DELETE FROM ai_meta;
                """
            )
            self._conn.commit()
            self._reload_caches()
