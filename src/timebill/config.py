"""timeBill 配置加载。"""

import json
import os
from pathlib import Path
from typing import Any

DEFAULTS = {
    "llm_provider": "ollama",
    "llm_model": None,
    "llm_classify_model": None,
    "llm_api_key": None,
    "llm_base_url": None,
    "leisure_apps": [
        "YouTube", "Netflix", "Bilibili", "Twitter", "Instagram",
        "Reddit", "TikTok",
    ],
    "social_apps": [
        "WeChat", "微信", "Telegram", "Discord", "Messages",
    ],
    "leisure_domains": [
        "youtube.com", "twitter.com", "reddit.com", "bilibili.com",
        "instagram.com", "tiktok.com", "weibo.com",
    ],
    "work_apps": [
        "Xcode", "VS Code", "Visual Studio Code", "Code",
        "Terminal", "iTerm2", "PyCharm", "IntelliJ IDEA",
        "Finder", "Notes", "Calendar", "Mail",
    ],
    "max_daily_notifications": 3,
    "cooldown_minutes": 60,
    "cooldown_dismissed_minutes": 120,
    "work_threshold_minutes": 30,
    "poll_interval_seconds": 12,
    "data_dir": "~/.timebill/data/",
}

CONFIG_PATH = Path.home() / ".timebill" / "config.json"


def load_config(path: Path | None = None) -> dict[str, Any]:
    """从文件加载配置，不存在则创建默认配置。"""
    config_path = path or CONFIG_PATH
    if config_path.exists():
        with open(config_path) as f:
            user_config = json.load(f)
        merged = {**DEFAULTS, **user_config}
        return merged

    config_path.parent.mkdir(parents=True, exist_ok=True)
    with open(config_path, "w") as f:
        json.dump(DEFAULTS, f, indent=2, ensure_ascii=False)
    return dict(DEFAULTS)


def get_db_path(config: dict[str, Any]) -> str:
    """获取数据库文件路径。"""
    data_dir = os.path.expanduser(config["data_dir"])
    return os.path.join(data_dir, "timebill.db")
