"""Tests for timebill.summarizer module."""

from unittest.mock import MagicMock, patch

import pytest

from timebill.summarizer import (
    build_prompt,
    template_fallback,
    summarize,
    classify_unknown_app,
)


def _make_events():
    return [
        {
            "timestamp_start": "2026-03-31T09:00:00",
            "timestamp_end": "2026-03-31T10:30:00",
            "duration_seconds": 5400.0,
            "app_name": "VS Code",
            "window_title": "secret_project/main.py",
            "category": "work",
            "is_afk": False,
        },
        {
            "timestamp_start": "2026-03-31T10:30:00",
            "timestamp_end": "2026-03-31T11:00:00",
            "duration_seconds": 1800.0,
            "app_name": "Slack",
            "window_title": "#engineering - secret channel",
            "category": "work",
            "is_afk": False,
        },
        {
            "timestamp_start": "2026-03-31T11:00:00",
            "timestamp_end": "2026-03-31T11:15:00",
            "duration_seconds": 900.0,
            "app_name": "afk",
            "window_title": None,
            "category": "other",
            "is_afk": True,
        },
    ]


class TestBuildPrompt:
    def test_includes_app_names(self):
        prompt = build_prompt(_make_events())
        assert "VS Code" in prompt
        assert "Slack" in prompt

    def test_excludes_window_titles(self):
        prompt = build_prompt(_make_events())
        assert "secret_project" not in prompt
        assert "main.py" not in prompt
        assert "#engineering" not in prompt
        assert "secret channel" not in prompt

    def test_excludes_afk_events(self):
        prompt = build_prompt(_make_events())
        # AFK events should not appear as activity lines
        lines = [l for l in prompt.split("\n") if l.startswith("- ")]
        apps_mentioned = [l for l in lines if "afk" in l.lower()]
        assert len(apps_mentioned) == 0

    def test_empty_events(self):
        prompt = build_prompt([])
        assert "No activity" in prompt

    def test_includes_duration(self):
        prompt = build_prompt(_make_events())
        assert "90 min" in prompt  # 5400s = 90min


class TestTemplateFallback:
    def test_formats_correctly(self):
        result = template_fallback(_make_events())
        assert "09:00-10:30 VS Code (work)" in result
        assert "10:30-11:00 Slack (work)" in result

    def test_excludes_afk(self):
        result = template_fallback(_make_events())
        assert "afk" not in result.lower()

    def test_empty_events(self):
        result = template_fallback([])
        assert "暂无" in result

    def test_all_afk(self):
        events = [{"timestamp_start": "2026-03-31T10:00:00",
                    "timestamp_end": "2026-03-31T10:15:00",
                    "duration_seconds": 900, "app_name": "afk",
                    "category": "other", "is_afk": True}]
        result = template_fallback(events)
        assert "无非空闲" in result


class TestSummarize:
    def test_uses_template_when_no_client(self):
        result = summarize(_make_events(), client=None)
        assert "VS Code" in result
        assert "Slack" in result

    def test_calls_claude_api(self):
        mock_client = MagicMock()
        mock_msg = MagicMock()
        mock_msg.content = [MagicMock(text="You spent 90 minutes coding in VS Code.")]
        mock_client.messages.create.return_value = mock_msg

        result = summarize(_make_events(), client=mock_client)
        assert "VS Code" in result
        mock_client.messages.create.assert_called_once()

    def test_falls_back_on_api_error(self):
        mock_client = MagicMock()
        mock_client.messages.create.side_effect = ConnectionError("API down")

        result = summarize(_make_events(), client=mock_client)
        # Should get template fallback
        assert "09:00-10:30 VS Code (work)" in result

    def test_falls_back_on_empty_response(self):
        mock_client = MagicMock()
        mock_msg = MagicMock()
        mock_msg.content = [MagicMock(text="")]
        mock_client.messages.create.return_value = mock_msg

        result = summarize(_make_events(), client=mock_client)
        assert "VS Code" in result

    def test_empty_events(self):
        result = summarize([], client=None)
        assert "暂无" in result

    def test_llm_client_chat(self):
        """测试通过新的 LLMClient 接口调用。"""
        from timebill.llm import LLMClient
        mock_inner = MagicMock()
        mock_choice = MagicMock()
        mock_choice.message.content = "你上午主要在写代码和聊微信。"
        mock_inner.chat.completions.create.return_value = MagicMock(
            choices=[mock_choice]
        )
        llm = LLMClient(provider="openai", model="gpt-4o-mini",
                         classify_model="gpt-4o-mini", _client=mock_inner)
        result = summarize(_make_events(), llm=llm)
        assert "写代码" in result

    def test_llm_client_fallback_on_error(self):
        """LLMClient 调用失败时回退到模板。"""
        from timebill.llm import LLMClient
        mock_inner = MagicMock()
        mock_inner.chat.completions.create.side_effect = Exception("timeout")
        llm = LLMClient(provider="openai", model="test",
                         classify_model="test", _client=mock_inner)
        result = summarize(_make_events(), llm=llm)
        assert "VS Code" in result


class TestClassifyUnknownApp:
    def test_returns_other_without_client(self):
        assert classify_unknown_app("Mystery App", "", client=None) == "other"

    def test_returns_claude_classification(self):
        mock_client = MagicMock()
        mock_msg = MagicMock()
        mock_msg.content = [MagicMock(text="work")]
        mock_client.messages.create.return_value = mock_msg

        result = classify_unknown_app("PyCharm", "main.py", client=mock_client)
        assert result == "work"

    def test_returns_other_on_invalid_response(self):
        mock_client = MagicMock()
        mock_msg = MagicMock()
        mock_msg.content = [MagicMock(text="it's a productivity tool")]
        mock_client.messages.create.return_value = mock_msg

        result = classify_unknown_app("SomeApp", "", client=mock_client)
        assert result == "other"

    def test_returns_other_on_api_error(self):
        mock_client = MagicMock()
        mock_client.messages.create.side_effect = Exception("timeout")

        result = classify_unknown_app("SomeApp", "", client=mock_client)
        assert result == "other"
