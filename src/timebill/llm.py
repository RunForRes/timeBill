"""多模型 LLM 客户端，支持 Claude、GPT、Kimi(Moonshot)、Ollama 及自定义代理。"""

import logging
import os
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

# 各 provider 的默认配置
PROVIDERS = {
    "claude": {
        "env_key": "ANTHROPIC_API_KEY",
        "default_model": "claude-sonnet-4-20250514",
        "classify_model": "claude-haiku-4-5-20251001",
    },
    "openai": {
        "env_key": "OPENAI_API_KEY",
        "base_url": None,
        "default_model": "gpt-4o-mini",
        "classify_model": "gpt-4o-mini",
    },
    "kimi": {
        "env_key": "MOONSHOT_API_KEY",
        "base_url": "https://api.moonshot.ai/v1",
        "default_model": "kimi-k2.5",
        "classify_model": "kimi-k2.5",
    },
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "default_model": "qwen2.5:7b",
        "classify_model": "qwen2.5:7b",
    },
}


def _claude_raw_request(base_url: str, api_key: str,
                        model: str, prompt: str,
                        max_tokens: int = 256) -> Optional[str]:
    """用 httpx 直接调用 Claude API（绕过 SDK 额外请求头）。
    用于自定义代理场景，代理可能会拦截 SDK 的特殊头。"""
    import httpx

    url = base_url.rstrip("/") + "/v1/messages"
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    logger.debug("Claude raw request: url=%s, model=%s, prompt_len=%d",
                 url, model, len(prompt))
    resp = httpx.post(
        url,
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        json=body,
        timeout=60.0,
    )
    if resp.status_code != 200:
        logger.warning("Claude raw response: %d %s", resp.status_code, resp.text[:200])
    resp.raise_for_status()
    data = resp.json()
    return data["content"][0]["text"].strip()


@dataclass
class LLMClient:
    """统一的 LLM 客户端接口。"""
    provider: str
    model: str
    classify_model: str
    _client: object = None
    _raw_config: dict = field(default_factory=dict)

    def chat(self, prompt: str, max_tokens: int = 256) -> Optional[str]:
        """发送聊天请求，返回回复文本。失败返回 None。"""
        try:
            if self._raw_config.get("_use_raw_claude"):
                return _claude_raw_request(
                    self._raw_config["base_url"],
                    self._raw_config["api_key"],
                    self.model, prompt, max_tokens,
                )
            elif self.provider == "claude":
                message = self._client.messages.create(
                    model=self.model,
                    max_tokens=max_tokens,
                    messages=[{"role": "user", "content": prompt}],
                )
                return message.content[0].text.strip()
            else:
                response = self._client.chat.completions.create(
                    model=self.model,
                    max_tokens=max_tokens,
                    messages=[{"role": "user", "content": prompt}],
                )
                return response.choices[0].message.content.strip()
        except Exception as e:
            logger.warning("LLM 调用失败 (%s): %s", self.provider, e)
            return None

    def classify(self, prompt: str) -> Optional[str]:
        """用轻量模型做分类，返回回复文本。"""
        try:
            if self._raw_config.get("_use_raw_claude"):
                return _claude_raw_request(
                    self._raw_config["base_url"],
                    self._raw_config["api_key"],
                    self.classify_model, prompt, max_tokens=10,
                )
            elif self.provider == "claude":
                message = self._client.messages.create(
                    model=self.classify_model,
                    max_tokens=10,
                    messages=[{"role": "user", "content": prompt}],
                )
                return message.content[0].text.strip()
            else:
                response = self._client.chat.completions.create(
                    model=self.classify_model,
                    max_tokens=10,
                    messages=[{"role": "user", "content": prompt}],
                )
                return response.choices[0].message.content.strip()
        except Exception as e:
            logger.warning("LLM 分类失败 (%s): %s", self.provider, e)
            return None


def create_client(config: dict) -> Optional[LLMClient]:
    """根据 config 创建 LLM 客户端。

    config 中的相关字段:
        llm_provider: "claude" | "openai" | "kimi" | "ollama"
        llm_model: 覆盖默认模型（可选）
        llm_api_key: 直接指定 key（可选，优先于环境变量）
        llm_base_url: 覆盖默认 base_url（可选）
    """
    provider = config.get("llm_provider", "claude")
    provider_config = PROVIDERS.get(provider)

    if not provider_config:
        logger.warning("未知的 LLM provider: %s", provider)
        return None

    model = config.get("llm_model") or provider_config["default_model"]
    classify_model = (config.get("llm_classify_model")
                      or provider_config.get("classify_model")
                      or model)

    if provider == "claude":
        api_key = (config.get("llm_api_key")
                   or os.environ.get(provider_config["env_key"]))
        if not api_key:
            logger.info("未设置 %s，LLM 功能不可用", provider_config["env_key"])
            return None

        base_url = config.get("llm_base_url")
        if base_url:
            # 自定义代理：用 httpx 直接调用，避免 SDK 额外头被拦截
            return LLMClient(
                provider=provider, model=model,
                classify_model=classify_model,
                _raw_config={
                    "_use_raw_claude": True,
                    "base_url": base_url,
                    "api_key": api_key,
                },
            )

        try:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            return LLMClient(provider=provider, model=model,
                             classify_model=classify_model, _client=client)
        except ImportError:
            logger.warning("anthropic 库未安装")
            return None

    elif provider == "ollama":
        base_url = config.get("llm_base_url", provider_config["base_url"])
        try:
            from openai import OpenAI
            client = OpenAI(base_url=base_url, api_key="ollama")
            return LLMClient(provider=provider, model=model,
                             classify_model=classify_model, _client=client)
        except ImportError:
            logger.warning("openai 库未安装，运行: pip install openai")
            return None

    else:
        # openai / kimi — 都用 OpenAI SDK
        api_key = (config.get("llm_api_key")
                   or os.environ.get(provider_config.get("env_key", "")))
        if not api_key:
            logger.info("未设置 %s，LLM 功能不可用",
                        provider_config.get("env_key", "API key"))
            return None
        base_url = config.get("llm_base_url", provider_config.get("base_url"))
        try:
            from openai import OpenAI
            kwargs = {"api_key": api_key}
            if base_url:
                kwargs["base_url"] = base_url
            client = OpenAI(**kwargs)
            return LLMClient(provider=provider, model=model,
                             classify_model=classify_model, _client=client)
        except ImportError:
            logger.warning("openai 库未安装，运行: pip install openai")
            return None
