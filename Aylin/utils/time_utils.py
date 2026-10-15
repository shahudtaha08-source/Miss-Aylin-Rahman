"""Timezone-aware time utilities."""

from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo


def get_local_now(timezone: str = "Asia/Karachi") -> datetime:
    """Return current datetime in configured timezone."""
    return datetime.now(ZoneInfo(timezone))


def is_quiet_hours(
    timezone: str = "Asia/Karachi",
    quiet_start: time = time(1, 0),
    quiet_end: time = time(7, 0),
) -> bool:
    """Check if current time falls within quiet hours (no proactive messages)."""
    now = get_local_now(timezone).time()
    if quiet_start <= quiet_end:
        return quiet_start <= now < quiet_end
    return now >= quiet_start or now < quiet_end
