"""National Weather Service (api.weather.gov) client: current conditions,
hourly forecast and active alerts for one point. No API key; UA required."""

from __future__ import annotations

from typing import Any

import httpx

NWS = "https://api.weather.gov"


def _c_to_f(c: float | None) -> float | None:
    return None if c is None else round(c * 9 / 5 + 32)


def _kmh_to_mph(v: float | None) -> float | None:
    return None if v is None else round(v / 1.609344)


class NWSClient:
    def __init__(self, client: httpx.AsyncClient, lat: float, lon: float):
        self._c = client
        self._lat = lat
        self._lon = lon
        self._point: dict[str, Any] | None = None
        self._station: str | None = None

    async def _get(self, url: str) -> dict[str, Any]:
        r = await self._c.get(url, headers={"Accept": "application/geo+json"})
        r.raise_for_status()
        return r.json()

    async def _resolve_point(self) -> dict[str, Any]:
        if self._point is None:
            data = await self._get(f"{NWS}/points/{self._lat:.4f},{self._lon:.4f}")
            self._point = data["properties"]
        return self._point

    async def _resolve_station(self) -> str:
        if self._station is None:
            point = await self._resolve_point()
            data = await self._get(point["observationStations"])
            self._station = data["features"][0]["properties"]["stationIdentifier"]
        return self._station

    async def fetch(self) -> dict[str, Any]:
        point = await self._resolve_point()
        rel = point.get("relativeLocation", {}).get("properties", {})
        place = ", ".join(x for x in (rel.get("city"), rel.get("state")) if x)

        hourly_raw = await self._get(point["forecastHourly"])
        periods = hourly_raw["properties"]["periods"][:12]
        hourly = [
            {
                "time": p["startTime"],
                "temp_f": p["temperature"],
                "short": p["shortForecast"],
                "pop": (p.get("probabilityOfPrecipitation") or {}).get("value"),
                "wind": p.get("windSpeed"),
                "is_day": p.get("isDaytime", True),
                "icon": p.get("icon"),
            }
            for p in periods
        ]

        current: dict[str, Any] = {}
        try:
            station = await self._resolve_station()
            obs = (await self._get(f"{NWS}/stations/{station}/observations/latest"))["properties"]
            current = {
                "station": station,
                "text": obs.get("textDescription") or None,
                "temp_f": _c_to_f((obs.get("temperature") or {}).get("value")),
                "humidity": (lambda v: None if v is None else round(v))(
                    (obs.get("relativeHumidity") or {}).get("value")
                ),
                "wind_mph": _kmh_to_mph((obs.get("windSpeed") or {}).get("value")),
                "observed_at": obs.get("timestamp"),
                "icon": obs.get("icon"),
            }
        except (httpx.HTTPError, KeyError, IndexError):
            current = {}

        # Stations often report nulls; fill from the first hourly period.
        if hourly:
            first = hourly[0]
            if current.get("temp_f") is None:
                current["temp_f"] = first["temp_f"]
            if not current.get("text"):
                current["text"] = first["short"]
            current.setdefault("icon", first["icon"])
        # Display string for wind: observed mph if present, else the forecast's own text.
        if current.get("wind_mph") is not None:
            current["wind"] = f"{current['wind_mph']} mph"
        elif hourly:
            current["wind"] = hourly[0]["wind"]

        alerts: list[dict[str, Any]] = []
        try:
            a = await self._get(f"{NWS}/alerts/active?point={self._lat:.4f},{self._lon:.4f}")
            alerts = [
                {
                    "event": f["properties"].get("event"),
                    "headline": f["properties"].get("headline"),
                    "severity": f["properties"].get("severity"),
                    "ends": f["properties"].get("ends") or f["properties"].get("expires"),
                }
                for f in a.get("features", [])[:3]
            ]
        except (httpx.HTTPError, KeyError):
            alerts = []

        return {
            "place": place,
            "current": current,
            "hourly": hourly,
            "alerts": alerts,
        }
