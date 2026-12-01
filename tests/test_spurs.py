from datetime import UTC, datetime

from tesladash.spurs import pick

TZ = "America/Chicago"


def _ev(date, state, completed, sa_score=None, opp_score=None, sa_home=False, won=None):
    def comp(abbr, home, score, winner):
        return {
            "homeAway": "home" if home else "away",
            "team": {
                "abbreviation": abbr,
                "displayName": abbr + " Team",
                "logos": [{"href": f"https://logo/{abbr}.png"}],
            },
            "score": None if score is None else {"value": float(score), "displayValue": str(score)},
            "winner": winner,
        }

    return {
        "date": date,
        "competitions": [
            {
                "status": {"type": {"state": state, "completed": completed, "shortDetail": "x"}},
                "competitors": [
                    comp("SA", sa_home, sa_score, won),
                    comp("MIL", not sa_home, opp_score, None if won is None else not won),
                ],
                "venue": {"fullName": "Arena"},
                "broadcasts": [{"media": {"shortName": "FDSSW"}}],
            }
        ],
    }


DATA = {
    "team": {"recordSummary": "17-5", "standingSummary": "1st in Southwest Division"},
    "events": [
        # Nov 30, 7:00 PM Central (01:00Z Dec 1): lost 125-132
        _ev("2026-12-01T01:00Z", "post", True, 125, 132, won=False),
        # Dec 2, 7:00 PM Central
        _ev("2026-12-03T01:00Z", "pre", False, sa_home=True),
    ],
}


def test_last_game_shown_until_noon_next_day():
    snap = pick(DATA, datetime(2026, 12, 1, 17, 59, tzinfo=UTC), TZ)  # 11:59 AM Central Dec 1
    assert snap["mode"] == "last"
    g = snap["game"]
    assert (g["score"], g["opponent_score"], g["won"], g["home"]) == (125, 132, False, False)
    assert snap["record"] == "17-5"


def test_next_game_from_noon_next_day():
    snap = pick(DATA, datetime(2026, 12, 1, 18, 0, tzinfo=UTC), TZ)  # 12:00 PM Central Dec 1
    assert snap["mode"] == "next"
    assert snap["game"]["home"] is True and snap["game"]["opponent_abbr"] == "MIL"


def test_live_game_wins():
    data = {**DATA, "events": [*DATA["events"][:1], _ev("2026-12-03T01:00Z", "in", False, 50, 48)]}
    assert pick(data, datetime(2026, 12, 3, 2, 0, tzinfo=UTC), TZ)["mode"] == "live"


def test_season_over_keeps_last_result():
    data = {**DATA, "events": DATA["events"][:1]}
    assert pick(data, datetime(2027, 6, 1, tzinfo=UTC), TZ)["mode"] == "last"
