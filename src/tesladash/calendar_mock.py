"""Mock calendar for v1.

Events are laid out relative to the current local day so the tile always has a
realistic mix: some already past, one in progress or imminent, the rest of the
next 24 hours. Replace with an ICS reader later; the output shape stays.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

# (start hour, start minute, duration minutes, title, location)
_DAY_TEMPLATE: list[tuple[int, int, int, str, str]] = [
    (7, 30, 30, "Morning errand", ""),
    (9, 0, 30, "Team standup", "Video call"),
    (10, 30, 60, "Customer call", "Video call"),
    (12, 0, 60, "Lunch", ""),
    (14, 0, 45, "Review meeting", "Video call"),
    (16, 30, 180, "Delivery shift", ""),
    (20, 0, 90, "Studio session", "Home"),
]


def events_window(now: datetime, tz: str, hours: int = 24) -> list[dict]:
    """Return mock events overlapping [start of today, now + hours], sorted by start."""
    zone = ZoneInfo(tz)
    local_now = now.astimezone(zone)
    today = local_now.date()
    horizon = local_now + timedelta(hours=hours)

    events: list[dict] = []
    for day_offset in (0, 1):
        day = today + timedelta(days=day_offset)
        events.append(
            {
                "title": "Mock calendar (ICS not wired yet)",
                "start": datetime.combine(day, time(0, 0), zone).isoformat(),
                "end": datetime.combine(day + timedelta(days=1), time(0, 0), zone).isoformat(),
                "all_day": True,
                "location": "",
            }
        )
        for hh, mm, dur, title, loc in _DAY_TEMPLATE:
            start = datetime.combine(day, time(hh, mm), zone)
            end = start + timedelta(minutes=dur)
            if end <= datetime.combine(today, time(0, 0), zone) or start > horizon:
                continue
            events.append(
                {
                    "title": title,
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "all_day": False,
                    "location": loc,
                }
            )

    events = [e for e in events if datetime.fromisoformat(e["start"]) <= horizon]
    events.sort(key=lambda e: (not e["all_day"], e["start"]))
    return events


def calendar_snapshot(now: datetime, tz: str) -> dict:
    events = events_window(now, tz)
    next_idx = None
    for i, e in enumerate(events):
        if not e["all_day"] and datetime.fromisoformat(e["end"]) > now:
            next_idx = i
            break
    return {"source": "mock", "timezone": tz, "events": events, "next_index": next_idx}
