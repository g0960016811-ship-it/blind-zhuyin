"""Unit tests for AI semantic corrector request builders and response parsers."""

import unittest
from unittest.mock import MagicMock, patch

from src.ai_corrector import AICorrector, build_request, parse_response
from src.config import AppConfig


class TestAICorrector(unittest.TestCase):
    def test_gemini_request_and_parse(self):
        cfg = AppConfig(ai_enabled=True, ai_provider="gemini", gemini_api_key="TEST_KEY", gemini_model="gemini-2.5-flash-lite")
        url, headers, payload = build_request(cfg, "t8 ru04", "ㄔㄚ ㄐㄧㄢˋ", ["插劍", "插件"])
        self.assertIn("gemini-2.5-flash-lite:generateContent", url)
        self.assertIn("key=TEST_KEY", url)
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertIn("systemInstruction", payload)

        parsed = parse_response("gemini", {"candidates": [{"content": {"parts": [{"text": "「插件」\n"}]}}]})
        self.assertEqual(parsed, "插件")

    def test_ollama_request_and_parse(self):
        cfg = AppConfig(ai_enabled=True, ai_provider="ollama", ollama_model="qwen2.5:3b")
        url, _headers, payload = build_request(cfg, "t8 ru04", "ㄔㄚ ㄐㄧㄢˋ", ["插劍", "插件"])
        self.assertIn("localhost:11434", url)
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["model"], "qwen2.5:3b")

        parsed = parse_response("ollama", {"message": {"content": " 插件 "}})
        self.assertEqual(parsed, "插件")

    def test_openai_compat_request_and_parse(self):
        cfg = AppConfig(ai_enabled=True, ai_provider="openai_compat", openai_api_key="sk-test", openai_model="gpt-4o-mini")
        url, headers, payload = build_request(cfg, "t8 ru04", "ㄔㄚ ㄐㄧㄢˋ", ["插劍", "插件"])
        self.assertIn("chat/completions", url)
        self.assertEqual(headers["Authorization"], "Bearer sk-test")
        self.assertEqual(payload["model"], "gpt-4o-mini")

        parsed = parse_response("openai_compat", {"choices": [{"message": {"content": "\"插件\""}}]})
        self.assertEqual(parsed, "插件")

    @patch("src.ai_corrector.requests.post")
    def test_correct_sync_mocked(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": "插件"}]}}]}
        mock_post.return_value = mock_resp

        cfg = AppConfig(ai_enabled=True, ai_provider="gemini", gemini_api_key="TEST_KEY")
        ai = AICorrector(cfg)
        out = ai.correct_sync("t8 ru04", "ㄔㄚ ㄐㄧㄢˋ", ["插劍", "插件"])
        self.assertEqual(out, "插件")
        mock_post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
