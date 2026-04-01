"""Tests for timebill.detector module."""

from datetime import datetime, timedelta

import pytest

from timebill.db import init_db, insert_events, set_category
from timebill.detector import (
    is_browser,
    extract_domain_from_title,
    categorize_app,
    should_trigger,
)


@pytest.fixture
def db(tmp_path):
    conn = init_db(str(tmp_path / "test.db"))
    yield conn
    conn.close()


@pytest.fixture
def config():
    return {
        "leisure_apps": ["YouTube", "Netflix", "TikTok"],
        "leisure_domains": ["youtube.com", "twitter.com", "reddit.com", "bilibili.com"],
        "work_apps": ["VS Code", "Terminal"],
        "max_daily_notifications": 3,
        "cooldown_minutes": 60,
        "work_threshold_minutes": 30,
    }


def _add_work_events(db, minutes=45):
    """Insert work events totaling N minutes, starting 1 hour ago."""
    now = datetime.now()
    start = now - timedelta(hours=1)
    end = start + timedelta(minutes=minutes)
    insert_events(db, [{
        "timestamp_start": start.isoformat(),
        "timestamp_end": end.isoformat(),
        "duration_seconds": minutes * 60,
        "app_name": "VS Code",
        "window_title": "main.py",
        "category": "work",
        "category_source": "auto",
        "is_afk": False,
    }])


class TestIsBrowser:
    def test_safari(self):
        assert is_browser("Safari") is True

    def test_chrome(self):
        assert is_browser("Google Chrome") is True

    def test_non_browser(self):
        assert is_browser("VS Code") is False

    def test_case_insensitive(self):
        assert is_browser("SAFARI") is True


class TestExtractDomain:
    def test_youtube_in_title(self):
        domain = extract_domain_from_title("Safari", "How to code - YouTube")
        assert domain == "youtube.com"

    def test_twitter_x_in_title(self):
        domain = extract_domain_from_title("Chrome", "Home / X")
        assert domain == "twitter.com"

    def test_reddit_subreddit(self):
        domain = extract_domain_from_title("Safari", "r/programming - cool post")
        assert domain == "reddit.com"

    def test_bilibili_chinese(self):
        domain = extract_domain_from_title("Chrome", "视频标题_哔哩哔哩bilibili")
        assert domain == "bilibili.com"

    def test_no_match(self):
        domain = extract_domain_from_title("Safari", "Google Docs - My Document — Safari")
        assert domain is None

    def test_empty_title(self):
        domain = extract_domain_from_title("Safari", "")
        assert domain is None

    def test_none_title(self):
        domain = extract_domain_from_title("Safari", None)
        assert domain is None


class TestCategorizeApp:
    def test_leisure_app_from_config(self, db, config):
        assert categorize_app("YouTube", "", config, db) == "entertainment"

    def test_work_app_from_config(self, db, config):
        assert categorize_app("VS Code", "", config, db) == "work"

    def test_user_override_from_db(self, db, config):
        set_category(db, "Slack", "work", "user_override")
        assert categorize_app("Slack", "", config, db) == "work"

    def test_user_override_beats_config(self, db, config):
        set_category(db, "YouTube", "work", "user_override")
        assert categorize_app("YouTube", "", config, db) == "work"

    def test_browser_with_leisure_domain(self, db, config):
        cat = categorize_app("Safari", "Video - YouTube — Safari", config, db)
        assert cat == "entertainment"

    def test_browser_with_work_url(self, db, config):
        cat = categorize_app("Google Chrome", "GitHub - my-repo - Google Chrome", config, db)
        assert cat == "work"

    def test_unknown_app(self, db, config):
        assert categorize_app("RandomApp", "", config, db) == "other"

    def test_browser_no_title(self, db, config):
        assert categorize_app("Safari", "", config, db) == "other"


class TestShouldTrigger:
    def test_all_conditions_met(self, db, config):
        _add_work_events(db, minutes=45)
        result = should_trigger(
            conn=db,
            config=config,
            last_notification_time=datetime.now() - timedelta(hours=2),
            daily_count=0,
            current_app="YouTube",
        )
        assert result is True

    def test_not_leisure_app(self, db, config):
        _add_work_events(db)
        result = should_trigger(
            conn=db,
            config=config,
            last_notification_time=datetime.now() - timedelta(hours=2),
            daily_count=0,
            current_app="VS Code",
        )
        assert result is False

    def test_work_time_too_short(self, db, config):
        _add_work_events(db, minutes=10)
        result = should_trigger(
            conn=db,
            config=config,
            last_notification_time=datetime.now() - timedelta(hours=2),
            daily_count=0,
            current_app="YouTube",
        )
        assert result is False

    def test_cooldown_not_expired(self, db, config):
        _add_work_events(db)
        result = should_trigger(
            conn=db,
            config=config,
            last_notification_time=datetime.now() - timedelta(minutes=30),
            daily_count=0,
            current_app="YouTube",
        )
        assert result is False

    def test_max_daily_reached(self, db, config):
        _add_work_events(db)
        result = should_trigger(
            conn=db,
            config=config,
            last_notification_time=datetime.now() - timedelta(hours=2),
            daily_count=3,
            current_app="YouTube",
        )
        assert result is False

    def test_no_prior_notification(self, db, config):
        _add_work_events(db)
        result = should_trigger(
            conn=db,
            config=config,
            last_notification_time=None,
            daily_count=0,
            current_app="YouTube",
        )
        assert result is True

    def test_browser_leisure_triggers(self, db, config):
        _add_work_events(db)
        result = should_trigger(
            conn=db,
            config=config,
            last_notification_time=datetime.now() - timedelta(hours=2),
            daily_count=0,
            current_app="Safari",
            current_title="Cool video - YouTube — Safari",
        )
        assert result is True

    def test_browser_work_does_not_trigger(self, db, config):
        _add_work_events(db)
        result = should_trigger(
            conn=db,
            config=config,
            last_notification_time=datetime.now() - timedelta(hours=2),
            daily_count=0,
            current_app="Google Chrome",
            current_title="GitHub - my-repo - Google Chrome",
        )
        assert result is False
