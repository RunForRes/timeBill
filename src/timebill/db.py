"""SQLite database schema and queries for timeBill."""

import sqlite3
from datetime import datetime, date
from pathlib import Path
from typing import Optional


def init_db(db_path: str) -> sqlite3.Connection:
    """Create tables and indexes. Returns a connection."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS activity_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp_start TEXT NOT NULL,
            timestamp_end TEXT NOT NULL,
            duration_seconds REAL NOT NULL,
            app_name TEXT NOT NULL,
            window_title TEXT,
            category TEXT DEFAULT 'other',
            category_source TEXT DEFAULT 'auto',
            is_afk BOOLEAN DEFAULT 0,
            UNIQUE(timestamp_start, app_name)
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_events_start
        ON activity_events(timestamp_start)
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS app_categories (
            app_name TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            source TEXT DEFAULT 'auto',
            updated_at TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn


def insert_events(conn: sqlite3.Connection, events: list[dict]) -> int:
    """Batch insert events. Skips duplicates via INSERT OR IGNORE.
    Returns number of rows actually inserted."""
    if not events:
        return 0
    cursor = conn.executemany("""
        INSERT OR IGNORE INTO activity_events
        (timestamp_start, timestamp_end, duration_seconds, app_name,
         window_title, category, category_source, is_afk)
        VALUES (:timestamp_start, :timestamp_end, :duration_seconds,
                :app_name, :window_title, :category, :category_source, :is_afk)
    """, events)
    conn.commit()
    return cursor.rowcount


def get_events_since(conn: sqlite3.Connection, since: str,
                     until: Optional[str] = None,
                     exclude_afk: bool = False) -> list[dict]:
    """Get events after a timestamp. Optionally filter AFK periods."""
    query = "SELECT * FROM activity_events WHERE timestamp_start >= ?"
    params: list = [since]
    if until:
        query += " AND timestamp_start < ?"
        params.append(until)
    if exclude_afk:
        query += " AND is_afk = 0"
    query += " ORDER BY timestamp_start"
    rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def get_work_minutes_since(conn: sqlite3.Connection, since: str) -> float:
    """Get cumulative non-AFK work minutes since a timestamp."""
    row = conn.execute("""
        SELECT COALESCE(SUM(duration_seconds), 0) as total
        FROM activity_events
        WHERE timestamp_start >= ?
          AND is_afk = 0
          AND category = 'work'
    """, (since,)).fetchone()
    return row["total"] / 60.0


def get_events_for_date(conn: sqlite3.Connection, d: date) -> list[dict]:
    """Get all events for a calendar date."""
    start = datetime(d.year, d.month, d.day).isoformat()
    end = datetime(d.year, d.month, d.day, 23, 59, 59).isoformat()
    return get_events_since(conn, start, until=end)


def get_category(conn: sqlite3.Connection, app_name: str) -> Optional[str]:
    """Look up category for an app. Returns None if not found."""
    row = conn.execute(
        "SELECT category FROM app_categories WHERE app_name = ?",
        (app_name,)
    ).fetchone()
    return row["category"] if row else None


def set_category(conn: sqlite3.Connection, app_name: str,
                 category: str, source: str = "auto") -> None:
    """Upsert category for an app."""
    conn.execute("""
        INSERT INTO app_categories (app_name, category, source, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(app_name) DO UPDATE SET
            category = excluded.category,
            source = excluded.source,
            updated_at = excluded.updated_at
    """, (app_name, category, source, datetime.now().isoformat()))
    conn.commit()
