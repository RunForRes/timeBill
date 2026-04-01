"""LLM 摘要生成与模板回退。"""

import logging
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from timebill.llm import LLMClient

logger = logging.getLogger(__name__)


def build_prompt(events: list[dict]) -> str:
    """构建 LLM 提示词。隐去窗口标题，只发送应用名和时长。"""
    if not events:
        return "No activity data available for this period."

    lines = []
    for ev in events:
        if ev.get("is_afk"):
            continue
        start = ev["timestamp_start"][:16]
        end = ev["timestamp_end"][:16]
        app = ev["app_name"]
        cat = ev.get("category", "other")
        duration_min = round(ev["duration_seconds"] / 60)
        lines.append(f"- {start} to {end}: {app} ({cat}, {duration_min} min)")

    activity_block = "\n".join(lines) if lines else "No non-AFK activity recorded."

    return f"""You are a personal time tracking assistant. Summarize the user's recent computer activity in 2-3 sentences. Be concise, friendly, and observational. Note patterns (e.g., "You spent most of your time coding"). If there are gaps with no activity, mention them naturally. Reply in the same language as the user's app names suggest (e.g., if Chinese app names appear, reply in Chinese).

Do NOT mention window titles or file names. Only reference app names that appear in the data below. Do NOT invent or hallucinate app names.

Activity data:
{activity_block}

Summary:"""


def template_fallback(events: list[dict]) -> str:
    """无 LLM 时的模板摘要。格式: '09:00-11:30 VS Code (work), ...'"""
    if not events:
        return "暂无活动数据。"

    blocks = []
    for ev in events:
        if ev.get("is_afk"):
            continue
        start = ev["timestamp_start"][11:16]
        end = ev["timestamp_end"][11:16]
        app = ev["app_name"]
        cat = ev.get("category", "other")
        blocks.append(f"{start}-{end} {app} ({cat})")

    if not blocks:
        return "无非空闲活动记录。"

    return ", ".join(blocks)


def summarize(events: list[dict],
              llm: Optional["LLMClient"] = None,
              client=None) -> str:
    """生成时间摘要。

    Args:
        events: 活动事件列表
        llm: LLMClient 实例（新接口，推荐）
        client: 旧版 anthropic.Anthropic 实例（向后兼容）
    """
    if not events:
        return template_fallback(events)

    # 优先用新的 LLMClient
    if llm is not None:
        prompt = build_prompt(events)
        result = llm.chat(prompt)
        if result:
            return result
        return template_fallback(events)

    # 向后兼容：直接传 anthropic client
    if client is not None:
        prompt = build_prompt(events)
        try:
            message = client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=256,
                messages=[{"role": "user", "content": prompt}],
            )
            summary = message.content[0].text.strip()
            if summary:
                return summary
        except Exception as e:
            logger.warning("Claude API 错误: %s", e)
        return template_fallback(events)

    return template_fallback(events)


def classify_unknown_app(app_name: str, window_title: str,
                         llm: Optional["LLMClient"] = None,
                         client=None) -> str:
    """用 LLM 分类未知应用。返回: work/entertainment/social/other。"""
    prompt = f"""Classify this application into exactly one category: work, entertainment, social, or other.

Application name: {app_name}

Respond with only the category word, nothing else."""

    if llm is not None:
        result = llm.classify(prompt)
        if result and result.lower() in ("work", "entertainment", "social", "other"):
            return result.lower()
        return "other"

    if client is not None:
        try:
            message = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=10,
                messages=[{"role": "user", "content": prompt}],
            )
            result = message.content[0].text.strip().lower()
            if result in ("work", "entertainment", "social", "other"):
                return result
        except Exception:
            pass
        return "other"

    return "other"
