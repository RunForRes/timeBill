"""Tests for timebill.sync module."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from timebill.db import init_db, get_events_since, set_category
from timebill.sync import (
    check_aw_health,
    get_aw_buckets,
    parse_window_event,
    parse_afk_event,
    sync_events,
)


@pytest.fixture
def db(tmp_path):
    conn = init_db(str(tmp_path / "test.db"))
    yield conn
    conn.close()


@pytest.fixture
def mock_client():
    client = MagicMock()
    client.get_buckets.return_value = {
        "aw-watcher-window_myhost": {"type": "test"},
        "aw-watcher-afk_myhost": {"type": "test"},
    }
    return client


class TestCheckAwHealth:
    def test_healthy(self, mock_client):
        assert check_aw_health(mock_client) is True

    def test_unhealthy(self, mock_client):
        mock_client.get_buckets.side_effect = ConnectionError("refused")
        assert check_aw_health(mock_client) is False


class TestGetAwBuckets:
    def test_finds_buckets(self, mock_client):
        result = get_aw_buckets(mock_client)
        assert "window" in result
        assert "afk" in result

    def test_missing_buckets(self, mock_client):
        mock_client.get_buckets.return_value = {}
        result = get_aw_buckets(mock_client)
        assert "window" not in result
        assert "afk" not in result


class TestParseWindowEvent:
    def test_dict_format(self):
        aw_event = {
            "timestamp": "2026-03-31T09:00:00+00:00",
            "duration": 300.0,
            "data": {"app": "VS Code", "title": "main.py - timeBill"},
        }
        result = parse_window_event(aw_event)
        assert result["app_name"] == "VS Code"
        assert result["window_title"] == "main.py - timeBill"
        assert result["duration_seconds"] == 300.0
        assert result["is_afk"] is False
        assert "2026-03-31T09:00:00" in result["timestamp_start"]

    def test_missing_data_fields(self):
        aw_event = {
            "timestamp": "2026-03-31T09:00:00+00:00",
            "duration": 60.0,
            "data": {},
        }
        result = parse_window_event(aw_event)
        assert result["app_name"] == "unknown"
        assert result["window_title"] == ""

    def test_timedelta_duration(self):
        aw_event = {
            "timestamp": "2026-03-31T09:00:00+00:00",
            "duration": timedelta(minutes=5),
            "data": {"app": "Terminal", "title": "zsh"},
        }
        result = parse_window_event(aw_event)
        assert result["duration_seconds"] == 300.0


class TestParseAfkEvent:
    def test_afk_status(self):
        aw_event = {
            "timestamp": "2026-03-31T10:00:00+00:00",
            "duration": 180.0,
            "data": {"status": "afk"},
        }
        result = parse_afk_event(aw_event)
        assert result["is_afk"] is True
        assert result["app_name"] == "afk"

    def test_not_afk_status(self):
        aw_event = {
            "timestamp": "2026-03-31T10:00:00+00:00",
            "duration": 600.0,
            "data": {"status": "not-afk"},
        }
        result = parse_afk_event(aw_event)
        assert result["is_afk"] is False
        assert result["app_name"] == "not-afk"


class TestSyncEvents:
    def test_syncs_window_events(self, db, mock_client):
        mock_client.get_events.return_value = [
            {
                "timestamp": "2026-03-31T09:00:00+00:00",
                "duration": 300.0,
                "data": {"app": "VS Code", "title": "main.py"},
            }
        ]
        count = sync_events(mock_client, db)
        assert count >= 1
        events = get_events_since(db, "2026-03-31T00:00:00")
        assert any(e["app_name"] == "VS Code" for e in events)

    def test_applies_known_categories(self, db, mock_client):
        set_category(db, "VS Code", "work")
        mock_client.get_events.return_value = [
            {
                "timestamp": "2026-03-31T09:00:00+00:00",
                "duration": 300.0,
                "data": {"app": "VS Code", "title": "main.py"},
            }
        ]
        sync_events(mock_client, db)
        events = get_events_since(db, "2026-03-31T00:00:00")
        vscode = [e for e in events if e["app_name"] == "VS Code"]
        assert vscode[0]["category"] == "work"

    def test_handles_empty_events(self, db, mock_client):
        mock_client.get_events.return_value = []
        count = sync_events(mock_client, db)
        assert count == 0

    def test_handles_connection_error(self, db, mock_client):
        mock_client.get_events.side_effect = ConnectionError("refused")
        count = sync_events(mock_client, db)
        assert count == 0

    def test_incremental_sync_no_duplicates(self, db, mock_client):
        event = {
            "timestamp": "2026-03-31T09:00:00+00:00",
            "duration": 300.0,
            "data": {"app": "VS Code", "title": "main.py"},
        }
        mock_client.get_events.return_value = [event]
        sync_events(mock_client, db)
        sync_events(mock_client, db)
        events = get_events_since(db, "2026-03-31T00:00:00")
        vscode = [e for e in events if e["app_name"] == "VS Code"]
        assert len(vscode) == 1
