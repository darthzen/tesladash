from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from tesladash.calendar_mock import calendar_snapshot, events_window

TZ = "America/Chicago"


def test_events_sorted_and_within_horizon():
    now = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)  # 09:00 Central
    events = events_window(now, TZ)
    timed = [e for e in events if not e["all_day"]]
    starts = [e["start"] for e in timed]
    assert starts == sorted(starts)
    horizon = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)
    assert all(datetime.fromisoformat(e["start"]) <= horizon for e in events)


def test_times_are_central():
    now = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
    for e in events_window(now, TZ):
        assert datetime.fromisoformat(e["start"]).utcoffset() == ZoneInfo(TZ).utcoffset(
            datetime(2026, 12, 1)
        )


def test_next_index_points_at_first_unfinished_timed_event():
    now = datetime(2026, 12, 1, 15, 10, tzinfo=UTC)  # 09:10 Central, standup in progress
    snap = calendar_snapshot(now, TZ)
    nxt = snap["events"][snap["next_index"]]
    assert nxt["title"] == "Team standup"
    assert snap["source"] == "mock"


def test_late_evening_rolls_into_tomorrow():
    now = datetime(2026, 12, 2, 4, 0, tzinfo=UTC)  # 22:00 Central on Dec 1
    snap = calendar_snapshot(now, TZ)
    nxt = snap["events"][snap["next_index"]]
    assert datetime.fromisoformat(nxt["start"]).astimezone(ZoneInfo(TZ)).day == 2
