"""tesladash: FastAPI backend.

Background tasks poll each source on a timer and write into one in-memory
snapshot. Clients get the snapshot as JSON (/api/snapshot) or pushed over
server-sent events (/api/stream). /probe is a capability test page for the
Tesla browser; its results land at /api/probe and in the pod log.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections import deque
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from importlib.resources import files
from typing import Any

import httpx
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles

from . import __version__, calendar_ics, spurs
from .calendar_mock import calendar_snapshot
from .config import Settings, read_secret
from .enroll import COOKIE, LIFETIME_S, Enroller
from .weather import NWSClient

log = logging.getLogger("tesladash")

STATIC_DIR = files("tesladash") / "static"
NOT_ENROLLED = (
    "<!doctype html><meta name=viewport content='width=device-width'>"
    "<body style='background:#07090c;color:#8a96a6;font:20px system-ui;padding:3em'>"
    "This dashboard only opens in an enrolled browser.</body>"
)
PROBE_MAX_BYTES = 64 * 1024


class State:
    """One snapshot, a version counter, and a condition SSE readers wait on."""

    def __init__(self) -> None:
        self.data: dict[str, Any] = {
            "calendar": None,
            "weather": None,
            "spurs": None,
            "errors": {},
            "updated": {},
        }
        self.version = 0
        self.cond = asyncio.Condition()

    async def put(self, key: str, value: Any) -> None:
        async with self.cond:
            self.data[key] = value
            self.data["updated"][key] = datetime.now(UTC).isoformat()
            self.data["errors"].pop(key, None)
            self.version += 1
            self.cond.notify_all()

    async def error(self, key: str, message: str) -> None:
        async with self.cond:
            self.data["errors"][key] = {
                "message": message,
                "at": datetime.now(UTC).isoformat(),
            }
            self.version += 1
            self.cond.notify_all()

    def snapshot(self) -> dict[str, Any]:
        return {
            **self.data,
            "version": self.version,
            "server_time": datetime.now(UTC).isoformat(),
            "app_version": __version__,
        }


async def _calendar_loop(state: State, s: Settings) -> None:
    ics_url = read_secret(s.ics_url_file)
    if not ics_url:
        while True:
            try:
                await state.put("calendar", calendar_snapshot(datetime.now(UTC), s.timezone))
            except Exception as exc:  # keep last-known data on any failure
                log.exception("calendar poll failed")
                await state.error("calendar", str(exc))
            await asyncio.sleep(s.calendar_interval_s)

    # Real feed. The URL is a credential: never put it in a log line or an error.
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        while True:
            try:
                r = await client.get(ics_url)
                if r.status_code != 200:
                    raise RuntimeError(f"calendar feed returned HTTP {r.status_code}")
                events = await asyncio.to_thread(
                    calendar_ics.parse_window, r.content, datetime.now(UTC), s.timezone
                )
                await state.put(
                    "calendar", calendar_ics.snapshot(events, datetime.now(UTC), s.timezone)
                )
            except Exception as exc:
                msg = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
                log.warning("calendar feed failed: %s", msg)
                await state.error("calendar", msg)
            await asyncio.sleep(s.ics_interval_s)


async def _weather_loop(state: State, s: Settings) -> None:
    async with httpx.AsyncClient(
        timeout=20, headers={"User-Agent": s.user_agent}, follow_redirects=True
    ) as client:
        nws = NWSClient(client, s.lat, s.lon)
        while True:
            try:
                await state.put("weather", await nws.fetch())
            except Exception as exc:
                log.warning("weather poll failed: %s", exc)
                await state.error("weather", str(exc))
                await asyncio.sleep(min(60, s.weather_interval_s))
                continue
            await asyncio.sleep(s.weather_interval_s)


async def _spurs_loop(state: State, s: Settings) -> None:
    """Re-pick every minute (the noon cutoff moves without new data); refetch every
    10 min, or every minute while a game is live."""
    raw: dict | None = None
    fetched = 0.0
    async with httpx.AsyncClient(
        timeout=20, headers={"User-Agent": s.user_agent}, follow_redirects=True
    ) as client:
        while True:
            live = bool(state.data.get("spurs") and state.data["spurs"].get("mode") == "live")
            try:
                if raw is None or time.monotonic() - fetched > (60 if live else 600):
                    raw = await spurs.fetch(client)
                    fetched = time.monotonic()
                picked = spurs.pick(raw, datetime.now(UTC), s.timezone)
                if picked != state.data.get("spurs"):
                    await state.put("spurs", picked)
            except Exception as exc:
                log.warning("spurs poll failed: %s", exc)
                await state.error("spurs", str(exc))
            await asyncio.sleep(60)


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or Settings()
    state = State()
    probes: deque[dict[str, Any]] = deque(maxlen=50)
    heartbeats: deque[dict[str, Any]] = deque(maxlen=2000)  # ~33 h at one per minute

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.loop = asyncio.get_running_loop()
        tasks: list[asyncio.Task] = []
        if s.pollers_enabled:
            tasks = [
                asyncio.create_task(_calendar_loop(state, s)),
                asyncio.create_task(_weather_loop(state, s)),
                asyncio.create_task(_spurs_loop(state, s)),
            ]
        yield
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await t

    enroller = Enroller(read_secret(s.session_key_file), read_secret(s.enroll_token_file))
    protected = {"/", "/api/snapshot", "/api/stream", "/api/probe/results", "/api/probe/heartbeats"}

    app = FastAPI(
        title="tesladash", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None
    )
    app.state.dash = state
    app.state.probes = probes
    app.state.settings = s

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config")
    async def config() -> dict[str, Any]:
        return {
            "lat": s.lat,
            "lon": s.lon,
            "timezone": s.timezone,
            "version": __version__,
            "spurs_radio": {
                "url": s.spurs_radio_url,
                "hls": s.spurs_radio_hls,
                "name": s.spurs_radio_name,
            },
        }

    @app.get("/api/snapshot")
    async def snapshot() -> JSONResponse:
        return JSONResponse(state.snapshot(), headers={"Cache-Control": "no-store"})

    @app.get("/api/stream")
    async def stream(request: Request) -> StreamingResponse:
        async def gen() -> AsyncIterator[str]:
            # retry: reconnect delay hint for EventSource, in ms.
            yield "retry: 5000\n\n"
            seen = -1
            while True:
                if await request.is_disconnected():
                    return
                if state.version != seen:
                    seen = state.version
                    yield f"event: snapshot\ndata: {json.dumps(state.snapshot())}\n\n"
                    continue
                async with state.cond:
                    try:
                        await asyncio.wait_for(
                            state.cond.wait_for(lambda seen=seen: state.version != seen),
                            timeout=s.sse_keepalive_s,
                        )
                    except TimeoutError:
                        # Keeps Cloudflare and the car's LTE NAT from idling out. A named
                        # event, not an SSE comment, so the page's watchdog can see it.
                        yield f"event: ping\ndata: {int(time.time())}\n\n"

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
        )

    # ---- Tesla browser capability probe -------------------------------------------------

    @app.post("/api/probe")
    async def probe_post(request: Request) -> JSONResponse:
        body = await request.body()
        if len(body) > PROBE_MAX_BYTES:
            return JSONResponse({"error": "too large"}, status_code=413)
        try:
            results = json.loads(body)
        except json.JSONDecodeError:
            return JSONResponse({"error": "invalid json"}, status_code=400)
        entry = {
            "received_at": datetime.now(UTC).isoformat(),
            "user_agent": request.headers.get("user-agent"),
            "cf_ipcountry": request.headers.get("cf-ipcountry"),
            "results": results,
        }
        probes.append(entry)
        log.info("PROBE %s", json.dumps(entry, separators=(",", ":")))
        return JSONResponse({"stored": True, "count": len(probes)})

    @app.get("/api/probe/results")
    async def probe_results() -> JSONResponse:
        return JSONResponse(list(probes), headers={"Cache-Control": "no-store"})

    @app.post("/api/probe/heartbeat")
    async def probe_heartbeat(request: Request) -> JSONResponse:
        """Small periodic beacon from /probe?monitor=1: is the page alive, visible,
        connected, and where — answers 'does the browser keep running while driving'."""
        body = await request.body()
        if len(body) > 4096:
            return JSONResponse({"error": "too large"}, status_code=413)
        try:
            beat = json.loads(body)
        except json.JSONDecodeError:
            return JSONResponse({"error": "invalid json"}, status_code=400)
        entry = {"received_at": datetime.now(UTC).isoformat(), **beat}
        heartbeats.append(entry)
        log.info("HEARTBEAT %s", json.dumps(entry, separators=(",", ":")))
        return JSONResponse({"stored": True})

    @app.get("/api/probe/heartbeats")
    async def probe_heartbeats() -> JSONResponse:
        return JSONResponse(list(heartbeats), headers={"Cache-Control": "no-store"})

    @app.get("/api/probe/echo")
    async def probe_echo(request: Request) -> dict[str, Any]:
        """Echo request headers so the probe can see what reaches the origin."""
        keep = {
            "user-agent",
            "accept",
            "accept-language",
            "accept-encoding",
            "cf-ipcountry",
            "cf-connecting-ip",
            "sec-ch-ua",
            "sec-ch-ua-platform",
            "sec-ch-ua-mobile",
            "save-data",
            "ect",
            "downlink",
            "rtt",
        }
        return {k: v for k, v in request.headers.items() if k in keep}

    @app.websocket("/api/probe/ws")
    async def probe_ws(ws: WebSocket) -> None:
        await ws.accept()
        try:
            while True:
                await ws.send_text(await ws.receive_text())
        except WebSocketDisconnect:
            return

    # ---- pages ---------------------------------------------------------------------------

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(str(STATIC_DIR / "index.html"), headers={"Cache-Control": "no-cache"})

    @app.get("/probe")
    async def probe_page() -> FileResponse:
        return FileResponse(str(STATIC_DIR / "probe.html"), headers={"Cache-Control": "no-cache"})

    @app.get("/screen")
    async def screen_page() -> FileResponse:
        # Viewport-measuring page for photographing split and expanded views.
        return FileResponse(str(STATIC_DIR / "screen.html"), headers={"Cache-Control": "no-store"})

    @app.get("/sw.js")
    async def service_worker() -> FileResponse:
        # Served from the root so its scope covers the whole site.
        return FileResponse(
            str(STATIC_DIR / "sw.js"),
            media_type="text/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/favicon.ico")
    async def favicon() -> Response:
        return Response(status_code=204)

    @app.middleware("http")
    async def device_gate(request: Request, call_next):
        # Calendar and probe data are for the enrolled browser (the car) only.
        if request.url.path in protected and not enroller.valid(request.cookies.get(COOKIE)):
            if request.url.path == "/":
                return HTMLResponse(
                    NOT_ENROLLED, status_code=403, headers={"Cache-Control": "no-store"}
                )
            return JSONResponse({"error": "not enrolled"}, status_code=403)
        return await call_next(request)

    @app.get("/enroll/{token}")
    async def enroll(token: str) -> Response:
        cookie = enroller.redeem(token)
        if cookie is None:
            return JSONResponse({"error": "not found"}, status_code=404)
        log.info("ENROLL a browser was enrolled")
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(
            COOKIE, cookie, max_age=LIFETIME_S, httponly=True, secure=True, samesite="lax", path="/"
        )
        return resp

    @app.middleware("http")
    async def static_revalidate(request: Request, call_next):
        # Cloudflare edge-caches .js/.css by extension when the origin is silent,
        # which would pin the car to a stale front end after a deploy. no-cache
        # = always revalidate (ETag / Last-Modified make that a cheap 304).
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app


class RedactEnroll(logging.Filter):
    """The enrollment token is in the URL path; keep it out of the access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                "/enroll/[redacted]" if isinstance(x, str) and x.startswith("/enroll/") else x
                for x in record.args
            )
        return True


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # httpx logs full request URLs at INFO; the calendar URL is a secret.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").addFilter(RedactEnroll())
    s = Settings()
    uvicorn.run(
        create_app(s),
        host=s.bind_host,
        port=s.bind_port,
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_level="info",
    )


if __name__ == "__main__":
    main()
