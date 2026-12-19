"""Optional hybrid AI semantic corrector (Gemini / Ollama / OpenAI-compatible)."""

from __future__ import annotations

import json
import re
import threading
from typing import Callable, List, Optional, Tuple

import requests

from src.config import AppConfig

SYSTEM_PROMPT = (
    "你是台灣繁體中文盲打注音輸入法校正器。"
    "使用者用沒有注音標示的外接鍵盤（大千鍵位）盲打，常按到相鄰鍵或出現同音錯字（例如：插劍→插件、在見→再見）。"
    "請根據離線解碼候選詞與原始大千按鍵，推斷使用者最想表達的台灣繁體中文句子或詞彙。"
    "規則：只輸出修正後的最終繁體中文文字本身，不要加引號、不要解釋、不要換行、不要標點（除非原文需要）。"
)


def build_user_prompt(raw_keys: str, raw_bpmf: str, top_candidates: List[str]) -> str:
    cands_str = " / ".join(top_candidates[:3]) if top_candidates else "(無)"
    return (
        f"離線候選（依機率排序）：{cands_str}\n"
        f"原始大千鍵位：{raw_keys}\n"
        f"原始注音顯示：{raw_bpmf}\n"
        f"請輸出最正確的單一繁體中文結果："
    )


KEYBOARD_DETECT_SYSTEM_PROMPT = (
    "你是鍵盤硬體規格分析專家。"
    "請根據使用者提供的外接鍵盤型號與 USB VID/PID，回傳該鍵盤的實體按鍵幾何參數 JSON，不要有任何額外文字或說明。"
    "JSON 欄位格式：\n"
    "{\n"
    '  "model_name": "完整型號",\n'
    '  "form_factor": "60% | 65% | 75% | tkl | 100% | laptop_compact | iso | ortho",\n'
    '  "key_pitch_mm": 19.05,\n'
    '  "row_stagger": [0.0, 0.5, 0.75, 1.25],\n'
    '  "row_pitch_y_ratio": 1.0,\n'
    '  "top_row_reach_factor": 1.0,\n'
    '  "is_hall_effect": false,\n'
    '  "debounce_ms": 0,\n'
    '  "has_dedicated_arrows": true,\n'
    '  "extra_key_neighbor_penalty": 1.05,\n'
    '  "notes": "簡短繁體中文說明"\n'
    "}\n"
    "如果是 60% 或磁軸 (Hall Effect / Rapid Trigger) 鍵盤，建議 is_hall_effect=true、debounce_ms=45、"
    "top_row_reach_factor=0.92、extra_key_neighbor_penalty=0.85、has_dedicated_arrows=false。"
    "如果是筆電緊湊鍵盤，建議 key_pitch_mm 約 18.2。"
    "只輸出單一合法 JSON 物件。"
)


def _extract_json_object(raw_text: str) -> dict:
    """Strip markdown code fences if present and parse the first JSON object."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    m = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not m:
        raise ValueError(f"AI 回傳內容不包含 JSON：{raw_text[:120]}")
    data = json.loads(m.group(0))
    if not isinstance(data, dict):
        raise ValueError("AI 回傳的 JSON 不是物件格式")
    return data


def build_raw_request(
    config: AppConfig, system_prompt: str, user_prompt: str, max_tokens: int = 256
) -> Tuple[str, dict, dict]:
    """Build (url, headers, json_payload) for any prompt on the configured AI provider."""
    provider = config.ai_provider

    if provider == "gemini":
        key = config.effective_gemini_key()
        if not key:
            raise ValueError("尚未設定 Gemini API Key（可在設定頁面填入或設定環境變數 GEMINI_API_KEY）")
        model = config.gemini_model.strip() or "gemini-2.5-flash-lite"
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            f"?key={key}"
        )
        headers = {"Content-Type": "application/json"}
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": max_tokens},
        }
        return url, headers, payload

    if provider == "ollama":
        url = config.ollama_url.strip() or "http://localhost:11434/api/chat"
        model = config.ollama_model.strip() or "qwen2.5:3b"
        headers = {"Content-Type": "application/json"}
        payload = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "options": {"temperature": 0.1, "num_predict": max_tokens},
        }
        return url, headers, payload

    if provider == "openai_compat":
        url = config.openai_base_url.strip() or "https://api.openai.com/v1/chat/completions"
        model = config.openai_model.strip() or "gpt-4o-mini"
        headers = {"Content-Type": "application/json"}
        key = config.effective_openai_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        payload = {
            "model": model,
            "temperature": 0.1,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        return url, headers, payload

    raise ValueError(f"不支援的 AI 提供者：{provider}")


def _extract_raw_text(provider: str, data: dict) -> str:
    if provider == "gemini":
        cands = data.get("candidates") or []
        if cands:
            parts = ((cands[0].get("content") or {}).get("parts")) or []
            if parts:
                return str(parts[0].get("text") or "")
        return ""
    if provider == "ollama":
        msg = data.get("message") or {}
        return str(msg.get("content") or "")
    if provider == "openai_compat":
        choices = data.get("choices") or []
        if choices:
            msg = choices[0].get("message") or {}
            return str(msg.get("content") or "")
        return ""
    raise ValueError(f"不支援的 AI 提供者：{provider}")


def build_request(
    config: AppConfig, raw_keys: str, raw_bpmf: str, top_candidates: List[str]
) -> Tuple[str, dict, dict]:
    """Build (url, headers, json_payload) for the configured AI provider."""
    prompt = build_user_prompt(raw_keys, raw_bpmf, top_candidates)
    return build_raw_request(config, SYSTEM_PROMPT, prompt, max_tokens=64)


def parse_response(provider: str, data: dict) -> str:
    """Extract cleaned corrected Chinese text from provider JSON response."""
    text = ""
    if provider == "gemini":
        cands = data.get("candidates") or []
        if cands:
            parts = ((cands[0].get("content") or {}).get("parts")) or []
            if parts:
                text = str(parts[0].get("text") or "")
    elif provider == "ollama":
        msg = data.get("message") or {}
        text = str(msg.get("content") or "")
    elif provider == "openai_compat":
        choices = data.get("choices") or []
        if choices:
            msg = choices[0].get("message") or {}
            text = str(msg.get("content") or "")
    else:
        raise ValueError(f"不支援的 AI 提供者：{provider}")

    # Clean wrapping quotes, whitespace, newlines
    text = text.strip().splitlines()[0].strip() if text.strip() else ""
    text = text.strip("「」\"'`“”‘’ ")
    return text


class AICorrector:
    """Thread-safe async AI semantic corrector with stale-request cancellation."""

    def __init__(self, config: AppConfig, local_ai=None) -> None:
        self.config = config
        self.local_ai = local_ai
        self._lock = threading.Lock()
        self._generation = 0

    def cancel_pending(self) -> None:
        with self._lock:
            self._generation += 1

    def correct_sync(
        self, raw_keys: str, raw_bpmf: str, top_candidates: List[str]
    ) -> str:
        url, headers, payload = build_request(self.config, raw_keys, raw_bpmf, top_candidates)
        resp = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=max(1.5, float(self.config.ai_timeout_sec)),
        )
        resp.raise_for_status()
        return parse_response(self.config.ai_provider, resp.json())

    def correct_async(
        self,
        raw_keys: str,
        raw_bpmf: str,
        top_candidates: List[str],
        on_result: Callable[[str], None],
        on_error: Optional[Callable[[str], None]] = None,
    ) -> int:
        with self._lock:
            self._generation += 1
            gen = self._generation

        def _worker() -> None:
            try:
                result = self.correct_sync(raw_keys, raw_bpmf, top_candidates)
            except Exception as exc:
                with self._lock:
                    stale = gen != self._generation
                if not stale and on_error is not None:
                    on_error(str(exc))
                return
            with self._lock:
                stale = gen != self._generation
            if not stale and result:
                on_result(result)

        t = threading.Thread(target=_worker, name="BlindZhuyin-AI", daemon=True)
        t.start()
        return gen

    def detect_keyboard_layout_sync(self, model_name: str, vid: str = "", pid: str = "") -> dict:
        """Ask the configured AI model to return physical geometry JSON for a keyboard model."""
        user_prompt = (
            f"偵測到的鍵盤型號：{model_name}\n"
            f"USB VID：{vid or '未知'}\n"
            f"USB PID：{pid or '未知'}\n"
            "請輸出該鍵盤的實體幾何參數 JSON："
        )
        url, headers, payload = build_raw_request(
            self.config, KEYBOARD_DETECT_SYSTEM_PROMPT, user_prompt, max_tokens=320
        )
        resp = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=max(4.0, float(self.config.ai_timeout_sec) + 4.0),
        )
        resp.raise_for_status()
        raw_text = _extract_raw_text(self.config.ai_provider, resp.json())
        return _extract_json_object(raw_text)

    def refine_local_async(
        self,
        completed_chunks: List[str],
        active_buffer: str,
        decoder,
        learner,
        prev_char: str,
        baseline_top: str,
        on_result: Callable[[str, bool, str], None],
        on_error: Optional[Callable[[str], None]] = None,
    ) -> int:
        """Run self-written LocalTypingAI wider-beam refiner on a background thread (zero HTTP)."""
        with self._lock:
            self._generation += 1
            gen = self._generation

        def _worker() -> None:
            if self.local_ai is None:
                return
            try:
                best, improved, note = self.local_ai.refine_sentence(
                    completed_chunks,
                    active_buffer,
                    decoder,
                    learner=learner,
                    prev_char=prev_char,
                    baseline_top=baseline_top,
                )
            except Exception as exc:
                with self._lock:
                    stale = gen != self._generation
                if not stale and on_error is not None:
                    on_error(str(exc))
                return
            with self._lock:
                stale = gen != self._generation
            if not stale and best:
                on_result(best, improved, note)

        t = threading.Thread(target=_worker, name="BlindZhuyin-LocalAI", daemon=True)
        t.start()
        return gen

    def test_connection(self) -> Tuple[bool, str]:
        """Verify local self-learning AI status or remote API key / Ollama reachability."""
        if self.config.ai_provider == "local_ai":
            if self.local_ai is None:
                return False, "本機學習 AI 尚未初始化。"
            st = self.local_ai.get_stats()
            return (
                True,
                f"本機自寫 AI 運作中！（內建 {st['corpus_bigrams']:,} 雙連詞組、"
                f"個人已學 {st['user_bigrams']} 雙連 / {st['context_rules']} 語境規則、"
                f"權重更新 {st['weight_updates']} 次）",
            )
        try:
            res = self.correct_sync("t8 ru04", "ㄔㄚˉ ㄐㄧㄢˋ", ["插劍", "插件"])
            if res:
                return True, f"連線成功！測試結果：「插劍」→「{res}」"
            return False, "連線成功但回傳內容為空。"
        except Exception as exc:
            return False, f"連線失敗：{exc}"
