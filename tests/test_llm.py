"""测试 timebill.llm 模块。"""

from unittest.mock import MagicMock, patch

import pytest

from timebill.llm import LLMClient, create_client, PROVIDERS


class TestLLMClient:
    def test_chat_claude(self):
        mock_anthropic = MagicMock()
        mock_msg = MagicMock()
        mock_msg.content = [MagicMock(text="你今天写了很多代码。")]
        mock_anthropic.messages.create.return_value = mock_msg

        client = LLMClient(provider="claude", model="test",
                           classify_model="test", _client=mock_anthropic)
        result = client.chat("test prompt")
        assert result == "你今天写了很多代码。"

    def test_chat_openai_compatible(self):
        mock_openai = MagicMock()
        mock_choice = MagicMock()
        mock_choice.message.content = "你今天写了很多代码。"
        mock_openai.chat.completions.create.return_value = MagicMock(
            choices=[mock_choice]
        )

        client = LLMClient(provider="openai", model="gpt-4o-mini",
                           classify_model="gpt-4o-mini", _client=mock_openai)
        result = client.chat("test prompt")
        assert result == "你今天写了很多代码。"

    def test_chat_returns_none_on_error(self):
        mock_client = MagicMock()
        mock_client.messages.create.side_effect = Exception("timeout")

        client = LLMClient(provider="claude", model="test",
                           classify_model="test", _client=mock_client)
        result = client.chat("test")
        assert result is None

    def test_classify_claude(self):
        mock_anthropic = MagicMock()
        mock_msg = MagicMock()
        mock_msg.content = [MagicMock(text="work")]
        mock_anthropic.messages.create.return_value = mock_msg

        client = LLMClient(provider="claude", model="test",
                           classify_model="test-small", _client=mock_anthropic)
        result = client.classify("classify this app")
        assert result == "work"
        # 确认用的是 classify_model
        call_kwargs = mock_anthropic.messages.create.call_args
        assert call_kwargs.kwargs["model"] == "test-small"

    def test_classify_openai_compatible(self):
        mock_openai = MagicMock()
        mock_choice = MagicMock()
        mock_choice.message.content = "entertainment"
        mock_openai.chat.completions.create.return_value = MagicMock(
            choices=[mock_choice]
        )

        client = LLMClient(provider="kimi", model="moonshot-v1-8k",
                           classify_model="moonshot-v1-8k", _client=mock_openai)
        result = client.classify("classify this app")
        assert result == "entertainment"


class TestCreateClient:
    def test_ollama_no_api_key_needed(self):
        """Ollama 不需要 API key。"""
        config = {"llm_provider": "ollama"}
        with patch("openai.OpenAI") as mock_cls:
            mock_cls.return_value = MagicMock()
            client = create_client(config)
            assert client is not None
            assert client.provider == "ollama"
            call_kwargs = mock_cls.call_args
            assert "localhost:11434" in call_kwargs.kwargs["base_url"]

    def test_claude_needs_api_key(self):
        """Claude 没有 key 时返回 None。"""
        config = {"llm_provider": "claude"}
        with patch.dict("os.environ", {}, clear=True):
            client = create_client(config)
            assert client is None

    def test_claude_with_env_key(self):
        config = {"llm_provider": "claude"}
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": "test-key"}):
            with patch("anthropic.Anthropic") as mock_cls:
                mock_cls.return_value = MagicMock()
                client = create_client(config)
                assert client is not None
                assert client.provider == "claude"

    def test_config_api_key_override(self):
        """config 中直接指定 key 优先于环境变量。"""
        config = {"llm_provider": "openai", "llm_api_key": "direct-key"}
        with patch("openai.OpenAI") as mock_cls:
            mock_cls.return_value = MagicMock()
            client = create_client(config)
            assert client is not None
            call_kwargs = mock_cls.call_args
            assert call_kwargs.kwargs["api_key"] == "direct-key"

    def test_custom_model_override(self):
        config = {
            "llm_provider": "ollama",
            "llm_model": "llama3:8b",
        }
        with patch("openai.OpenAI") as mock_cls:
            mock_cls.return_value = MagicMock()
            client = create_client(config)
            assert client.model == "llama3:8b"

    def test_kimi_base_url(self):
        config = {"llm_provider": "kimi", "llm_api_key": "test-key"}
        with patch("openai.OpenAI") as mock_cls:
            mock_cls.return_value = MagicMock()
            client = create_client(config)
            assert client is not None
            call_kwargs = mock_cls.call_args
            assert "moonshot" in call_kwargs.kwargs["base_url"]

    def test_unknown_provider(self):
        config = {"llm_provider": "unknown_llm"}
        client = create_client(config)
        assert client is None


class TestProviders:
    def test_all_providers_have_default_model(self):
        for name, info in PROVIDERS.items():
            assert "default_model" in info, f"{name} 缺少 default_model"

    def test_cloud_providers_have_env_key(self):
        for name in ("claude", "openai", "kimi"):
            assert "env_key" in PROVIDERS[name], f"{name} 缺少 env_key"

    def test_ollama_has_no_env_key(self):
        assert "env_key" not in PROVIDERS["ollama"]
