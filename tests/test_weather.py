import httpx
import respx

from tesladash.weather import NWS, NWSClient

POINT = {
    "properties": {
        "forecastHourly": f"{NWS}/gridpoints/EWX/161,100/forecast/hourly",
        "observationStations": f"{NWS}/gridpoints/EWX/161,100/stations",
        "relativeLocation": {"properties": {"city": "Pflugerville", "state": "TX"}},
    }
}
STATIONS = {"features": [{"properties": {"stationIdentifier": "KATT"}}]}
HOURLY = {
    "properties": {
        "periods": [
            {
                "startTime": f"2026-12-01T{h:02d}:00:00-06:00",
                "temperature": 60 + h,
                "shortForecast": "Sunny",
                "probabilityOfPrecipitation": {"value": 10},
                "windSpeed": "5 mph",
                "isDaytime": True,
                "icon": "https://api.weather.gov/icons/land/day/skc?size=small",
            }
            for h in range(14)
        ]
    }
}


def _obs(temp_c):
    return {
        "properties": {
            "textDescription": "Clear",
            "temperature": {"value": temp_c},
            "relativeHumidity": {"value": 41.6},
            "windSpeed": {"value": 16.09344},
            "timestamp": "2026-12-01T14:51:00+00:00",
            "icon": "x",
        }
    }


def _mock(obs):
    respx.get(f"{NWS}/points/30.4700,-97.6200").respond(json=POINT)
    respx.get(POINT["properties"]["observationStations"]).respond(json=STATIONS)
    respx.get(POINT["properties"]["forecastHourly"]).respond(json=HOURLY)
    respx.get(f"{NWS}/stations/KATT/observations/latest").respond(json=obs)
    respx.get(url__startswith=f"{NWS}/alerts/active").respond(
        json={
            "features": [
                {
                    "properties": {
                        "event": "Wind Advisory",
                        "headline": "h",
                        "severity": "Moderate",
                        "ends": None,
                        "expires": "2026-12-01T18:00:00-06:00",
                    }
                }
            ]
        }
    )


@respx.mock
async def test_fetch_converts_units_and_limits_hourly():
    _mock(_obs(20.0))
    async with httpx.AsyncClient() as c:
        w = await NWSClient(c, 30.47, -97.62).fetch()
    assert w["place"] == "Pflugerville, TX"
    assert w["current"]["temp_f"] == 68
    assert w["current"]["wind_mph"] == 10
    assert w["current"]["humidity"] == 42
    assert len(w["hourly"]) == 12
    assert w["alerts"][0]["event"] == "Wind Advisory"
    assert w["alerts"][0]["ends"] == "2026-12-01T18:00:00-06:00"


@respx.mock
async def test_null_observation_falls_back_to_hourly():
    _mock(_obs(None))
    async with httpx.AsyncClient() as c:
        w = await NWSClient(c, 30.47, -97.62).fetch()
    assert w["current"]["temp_f"] == 60
    assert w["current"]["wind"] == "10 mph"


@respx.mock
async def test_observation_outage_still_returns_forecast():
    _mock(_obs(1.0))
    respx.get(f"{NWS}/stations/KATT/observations/latest").respond(status_code=503)
    async with httpx.AsyncClient() as c:
        w = await NWSClient(c, 30.47, -97.62).fetch()
    assert w["current"]["temp_f"] == 60
    assert w["current"]["text"] == "Sunny"
    assert w["current"]["wind"] == "5 mph"
