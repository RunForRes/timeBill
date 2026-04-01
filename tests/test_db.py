"""Tests for timebill.db module."""

import sqlite3
from datetime import datetime, date

import pytest

from timebill.db import (
    init_db,
    insert_events,
    get_events_since,
    get_work_minutes_since,
    get_events_for_date,
    get_category,
    set_category,
)


@pytest.fixture
def db(tmp_path):
    """Create a fresh in-memory-like test database."""
    db_path = str(tmp_path / "test.db")
    conn = init_db(db_path)
    yield conn
    conn.close()


def _make_event(start="2026-03-31T09:00:00", end="2026-03-31T09:30:00",
                duration=1800.0, app="VS Code", title="main.py",
                category="work", source="auto", is_afk=False):
    return {
        "timestamp_start": start,
        "timestamp_end": end,
        "duration_seconds": duration,
        "app_name": app,
        "window_title": title,
        "category": category,
        "category_source": source,
        "is_afk": is_afk,
    }


class TestInitDb:
    def test_creates_tables(self, db):
        tables = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        names = {r["name"] for r in tables}
        assert "activity_events" in names
        assert "app_categories" in names

    def test_creates_index(self, db):
        indexes = db.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
        ).fetchall()
        names = {r["name"] for r in indexes}
        assert "idx_events_start" in names

    def test_idempotent(self, tmp_path):
        db_path = str(tmp_path / "test.db")
        conn1 = init_db(db_path)
        conn1.close()
        conn2 = init_db(db_path)
        conn2.close()


class TestInsertEvents:
    def test_insert_single_event(self, db):
        count = insert_events(db, [_make_event()])
        assert count == 1

    def test_insert_multiple_events(self, db):
        events = [
            _make_event(start="2026-03-31T09:00:00", app="VS Code"),
            _make_event(start="2026-03-31T09:30:00", app="Terminal"),
        ]
        count = insert_events(db, events)
        assert count == 2

    def test_dedup_on_same_timestamp_and_app(self, db):
        event = _make_event()
        insert_events(db, [event])
        count = insert_events(db, [event])
        assert count == 0
        total = db.execute("SELECT COUNT(*) as c FROM activity_events").fetchone()
        assert total["c"] == 1

    def test_empty_list_returns_zero(self, db):
        count = insert_events(db, [])
        assert count == 0

    def test_same_timestamp_different_app_allowed(self, db):
        events = [
            _make_event(start="2026-03-31T09:00:00", app="VS Code"),
            _make_event(start="2026-03-31T09:00:00", app="Terminal"),
        ]
        count = insert_events(db, events)
        assert count == 2


class TestGetEventsSince:
    def test_returns_events_after_timestamp(self, db):
        insert_events(db, [
            _make_event(start="2026-03-31T08:00:00", app="Early"),
            _make_event(start="2026-03-31T10:00:00", app="Late"),
        ])
        results = get_events_since(db, "2026-03-31T09:00:00")
        assert len(results) == 1
        assert results[0]["app_name"] == "Late"

    def test_exclude_afk(self, db):
        insert_events(db, [
            _make_event(start="2026-03-31T10:00:00", app="Work", is_afk=False),
            _make_event(start="2026-03-31T10:05:00", app="AFK", is_afk=True),
        ])
        results = get_events_since(db, "2026-03-31T09:00:00", exclude_afk=True)
        assert len(results) == 1
        assert results[0]["app_name"] == "Work"

    def test_until_filter(self, db):
        insert_events(db, [
            _make_event(start="2026-03-31T10:00:00", app="In"),
            _make_event(start="2026-03-31T12:00:00", app="Out"),
        ])
        results = get_events_since(db, "2026-03-31T09:00:00",
                                   until="2026-03-31T11:00:00")
        assert len(results) == 1
        assert results[0]["app_name"] == "In"

    def test_empty_result(self, db):
        results = get_events_since(db, "2026-03-31T09:00:00")
        assert results == []


class TestGetWorkMinutes:
    def test_sums_work_duration(self, db):
        insert_events(db, [
            _make_event(start="2026-03-31T09:00:00", duration=1800.0,
                        category="work", is_afk=False),
            _make_event(start="2026-03-31T09:30:00", duration=900.0,
                        app="Slack", category="work", is_afk=False),
        ])
        minutes = get_work_minutes_since(db, "2026-03-31T08:00:00")
        assert minutes == 45.0  # 1800 + 900 = 2700s = 45min

    def test_excludes_afk(self, db):
        insert_events(db, [
            _make_event(start="2026-03-31T09:00:00", duration=1800.0,
                        category="work", is_afk=False),
            _make_event(start="2026-03-31T09:30:00", duration=600.0,
                        app="AFK", category="work", is_afk=True),
        ])
        minutes = get_work_minutes_since(db, "2026-03-31T08:00:00")
        assert minutes == 30.0

    def test_excludes_non_work(self, db):
        insert_events(db, [
            _make_event(start="2026-03-31T09:00:00", duration=1800.0,
                        category="work"),
            _make_event(start="2026-03-31T09:30:00", duration=1800.0,
                        app="YouTube", category="entertainment"),
        ])
        minutes = get_work_minutes_since(db, "2026-03-31T08:00:00")
        assert minutes == 30.0

    def test_zero_when_empty(self, db):
        minutes = get_work_minutes_since(db, "2026-03-31T08:00:00")
        assert minutes == 0.0


class TestCategories:
    def test_set_and_get(self, db):
        set_category(db, "VS Code", "work")
        assert get_category(db, "VS Code") == "work"

    def test_get_missing_returns_none(self, db):
        assert get_category(db, "Unknown App") is None

    def test_upsert_updates_existing(self, db):
        set_category(db, "Slack", "social")
        set_category(db, "Slack", "work", source="user_override")
        assert get_category(db, "Slack") == "work"


class TestGetEventsForDate:
    def test_filters_by_date(self, db):
        insert_events(db, [
            _make_event(start="2026-03-30T10:00:00", app="Yesterday"),
            _make_event(start="2026-03-31T10:00:00", app="Today"),
            _make_event(start="2026-04-01T10:00:00", app="Tomorrow"),
        ])
        results = get_events_for_date(db, date(2026, 3, 31))
        assert len(results) == 1
        assert results[0]["app_name"] == "Today"
