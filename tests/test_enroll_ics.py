import logging
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from tesladash.app import RedactEnroll, create_app
from tesladash.calendar_ics import parse_window, snapshot
from tesladash.config import Settings
from tesladash.enroll import COOKIE, Enroller


def _app(tmp_path):
    (tmp_path / "k").write_text("k" * 64 + "\n")
    (tmp_path / "t").write_text("tok123\n")
    s = Settings(
        pollers_enabled=False,
        session_key_file=str(tmp_path / "k"),
        enroll_token_file=str(tmp_path / "t"),
    )
    return create_app(s)


def test_gate_blocks_until_enrolled(tmp_path):
    with TestClient(_app(tmp_path), base_url="https://testserver") as c:
        assert c.get("/").status_code == 403
        assert c.get("/api/snapshot").status_code == 403
        assert c.get("/api/probe/results").status_code == 403
        # still open: probe pages, static, config, health
        for p in ("/probe", "/screen", "/static/dash.js", "/api/config", "/healthz"):
            assert c.get(p).status_code == 200, p
        assert c.get("/enroll/wrong").status_code == 404
        r = c.get("/enroll/tok123", follow_redirects=False)
        assert r.status_code == 303 and COOKIE in r.cookies
        assert "httponly" in r.headers["set-cookie"].lower()
        assert c.get("/").status_code == 200
        assert c.get("/api/snapshot").status_code == 200
        # single use
        c2 = TestClient(c.app, base_url="https://testserver")
        assert c2.get("/enroll/tok123").status_code == 404


def test_cookie_tamper_and_expiry():
    e = Enroller("k" * 64, "t")
    good = e.mint(now=1_000)
    assert e.valid(good, now=2_000)
    exp, dev, sig = good.split(".")
    assert not e.valid(f"{exp}.{dev}x.{sig}", now=2_000)
    assert not e.valid(good, now=1_000 + 400 * 24 * 3600)
    assert Enroller(None, None).valid(None)  # unconfigured = open


def test_access_log_redacts_token():
    rec = logging.LogRecord(
        "uvicorn.access", 20, "", 0, '%s - "%s %s"', ("1.2.3.4", "GET", "/enroll/abc"), None
    )
    RedactEnroll().filter(rec)
    assert "abc" not in rec.getMessage()


ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:a
DTSTART;TZID=America/Chicago:20261101T090000
DTEND;TZID=America/Chicago:20261101T093000
RRULE:FREQ=DAILY
SUMMARY:Standup
END:VEVENT
BEGIN:VEVENT
UID:b
DTSTART;VALUE=DATE:20261201
DTEND;VALUE=DATE:20261202
SUMMARY:Holiday
END:VEVENT
BEGIN:VEVENT
UID:c
DTSTART:20261201T230000Z
DTEND:20261202T000000Z
SUMMARY:Dinner
LOCATION:Home\\nline2
END:VEVENT
BEGIN:VEVENT
UID:d
DTSTART:20261210T230000Z
DTEND:20261211T000000Z
SUMMARY:Later
END:VEVENT
END:VCALENDAR
"""


def test_ics_window_expands_recurrence_and_all_day():
    now = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)  # noon Central
    ev = parse_window(ICS, now, "America/Chicago")
    titles = [e["title"] for e in ev]
    assert titles[0] == "Holiday" and ev[0]["all_day"]
    assert titles.count("Standup") == 2  # today 9:00 (past, kept) and tomorrow 9:00
    assert "Dinner" in titles and "Later" not in titles
    dinner = next(e for e in ev if e["title"] == "Dinner")
    assert dinner["start"].startswith("2026-12-01T17:00") and dinner["location"] == "Home"
    snap = snapshot(ev, now, "America/Chicago")
    assert ev[snap["next_index"]]["title"] == "Dinner"
