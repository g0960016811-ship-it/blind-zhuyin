"""Three-stage Fuzzy Zhuyin Decoder with keyboard-distance model and N-best Viterbi."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from src.layout import (
    KEY_COORDS,
    KEY_DISTANCE,
    NON_SPACE_TONE_KEYS,
    TONE_KEYS,
    canonical_order_keys,
    key_distance,
    keys_to_bpmf_display,
    split_body_tone,
)
from src.learner import HabitLearner
from src.lexicon import Lexicon, SID_SHIFT, SyllableInfo

_MISSING = object()

# Tuning parameters for blind-typing balance (exact vs neighbor-key recovery)
MAX_SUB_DIST = 2.35
SUB_COEFF = 1.35
MIN_TYPO_COST = 0.42  # Exact phonetic keys always retain a clean margin over substitutions
MIN_TONE_TYPO_COST = 0.35  # Exact tones always retain a clean margin over tone slips
TRANSPOSITION_PENALTY = 0.12
EXTRA_KEY_NEIGHBOR_PENALTY = 1.05
EXTRA_KEY_GENERAL_PENALTY = 1.65
MISSING_KEY_PENALTY = 1.85
TONE_SUB_COEFF = 0.85
TONE_MISSING_OR_SPACE_PENALTY = 1.15
ACTIVE_PREFIX_MISSING_PENALTY = 0.05

# Sentence-level Viterbi scoring
KEY_WEIGHT = 3.1
MULTI_CHAR_BONUS_PER_LINK = 1.65
MERGED_SPLIT_PENALTY = 1.25


@dataclass
class SyllableCandidate:
    sid: int
    typo_cost: float
    is_exact: bool
    diffs: Tuple[Tuple[str, str], ...] = ()  # (pressed_key, intended_key)
    raw_chunk: str = ""


@dataclass
class SentenceCandidate:
    text: str
    score: float
    syllable_ids: Tuple[int, ...] = ()
    raw_chunks: Tuple[str, ...] = ()
    diffs: Tuple[Tuple[str, str], ...] = ()
    source: str = "offline"  # "offline" or "ai"


@dataclass
class DecodeResult:
    candidates: List[SentenceCandidate] = field(default_factory=list)
    raw_bpmf_preview: str = ""
    raw_keys_joined: str = ""
    correction_hints: List[Tuple[str, str]] = field(default_factory=list)
    used_split: bool = False


class FuzzyDecoder:
    """Fast real-time fuzzy DaChen Zhuyin decoder backed by Lexicon + HabitLearner."""

    def __init__(self, lexicon: Lexicon, learner: Optional[HabitLearner] = None) -> None:
        self.lexicon = lexicon
        self.learner = learner
        self.extra_key_neighbor_penalty: float = EXTRA_KEY_NEIGHBOR_PENALTY
        # Pre-group canonical syllables by body string for fast scoring (~700 unique bodies vs 1416)
        self._by_body: Dict[str, List[SyllableInfo]] = {}
        self._bodies_by_len: Dict[int, List[str]] = {1: [], 2: [], 3: []}
        for info in lexicon.syllables:
            b = info.body
            lst = self._by_body.get(b)
            if lst is None:
                lst = []
                self._by_body[b] = lst
                self._bodies_by_len.setdefault(len(b), []).append(b)
            lst.append(info)

        # Precompute permutations for body lengths 1..3
        self._perms_cache: Dict[str, List[Tuple[str, bool]]] = {}

    def apply_profile(self, profile) -> None:
        """Update scoring tolerances from an active KeyboardProfile."""
        if profile is None:
            self.extra_key_neighbor_penalty = EXTRA_KEY_NEIGHBOR_PENALTY
            return
        self.extra_key_neighbor_penalty = float(
            getattr(profile, "extra_key_neighbor_penalty", EXTRA_KEY_NEIGHBOR_PENALTY)
        )

    def _get_perms(self, body: str) -> List[Tuple[str, bool]]:
        cached = self._perms_cache.get(body)
        if cached is not None:
            return cached
        canon = canonical_order_keys(body)
        seen = set()
        out: List[Tuple[str, bool]] = []
        for p in itertools.permutations(body):
            s = "".join(p)
            if s in seen:
                continue
            seen.add(s)
            out.append((s, s != canon))
        self._perms_cache[body] = out
        return out

    def _sub_cost(self, pressed: str, intended: str) -> float:
        if pressed == intended:
            return 0.0
        d = KEY_DISTANCE.get((pressed, intended), 10.0)
        if d > MAX_SUB_DIST:
            return 999.0
        bonus = self.learner.get_confusion_bonus(pressed, intended) if self.learner else 0.0
        # Directional hand-drift alignment bonus (generalizes learned slips across the same hand!)
        if self.learner is not None:
            dx_h, dy_h, h_cnt = self.learner.get_hand_drift(intended)
            if h_cnt >= 4:
                p_xy = KEY_COORDS.get(pressed)
                i_xy = KEY_COORDS.get(intended)
                if p_xy and i_xy:
                    vx = p_xy[0] - i_xy[0]
                    vy = p_xy[1] - i_xy[1]
                    h_mag = (dx_h * dx_h + dy_h * dy_h) ** 0.5
                    v_mag = (vx * vx + vy * vy) ** 0.5
                    if h_mag > 0.15 and v_mag > 0.0:
                        cos_sim = (vx * dx_h + vy * dy_h) / (v_mag * h_mag)
                        if cos_sim > 0.4:
                            bonus += min(0.22, 0.22 * cos_sim * min(1.0, h_mag))
        # Keep a clean positive floor so exact keys stay preferred over frequent typos
        return max(MIN_TYPO_COST, SUB_COEFF * (d * d) - bonus)

    def _tone_cost(self, typed_tone: str, target_tone: str) -> Tuple[float, Optional[Tuple[str, str]]]:
        if typed_tone == "":
            # Unfinished active buffer accepts any tone cleanly
            return 0.0, None
        if typed_tone == target_tone:
            return 0.0, None
        if typed_tone == " " or target_tone == " ":
            return TONE_MISSING_OR_SPACE_PENALTY, None
        d = KEY_DISTANCE.get((typed_tone, target_tone), 10.0)
        bonus = self.learner.get_confusion_bonus(typed_tone, target_tone) if self.learner else 0.0
        cost = max(MIN_TONE_TYPO_COST, TONE_SUB_COEFF * d - 0.5 * bonus)
        return cost, (typed_tone, target_tone)

    def _match_same_len(
        self, perms: List[Tuple[str, bool]], target: str, max_cost: float
    ) -> Tuple[float, Tuple[Tuple[str, str], ...]]:
        best = max_cost
        best_diffs: Tuple[Tuple[str, str], ...] = ()
        n = len(target)
        for p, is_transposed in perms:
            cost = TRANSPOSITION_PENALTY if is_transposed else 0.0
            if cost >= best:
                continue
            diffs: List[Tuple[str, str]] = []
            ok = True
            for i in range(n):
                pk = p[i]
                tk = target[i]
                if pk != tk:
                    sc = self._sub_cost(pk, tk)
                    if sc >= 900.0:
                        ok = False
                        break
                    cost += sc
                    if cost >= best:
                        ok = False
                        break
                    diffs.append((pk, tk))
            if ok and cost < best:
                best = cost
                best_diffs = tuple(diffs)
        return best, best_diffs

    def _match_prefix(
        self, perms: List[Tuple[str, bool]], target: str, max_cost: float
    ) -> Tuple[float, Tuple[Tuple[str, str], ...]]:
        """Match a shorter active typed_body as a subset of target_body (in order)."""
        best = max_cost
        best_diffs: Tuple[Tuple[str, str], ...] = ()
        m = len(perms[0][0])
        # Choose m positions from target (target len <= 3, m in {1, 2})
        n = len(target)
        for idxs in itertools.combinations(range(n), m):
            sub_target = "".join(target[i] for i in idxs)
            c, d = self._match_same_len(perms, sub_target, best - ACTIVE_PREFIX_MISSING_PENALTY * (n - m))
            total = c + ACTIVE_PREFIX_MISSING_PENALTY * (n - m)
            if total < best:
                best = total
                best_diffs = d
        return best, best_diffs

    def score_syllable_candidates(
        self,
        raw_chunk: str,
        top_k: int = 12,
        is_active: bool = False,
        max_body_cost: float = 5.5,
    ) -> List[SyllableCandidate]:
        """Return top_k valid toned SyllableCandidates for a single raw key chunk."""
        if not raw_chunk:
            return []

        if is_active:
            typed_body = raw_chunk
            typed_tone = ""
        else:
            typed_body, typed_tone = split_body_tone(raw_chunk)

        if not typed_body:
            return []

        tlen = len(typed_body)
        # Fast exact-body path check? We still score neighbors so blind typos compete fairly.
        body_scores: List[Tuple[str, float, Tuple[Tuple[str, str], ...]]] = []

        if tlen <= 3:
            perms = self._get_perms(typed_body)
            # Same-length targets
            for tgt_body in self._bodies_by_len.get(tlen, ()):
                c, diffs = self._match_same_len(perms, tgt_body, max_body_cost)
                if c < max_body_cost:
                    body_scores.append((tgt_body, c, diffs))

            # Active prefix: user hasn't finished typing all symbols of the syllable yet
            if is_active:
                for tgt_len in range(tlen + 1, 4):
                    for tgt_body in self._bodies_by_len.get(tgt_len, ()):
                        c, diffs = self._match_prefix(perms, tgt_body, max_body_cost)
                        if c < max_body_cost:
                            body_scores.append((tgt_body, c, diffs))
            else:
                # Completed chunk: allow length -1 (missed a key) and +1 (accidental fat-finger)
                if tlen < 3:
                    for tgt_body in self._bodies_by_len.get(tlen + 1, ()):
                        # Try dropping each symbol from tgt_body
                        best_c = max_body_cost - MISSING_KEY_PENALTY
                        best_d: Tuple[Tuple[str, str], ...] = ()
                        if best_c > 0:
                            for drop_i in range(tlen + 1):
                                sub = tgt_body[:drop_i] + tgt_body[drop_i + 1 :]
                                c, d = self._match_same_len(perms, sub, best_c)
                                if c < best_c:
                                    best_c = c
                                    best_d = d
                            if best_c < max_body_cost - MISSING_KEY_PENALTY:
                                body_scores.append((tgt_body, best_c + MISSING_KEY_PENALTY, best_d))

                if tlen >= 2:
                    # Dropping one extra fat-finger key from typed_body
                    for drop_i in range(tlen):
                        dropped_key = typed_body[drop_i]
                        reduced = typed_body[:drop_i] + typed_body[drop_i + 1 :]
                        # Cheaper if dropped key is physically adjacent to another key in reduced
                        is_fat_finger = any(key_distance(dropped_key, rk) <= 1.25 for rk in reduced)
                        ins_pen = self.extra_key_neighbor_penalty if is_fat_finger else EXTRA_KEY_GENERAL_PENALTY
                        limit = max_body_cost - ins_pen
                        if limit <= 0:
                            continue
                        rperms = self._get_perms(reduced)
                        for tgt_body in self._bodies_by_len.get(tlen - 1, ()):
                            c, d = self._match_same_len(rperms, tgt_body, limit)
                            if c < limit:
                                body_scores.append((tgt_body, c + ins_pen, d))
        elif tlen == 4 and not is_active:
            # One extra accidental key on a 3-symbol syllable
            for drop_i in range(4):
                dropped_key = typed_body[drop_i]
                reduced = typed_body[:drop_i] + typed_body[drop_i + 1 :]
                is_fat_finger = any(key_distance(dropped_key, rk) <= 1.25 for rk in reduced)
                ins_pen = self.extra_key_neighbor_penalty if is_fat_finger else EXTRA_KEY_GENERAL_PENALTY
                limit = max_body_cost - ins_pen
                if limit <= 0:
                    continue
                rperms = self._get_perms(reduced)
                for tgt_body in self._bodies_by_len.get(3, ()):
                    c, d = self._match_same_len(rperms, tgt_body, limit)
                    if c < limit:
                        body_scores.append((tgt_body, c + ins_pen, d))
        else:
            # Very long active buffer: match last 3 chars as fallback
            if is_active and tlen > 3:
                return self.score_syllable_candidates(
                    raw_chunk[-3:], top_k=top_k, is_active=True, max_body_cost=max_body_cost
                )
            return []

        # Deduplicate best cost per target body
        best_by_body: Dict[str, Tuple[float, Tuple[Tuple[str, str], ...]]] = {}
        for tb, c, d in body_scores:
            prev = best_by_body.get(tb)
            if prev is None or c < prev[0]:
                best_by_body[tb] = (c, d)

        # Keep top bodies first to avoid scoring tons of tone variants
        sorted_bodies = sorted(best_by_body.items(), key=lambda x: x[1][0])[:24]

        candidates: List[SyllableCandidate] = []
        for tb, (b_cost, b_diffs) in sorted_bodies:
            infos = self._by_body.get(tb, ())
            for info in infos:
                t_cost, t_diff = self._tone_cost(typed_tone, info.tone)
                total = b_cost + t_cost
                diffs = b_diffs + ((t_diff,) if t_diff else ())
                is_exact = (not diffs) and (typed_tone == info.tone or is_active) and (total < 0.2)
                if is_exact and total == 0.0:
                    pass
                candidates.append(
                    SyllableCandidate(
                        sid=info.id,
                        typo_cost=total,
                        is_exact=(total == 0.0),
                        diffs=diffs,
                        raw_chunk=raw_chunk,
                    )
                )

        candidates.sort(key=lambda c: c.typo_cost)
        return candidates[:top_k]

    def _try_split_merged_chunk(self, chunk: str) -> Optional[Tuple[str, str, float]]:
        """Try splitting a long chunk (>=4 keys) where the user missed a tone key or hit a neighbor."""
        n = len(chunk)
        if n < 4 or n > 8:
            return None
        best_pair: Optional[Tuple[str, str, float]] = None
        for split_idx in (2, 3, 4):
            if split_idx >= n or (n - split_idx) < 1:
                continue
            left_raw = chunk[:split_idx]
            right_raw = chunk[split_idx:]
            # Case A: last key of left_raw was a mistyped tone key (close to 3/4/6/7)
            last_k = left_raw[-1]
            nearest_tone_d = min(key_distance(last_k, tk) for tk in NON_SPACE_TONE_KEYS)
            if nearest_tone_d <= 1.5 and len(left_raw) >= 2:
                nearest_tone = min(NON_SPACE_TONE_KEYS, key=lambda tk: key_distance(last_k, tk))
                left_fixed = left_raw[:-1] + nearest_tone
                if len(right_raw) <= 4:
                    lc = self.score_syllable_candidates(left_fixed, top_k=2, is_active=False)
                    rc = self.score_syllable_candidates(right_raw, top_k=2, is_active=(right_raw[-1] not in TONE_KEYS))
                    if lc and rc:
                        pen = lc[0].typo_cost + rc[0].typo_cost + nearest_tone_d * 0.6 + MERGED_SPLIT_PENALTY
                        if best_pair is None or pen < best_pair[2]:
                            best_pair = (left_fixed, right_raw, pen)
            # Case B: user forgot 1st-tone space entirely
            if len(left_raw) <= 3 and len(right_raw) <= 4:
                left_fixed = left_raw + " "
                lc = self.score_syllable_candidates(left_fixed, top_k=2, is_active=False)
                rc = self.score_syllable_candidates(right_raw, top_k=2, is_active=(right_raw[-1] not in TONE_KEYS))
                if lc and rc:
                    pen = lc[0].typo_cost + rc[0].typo_cost + 1.5 + MERGED_SPLIT_PENALTY
                    if best_pair is None or pen < best_pair[2]:
                        best_pair = (left_fixed, right_raw, pen)
        return best_pair

    def _expand_chunks(
        self, completed_chunks: Sequence[str], active_buffer: str
    ) -> Tuple[List[Tuple[str, bool]], bool]:
        """Build final chunk sequence, auto-splitting merged chunks if clearly better."""
        expanded: List[Tuple[str, bool]] = []
        used_split = False

        for ch in completed_chunks:
            if not ch:
                continue
            body, _ = split_body_tone(ch)
            if len(body) >= 4:
                # Check whether a single-syllable match exists cleanly
                single = self.score_syllable_candidates(ch, top_k=1, is_active=False)
                split = self._try_split_merged_chunk(ch)
                if split is not None and (not single or split[2] < single[0].typo_cost + 1.2):
                    expanded.append((split[0], False))
                    expanded.append((split[1], split[1][-1] not in TONE_KEYS))
                    used_split = True
                    continue
            expanded.append((ch, False))

        if active_buffer:
            if len(active_buffer) >= 4:
                single = self.score_syllable_candidates(active_buffer, top_k=1, is_active=True)
                split = self._try_split_merged_chunk(active_buffer)
                if split is not None and (not single or split[2] < single[0].typo_cost + 1.5):
                    expanded.append((split[0], False))
                    expanded.append((split[1], split[1][-1] not in TONE_KEYS))
                    used_split = True
                    return expanded, used_split
            expanded.append((active_buffer, True))

        return expanded, used_split

    def _viterbi_decode(
        self,
        slot_cands: List[List[SyllableCandidate]],
        raw_chunks: List[str],
        top_n: int = 7,
        beam_width: int = 16,
    ) -> List[SentenceCandidate]:
        n = len(slot_cands)
        if n == 0:
            return []

        # dp[i] = list of SentenceCandidate covering positions [0..i-1]
        dp: List[List[SentenceCandidate]] = [[] for _ in range(n + 1)]
        dp[0] = [SentenceCandidate(text="", score=0.0)]

        max_len = self.lexicon.max_phrase_len
        tmap = self.lexicon.trie_map
        missing = _MISSING

        for i in range(n):
            prefixes = dp[i]
            if not prefixes:
                continue
            # Keep only top prefixes for speed
            prefixes.sort(key=lambda c: c.score, reverse=True)
            prefixes = prefixes[:beam_width]

            # Walk the bit-packed flat prefix map from position i across positions i..min(n, i+max_len)-1
            # active_states: list of (packed_key, val, cost_sum, sids_tuple, diffs_tuple)
            active_states: List[Tuple[int, object, float, Tuple[int, ...], Tuple[Tuple[str, str], ...]]] = [
                (0, None, 0.0, (), ())
            ]

            for j in range(i, min(n, i + max_len)):
                cands_j = slot_cands[j]
                if not cands_j:
                    break
                next_states: List[Tuple[int, object, float, Tuple[int, ...], Tuple[Tuple[str, str], ...]]] = []
                # Track best state per packed prefix key to prevent blowup
                best_key_cost: Dict[int, float] = {}

                for pref_key, _pval, cost_so_far, sids_so_far, diffs_so_far in active_states:
                    shifted = pref_key << SID_SHIFT
                    for cand in cands_j:
                        nxt_key = shifted | (cand.sid + 1)
                        val = tmap.get(nxt_key, missing)
                        if val is missing:
                            continue
                        new_cost = cost_so_far + cand.typo_cost
                        prev_c = best_key_cost.get(nxt_key)
                        if prev_c is not None and new_cost >= prev_c:
                            continue
                        best_key_cost[nxt_key] = new_cost
                        next_states.append(
                            (nxt_key, val, new_cost, sids_so_far + (cand.sid,), diffs_so_far + cand.diffs)
                        )

                if not next_states:
                    break

                # Keep best states at this depth
                next_states.sort(key=lambda x: x[2])
                if len(next_states) > 48:
                    next_states = next_states[:48]

                phrase_len = j - i + 1
                multi_bonus = MULTI_CHAR_BONUS_PER_LINK * (phrase_len - 1)
                span_chunks = tuple(raw_chunks[i : j + 1])

                # Emit phrase edges into dp[j+1]
                target_dp = dp[j + 1]
                eff_beam = max(beam_width, top_n, 80) if n == 1 else max(beam_width, min(top_n, 25))
                has_ov = self.learner is not None and self.learner.has_reading_overrides()
                syl_tbl = self.lexicon.syllables
                is_single_or_end = (n == 1) or (j == n - 1)
                for _k, val, cost_sum, sids_tup, diffs_tup in next_states:
                    if not val:
                        continue
                    if n == 1:
                        per_node_cap = min(max(top_n, 80), 80) if cost_sum < 1e-6 else 6
                    else:
                        per_node_cap = 6 if phrase_len == 1 else 5
                    flat_limit = per_node_cap * 2
                    canon_keys = " ".join(syl_tbl[s].keys for s in sids_tup) if has_ov else ""
                    end_idx = min(len(val), flat_limit)  # type: ignore[arg-type]
                    for vi in range(0, end_idx, 2):
                        phrase = val[vi]  # type: ignore[index]
                        lp = val[vi + 1]  # type: ignore[index]
                        u_bonus = self.learner.get_phrase_bonus(phrase) if self.learner else 0.0
                        ov_bonus = (
                            self.learner.get_reading_override_bonus(
                                canon_keys, phrase, is_single_or_end=is_single_or_end
                            )
                            if has_ov
                            else 0.0
                        )
                        edge_score = lp + u_bonus + ov_bonus - KEY_WEIGHT * cost_sum + multi_bonus
                        for pref in prefixes[:8]:
                            target_dp.append(
                                SentenceCandidate(
                                    text=pref.text + phrase,
                                    score=pref.score + edge_score,
                                    syllable_ids=pref.syllable_ids + sids_tup,
                                    raw_chunks=pref.raw_chunks + span_chunks,
                                    diffs=pref.diffs + diffs_tup,
                                    source="offline",
                                )
                            )

                active_states = next_states

            # Prune dp[i+1]
            if dp[i + 1]:
                dp[i + 1].sort(key=lambda c: c.score, reverse=True)
                # Deduplicate identical text keeping highest score
                dedup: List[SentenceCandidate] = []
                seen_text = set()
                for item in dp[i + 1]:
                    if item.text in seen_text:
                        continue
                    seen_text.add(item.text)
                    dedup.append(item)
                    if len(dedup) >= eff_beam:
                        break
                dp[i + 1] = dedup

        # Collect final results
        final = dp[n]
        if not final:
            # Fallback if a slot had zero valid syllable matches: output raw display
            return []

        final.sort(key=lambda c: c.score, reverse=True)
        out: List[SentenceCandidate] = []
        seen = set()
        for cand in final:
            if cand.text in seen:
                continue
            seen.add(cand.text)
            out.append(cand)
            if len(out) >= top_n:
                break
        return out

    def decode(
        self,
        completed_chunks: Sequence[str],
        active_buffer: str = "",
        top_n: int = 7,
        beam_width: int = 16,
        slot_top_k: Optional[int] = None,
    ) -> DecodeResult:
        """Decode completed DaChen key chunks + optional unfinished active buffer."""
        expanded, used_split = self._expand_chunks(completed_chunks, active_buffer)
        if not expanded:
            return DecodeResult()

        raw_chunks = [ch for ch, _ in expanded]
        raw_bpmf_preview = " ".join(keys_to_bpmf_display(ch) for ch in raw_chunks)
        raw_keys_joined = "".join(raw_chunks)

        slot_cands: List[List[SyllableCandidate]] = []
        for ch, is_act in expanded:
            # Tighter top_k on longer sentences keeps latency crisp (<15ms)
            k = slot_top_k if slot_top_k is not None else (10 if len(expanded) >= 5 else 12)
            cands = self.score_syllable_candidates(ch, top_k=k, is_active=is_act)
            if not cands:
                # Retry with relaxed cost cap
                cands = self.score_syllable_candidates(ch, top_k=8, is_active=is_act, max_body_cost=9.0)
            slot_cands.append(cands)

        candidates = self._viterbi_decode(slot_cands, raw_chunks, top_n=top_n, beam_width=beam_width)

        # If Viterbi returned nothing because one slot failed completely, try omitting bad slot? No, show preview.
        hints: List[Tuple[str, str]] = []
        if candidates:
            seen_diff = set()
            for pk, ik in candidates[0].diffs:
                if (pk, ik) not in seen_diff:
                    seen_diff.add((pk, ik))
                    hints.append((pk, ik))

        return DecodeResult(
            candidates=candidates,
            raw_bpmf_preview=raw_bpmf_preview,
            raw_keys_joined=raw_keys_joined,
            correction_hints=hints[:3],
            used_split=used_split,
        )
