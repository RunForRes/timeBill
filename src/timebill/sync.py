"""ActivityWatch → SQLite sync for timeBill."""

import logging
import socket
from datetime import datetime, timedelta, timezone
from typing import Optional

from timebill.db import insert_events, get_category, set_category

logger = logging.getLogger(__name__)


def check_aw_health(client) -> bool:
    """Check if ActivityWatch server is running."""
    try:
        client.get_buckets()
        return True
    except Exception:
        return False


def get_aw_buckets(client) -> dict[str, str]:
    """Find window and afk bucket IDs for this machine.
    Returns {"window": bucket_id, "afk": bucket_id}."""
    buckets = client.get_buckets()
    hostname = socket.gethostname()
    result = {}
    for bucket_id, info in buckets.items():
        if bucket_id.startswith("aw-watcher-window"):
            result["window"] = bucket_id
        elif bucket_id.startswith("aw-watcher-afk"):
            result["afk"] = bucket_id
    return result


def parse_window_event(aw_event) -> dict:
    """Convert an ActivityWatch window event to our schema."""
    data = aw_event.get("data", {}) if isinstance(aw_event, dict) else getattr(aw_event, "data", {})

    if isinstance(aw_event, dict):
        ts = aw_event.get("timestamp", "")
        duration = aw_event.get("duration", 0)
    else:
        ts = aw_event.timestamp if hasattr(aw_event, "timestamp") else ""
        duration = aw_event.duration if hasattr(aw_event, "duration") else 0

    if isinstance(ts, datetime):
        # Convert UTC to local time for consistent querying
        if ts.tzinfo is not None:
            ts_local = ts.astimezone()
            start = ts_local.strftime("%Y-%m-%dT%H:%M:%S")
        else:
            start = ts.isoformat()
    else:
        start = str(ts)

    if isinstance(duration, timedelta):
        duration_secs = duration.total_seconds()
    else:
        duration_secs = float(duration)

    start_dt = datetime.fromisoformat(start)
    end_dt = start_dt + timedelta(seconds=duration_secs)
    end = end_dt.strftime("%Y-%m-%dT%H:%M:%S")

    return {
        "timestamp_start": start,
        "timestamp_end": end,
        "duration_seconds": duration_secs,
        "app_name": data.get("app", "unknown"),
        "window_title": data.get("title", ""),
        "category": "other",
        "category_source": "auto",
        "is_afk": False,
    }


def parse_afk_event(aw_event) -> dict:
    """Convert an ActivityWatch AFK event to our schema."""
    data = aw_event.get("data", {}) if isinstance(aw_event, dict) else getattr(aw_event, "data", {})

    if isinstance(aw_event, dict):
        ts = aw_event.get("timestamp", "")
        duration = aw_event.get("duration", 0)
    else:
        ts = aw_event.timestamp if hasattr(aw_event, "timestamp") else ""
        duration = aw_event.duration if hasattr(aw_event, "duration") else 0

    if isinstance(ts, datetime):
        if ts.tzinfo is not None:
            ts_local = ts.astimezone()
            start = ts_local.strftime("%Y-%m-%dT%H:%M:%S")
        else:
            start = ts.isoformat()
    else:
        start = str(ts)

    if isinstance(duration, timedelta):
        duration_secs = duration.total_seconds()
    else:
        duration_secs = float(duration)

    start_dt = datetime.fromisoformat(start)
    end_dt = start_dt + timedelta(seconds=duration_secs)
    end = end_dt.strftime("%Y-%m-%dT%H:%M:%S")

    status = data.get("status", "not-afk")

    return {
        "timestamp_start": start,
        "timestamp_end": end,
        "duration_seconds": duration_secs,
        "app_name": "afk" if status == "afk" else "not-afk",
        "window_title": None,
        "category": "other",
        "category_source": "auto",
        "is_afk": status == "afk",
    }


def sync_events(client, conn, since: Optional[datetime] = None,
                config: Optional[dict] = None) -> int:
    """Poll ActivityWatch and sync events to SQLite.
    Returns number of new events inserted."""
    if since is None:
        since = datetime.now(timezone.utc) - timedelta(hours=2)

    buckets = get_aw_buckets(client)
    total_inserted = 0

    if "window" in buckets:
        try:
            aw_events = client.get_events(
                buckets["window"],
                start=since,
                end=datetime.now(timezone.utc),
            )
            parsed = []
            for ev in aw_events:
                event = parse_window_event(ev)
                # Apply known category from db
                cat = get_category(conn, event["app_name"])
                if cat:
                    event["category"] = cat
                parsed.append(event)
            total_inserted += insert_events(conn, parsed)
        except Exception as e:
            logger.warning("Failed to sync window events: %s", e)

    if "afk" in buckets:
        try:
            aw_events = client.get_events(
                buckets["afk"],
                start=since,
                end=datetime.now(timezone.utc),
            )
            parsed = [parse_afk_event(ev) for ev in aw_events]
            total_inserted += insert_events(conn, parsed)
        except Exception as e:
            logger.warning("Failed to sync AFK events: %s", e)

    return total_inserted
