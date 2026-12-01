"""San Antonio Spurs tile: last game's final until noon (Central) the day after it,
otherwise the next game. Source: ESPN's public team schedule API (no key)."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

SCHEDULE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/sa/schedule"
TEAM = "SA"


def _game(event: dict[str, Any]) -> dict[str, Any]:
    comp = event["competitions"][0]
    status = comp["status"]["type"]
    us = next(c for c in comp["competitors"] if c["team"]["abbreviation"] == TEAM)
    them = next(c for c in comp["competitors"] if c["team"]["abbreviation"] != TEAM)

    def score(c: dict[str, Any]) -> int | None:
        s = c.get("score")
        if isinstance(s, dict):
            s = s.get("value")
        return None if s is None else int(float(s))

    def logo(c: dict[str, Any]) -> str | None:
        logos = c["team"].get("logos") or []
        return logos[0]["href"] if logos else None

    return {
        "date": event["date"],
        "home": us["homeAway"] == "home",
        "opponent": them["team"]["displayName"],
        "opponent_abbr": them["team"]["abbreviation"],
        "opponent_logo": logo(them),
        "logo": logo(us),
        "score": score(us),
        "opponent_score": score(them),
        "won": us.get("winner"),
        "state": status.get("state"),  # pre | in | post
        "completed": bool(status.get("completed")),
        "detail": status.get("shortDetail") or status.get("detail"),
        "venue": (comp.get("venue") or {}).get("fullName"),
        "broadcasts": [
            b.get("media", {}).get("shortName")
            for b in comp.get("broadcasts", [])
            if b.get("media", {}).get("shortName")
        ],
    }


def pick(data: dict[str, Any], now: datetime, tz: str) -> dict[str, Any]:
    """Choose what the tile shows at `now` (aware datetime)."""
    zone = ZoneInfo(tz)
    events = sorted(data.get("events", []), key=lambda e: e["date"])
    games = [_game(e) for e in events]
    team = data.get("team", {})
    base = {"record": team.get("recordSummary"), "standing": team.get("standingSummary")}

    live = next((g for g in games if g["state"] == "in"), None)
    if live:
        return {**base, "mode": "live", "game": live}

    done = [g for g in games if g["completed"]]
    if done:
        last = done[-1]
        start_local = datetime.fromisoformat(last["date"].replace("Z", "+00:00")).astimezone(zone)
        cutoff = datetime.combine(start_local.date() + timedelta(days=1), time(12, 0), zone)
        if now < cutoff:
            return {**base, "mode": "last", "game": last}

    upcoming = next((g for g in games if not g["completed"]), None)
    if upcoming:
        return {**base, "mode": "next", "game": upcoming}
    if done:  # season over: keep showing the last result
        return {**base, "mode": "last", "game": done[-1]}
    return {**base, "mode": "none", "game": None}


async def fetch(client: httpx.AsyncClient) -> dict[str, Any]:
    r = await client.get(SCHEDULE)
    r.raise_for_status()
    return r.json()
