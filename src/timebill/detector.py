"""Leisure detection and trigger logic for timeBill."""

import re
from datetime import datetime, date
from typing import Optional

from timebill.db import get_category, get_work_minutes_since


# Browser app names (case-insensitive matching)
BROWSER_APPS = {"safari", "google chrome", "chromium", "arc", "firefox", "brave browser"}


def is_browser(app_name: str) -> bool:
    """Check if an app is a web browser."""
    return app_name.lower() in BROWSER_APPS


def extract_domain_from_title(app_name: str, window_title: str) -> Optional[str]:
    """Try to extract a domain from a browser window title.
    Returns domain string or None if not detectable.

    Safari: '<page title> — Safari'  or  '<page title> – Safari'
    Chrome: '<page title> - Google Chrome'
    """
    if not window_title:
        return None

    lower_title = window_title.lower()
    # Known patterns where domain appears in the page title
    # YouTube: "Video Title - YouTube"
    # Twitter/X: "Post / X" or "Home / X" or "@user / X"
    # Reddit: "r/subreddit - post title"
    # Bilibili: "Title_哔哩哔哩bilibili" or "Title-bilibili"

    domain_patterns = {
        "youtube.com": [r"- youtube\b", r"- youtube music\b"],
        "twitter.com": [r"/ x$", r"/ x\b", r"/ twitter\b"],
        "reddit.com": [r"^r/\w+"],
        "bilibili.com": [r"bilibili", r"哔哩哔哩"],
        "instagram.com": [r"instagram"],
        "tiktok.com": [r"tiktok"],
        "weibo.com": [r"微博", r"weibo"],
    }

    for domain, patterns in domain_patterns.items():
        for pattern in patterns:
            if re.search(pattern, lower_title):
                return domain

    return None


def categorize_app(app_name: str, window_title: str,
                   config: dict, conn) -> str:
    """Classify an app as work/entertainment/social/other.

    Priority:
    1. User override in db (app_categories table)
    2. Config leisure_apps list
    3. Config work_apps list
    4. Browser with leisure domain in title
    5. Default: 'other'
    """
    # 1. Check db for user override or cached category
    db_cat = get_category(conn, app_name)
    if db_cat:
        return db_cat

    # 2. Check config lists
    if app_name in config.get("leisure_apps", []):
        return "entertainment"

    if app_name in config.get("social_apps", []):
        return "social"

    if app_name in config.get("work_apps", []):
        return "work"

    # 3. Browser with leisure domain detection
    if is_browser(app_name) and window_title:
        domain = extract_domain_from_title(app_name, window_title)
        if domain and domain in config.get("leisure_domains", []):
            return "entertainment"
        # Browser without detected leisure domain defaults to work
        return "work"

    # 4. Default
    return "other"


def should_trigger(conn, config: dict,
                   last_notification_time: Optional[datetime],
                   daily_count: int,
                   current_app: str,
                   current_title: str = "") -> bool:
    """Check if a leisure notification should fire.

    ALL conditions must be true:
    1. Current app is leisure category
    2. 30+ min cumulative work since last notification
    3. 60+ min since last notification (120 if dismissed)
    4. < max_daily_notifications today
    """
    # Condition 1: current app is leisure
    category = categorize_app(current_app, current_title, config, conn)
    if category not in ("entertainment", "social"):
        return False

    # Condition 4: daily limit (check early, cheap)
    max_daily = config.get("max_daily_notifications", 3)
    if daily_count >= max_daily:
        return False

    # Condition 3: cooldown
    cooldown_minutes = config.get("cooldown_minutes", 60)
    if last_notification_time:
        elapsed = (datetime.now() - last_notification_time).total_seconds() / 60
        if elapsed < cooldown_minutes:
            return False

    # Condition 2: work time threshold
    work_threshold = config.get("work_threshold_minutes", 30)
    if last_notification_time:
        since = last_notification_time.isoformat()
    else:
        # No prior notification today — check from start of day
        today = date.today()
        since = datetime(today.year, today.month, today.day).isoformat()

    work_minutes = get_work_minutes_since(conn, since)
    if work_minutes < work_threshold:
        return False

    return True
