"""Runtime settings, all from environment variables with lab defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    return float(raw) if raw else default


def read_secret(path: str) -> str | None:
    if not path:
        return None
    try:
        with open(path) as f:
            return f.read().strip() or None
    except OSError:
        return None


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    # Default location: Round Rock / Pflugerville, TX (NWS grid EWX 161,100).
    lat: float = field(default_factory=lambda: _float("TESLADASH_LAT", 30.47))
    lon: float = field(default_factory=lambda: _float("TESLADASH_LON", -97.62))
    timezone: str = field(default_factory=lambda: os.environ.get("TESLADASH_TZ", "America/Chicago"))
    # NWS requires a User-Agent. Deliberately generic: no personal contact details.
    user_agent: str = field(
        default_factory=lambda: os.environ.get(
            "TESLADASH_USER_AGENT", "tesladash/0.1 (homelab dashboard)"
        )
    )
    weather_interval_s: int = field(default_factory=lambda: _int("TESLADASH_WEATHER_INTERVAL", 600))
    calendar_interval_s: int = field(
        default_factory=lambda: _int("TESLADASH_CALENDAR_INTERVAL", 60)
    )
    sse_keepalive_s: float = field(default_factory=lambda: _float("TESLADASH_SSE_KEEPALIVE", 15.0))
    # Spurs radio: WOAI 1200 AM (English flagship) via iHeart's stable stream URL;
    # it redirects to a tokenized CDN URL, so never pin the redirect target.
    spurs_radio_url: str = field(
        default_factory=lambda: os.environ.get(
            "TESLADASH_SPURS_RADIO_URL", "https://stream.revma.ihrhls.com/zc2361"
        )
    )
    spurs_radio_hls: str = field(
        default_factory=lambda: os.environ.get(
            "TESLADASH_SPURS_RADIO_HLS", "https://stream.revma.ihrhls.com/zc2361/hls.m3u8?hls=true"
        )
    )
    spurs_radio_name: str = field(
        default_factory=lambda: os.environ.get("TESLADASH_SPURS_RADIO_NAME", "WOAI 1200")
    )
    # Secrets, mounted as files from the `tesladash` Secret. Unset = mock calendar
    # and no enrollment (open), which is what tests and local dev use.
    ics_url_file: str = field(default_factory=lambda: os.environ.get("TESLADASH_ICS_URL_FILE", ""))
    session_key_file: str = field(
        default_factory=lambda: os.environ.get("TESLADASH_SESSION_KEY_FILE", "")
    )
    enroll_token_file: str = field(
        default_factory=lambda: os.environ.get("TESLADASH_ENROLL_TOKEN_FILE", "")
    )
    ics_interval_s: int = field(default_factory=lambda: _int("TESLADASH_ICS_INTERVAL", 300))
    bind_host: str = field(default_factory=lambda: os.environ.get("TESLADASH_HOST", "0.0.0.0"))
    bind_port: int = field(default_factory=lambda: _int("TESLADASH_PORT", 8080))
    # Pollers off = tests and local dev without network.
    pollers_enabled: bool = field(
        default_factory=lambda: os.environ.get("TESLADASH_POLLERS", "1") != "0"
    )
