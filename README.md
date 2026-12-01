# tesladash

A one-page, glanceable dashboard for the Tesla in-car browser: calendar,
weather and animated radar, dark theme, sized for the centre screen.

- **Backend:** FastAPI. Background tasks poll each source and cache in memory.
  `/api/snapshot` (JSON) and `/api/stream` (server-sent events, `snapshot`
  events on change and a `ping` every 15 s).
- **Frontend:** static HTML/JS/CSS, no framework. Keeps the last snapshot in
  `localStorage` and a service-worker shell cache, so a dropped LTE link or a
  reload with no signal still shows last-known data with a "last updated" stamp.
  A watchdog reconnects half-open streams.
- **Calendar:** mocked in v1 (`calendar_mock.py`); the output shape is what an
  ICS reader will produce later.
- **Weather:** api.weather.gov (current obs, 12 h hourly, active alerts).
- **Radar:** RainViewer frames on Leaflet (vendored, lazy-loaded), Esri dark-gray canvas basemap (keyless).

## Tesla browser probe

`/probe` runs ~115 capability checks (display, JS/CSS features, storage
persistence, SSE/WebSocket through Cloudflare, WebGL, codecs, speech, mic,
geolocation, wake lock, fullscreen …). Results auto-post to `/api/probe` after
26 s; read them back at `/api/probe/results` or in the pod log (`PROBE` lines).
Buttons run the tests that need a tap.

**Drive monitor:** `/probe?monitor=1` (or the button) posts a heartbeat every
minute and on every visibility change: visible/hidden, online, connection type,
position, speed. Leave it open parked, then drive; `/api/probe/heartbeats`
shows whether the browser keeps running and connected in motion.

## Develop

```bash
uv venv -p 3.13 .venv && uv pip install -p .venv -e '.[dev]'
.venv/bin/ruff check src tests && .venv/bin/pytest
TESLADASH_POLLERS=1 .venv/bin/tesladash   # http://localhost:8080
```

Settings are environment variables; see `src/tesladash/config.py`
(`TESLADASH_LAT`, `TESLADASH_LON`, `TESLADASH_TZ`, intervals, `TESLADASH_POLLERS=0`).

## Image

Built in-cluster by kaniko from this repo's `Dockerfile` (SUSE BCI Python base)
and pushed to `registry.ash4d.com/ash4d-lab/tesladash:<version>`. Deployed by
Fleet from `lab-fleet/31-tesladash`.

Leaflet 1.9.4 is vendored under `src/tesladash/static/vendor/` (BSD-2-Clause).
