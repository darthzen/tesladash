"""Real calendar: a Google Calendar secret iCal feed, recurring events expanded.

Produces the same snapshot shape as calendar_mock. The feed URL is a credential;
it is read from a file (Kubernetes Secret) and never logged or sent to clients.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events


def _as_local(v: date | datetime, zone: ZoneInfo) -> tuple[datetime, bool]:
    """Return (aware local datetime, is_all_day)."""
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=zone)
        return v.astimezone(zone), False
    return datetime.combine(v, time(0, 0), zone), True


def parse_window(ics: bytes | str, now: datetime, tz: str, hours: int = 24) -> list[dict]:
    """Events overlapping [start of today, now + hours] in `tz`, sorted, all-day first."""
    zone = ZoneInfo(tz)
    local_now = now.astimezone(zone)
    day_start = datetime.combine(local_now.date(), time(0, 0), zone)
    horizon = local_now + timedelta(hours=hours)

    cal = icalendar.Calendar.from_ical(ics)
    events: list[dict[str, Any]] = []
    for ev in recurring_ical_events.of(cal).between(day_start, horizon):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        if str(ev.get("TRANSP", "")).upper() == "TRANSPARENT" and "DTEND" not in ev:
            pass  # still shown; transparency only affects free/busy
        start, all_day = _as_local(ev.decoded("DTSTART"), zone)
        if "DTEND" in ev:
            end, _ = _as_local(ev.decoded("DTEND"), zone)
        elif "DURATION" in ev:
            end = start + ev.decoded("DURATION")
        else:
            end = start + (timedelta(days=1) if all_day else timedelta(0))
        if end <= day_start or start > horizon:
            continue
        events.append(
            {
                "title": str(ev.get("SUMMARY", "(no title)")),
                "start": start.isoformat(),
                "end": end.isoformat(),
                "all_day": all_day,
                "location": str(ev.get("LOCATION", "") or "").split("\n")[0][:80],
            }
        )
    events.sort(key=lambda e: (not e["all_day"], e["start"]))
    return events


def snapshot(events: list[dict], now: datetime, tz: str) -> dict:
    next_idx = None
    for i, e in enumerate(events):
        if not e["all_day"] and datetime.fromisoformat(e["end"]) > now:
            next_idx = i
            break
    return {"source": "ics", "timezone": tz, "events": events, "next_index": next_idx}
