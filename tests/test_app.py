import asyncio
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from tesladash.app import PROBE_MAX_BYTES, create_app
from tesladash.config import Settings


def _settings(**kw):
    return Settings(pollers_enabled=False, sse_keepalive_s=kw.pop("sse_keepalive_s", 0.5), **kw)


@pytest.fixture
def client():
    with TestClient(create_app(_settings())) as c:
        yield c


def test_health_and_pages(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    for path in ("/", "/probe", "/screen"):
        r = client.get(path)
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert client.get("/screen").headers["cache-control"] == "no-store"
    assert "<title>Tesla Screen Probe</title>" in client.get("/screen").text
    sw = client.get("/sw.js")
    assert sw.status_code == 200 and "javascript" in sw.headers["content-type"]
    leaflet = client.get("/static/vendor/leaflet.js")
    assert leaflet.status_code == 200 and leaflet.headers["cache-control"] == "no-cache"


def test_config_carries_radio(client):
    r = client.get("/api/config").json()["spurs_radio"]
    assert r["url"].startswith("https://") and r["name"]


def test_snapshot_shape(client):
    s = client.get("/api/snapshot").json()
    assert {"calendar", "weather", "errors", "updated", "version", "server_time"} <= s.keys()
    assert client.get("/api/snapshot").headers["cache-control"] == "no-store"


def test_state_error_keeps_last_known_data():
    app = create_app(_settings())
    state = app.state.dash

    async def go():
        await state.put("weather", {"place": "X"})
        await state.error("weather", "boom")

    asyncio.run(go())
    snap = state.snapshot()
    assert snap["weather"] == {"place": "X"}
    assert snap["errors"]["weather"]["message"] == "boom"


def test_probe_roundtrip(client):
    r = client.post(
        "/api/probe",
        json={"label": "auto", "results": {"Display": {"dpr": 1}}},
        headers={"User-Agent": "Mozilla/5.0 Tesla/2026.44"},
    )
    assert r.json() == {"stored": True, "count": 1}
    got = client.get("/api/probe/results").json()
    assert got[0]["user_agent"].endswith("Tesla/2026.44")
    assert got[0]["results"]["results"]["Display"]["dpr"] == 1


def test_probe_rejects_bad_input(client):
    assert client.post("/api/probe", content=b"{not json").status_code == 400
    big = json.dumps({"x": "a" * (PROBE_MAX_BYTES + 1)})
    assert client.post("/api/probe", content=big).status_code == 413


def test_heartbeats(client):
    client.post("/api/probe/heartbeat", json={"session": "s", "seq": 1, "visibility": "visible"})
    beats = client.get("/api/probe/heartbeats").json()
    assert beats[0]["seq"] == 1 and "received_at" in beats[0]
    assert client.post("/api/probe/heartbeat", content=b"x" * 5000).status_code == 413


def test_echo_and_websocket(client):
    assert client.get("/api/probe/echo", headers={"Save-Data": "on"}).json()["save-data"] == "on"
    with client.websocket_connect("/api/probe/ws") as ws:
        ws.send_text("ping")
        assert ws.receive_text() == "ping"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def live_server():
    port = _free_port()
    app = create_app(_settings(sse_keepalive_s=0.5))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield app, f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(5)


def test_sse_sends_snapshot_ping_and_updates(live_server):
    app, base = live_server
    events: list[tuple[str, str]] = []
    with httpx.stream("GET", f"{base}/api/stream", timeout=5) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        name = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: ") and name:
                events.append((name, line[6:]))
                if name == "ping":
                    # push an update from the server side; it must arrive on this stream
                    fut = asyncio.run_coroutine_threadsafe(
                        app.state.dash.put("calendar", {"events": []}), app.state.loop
                    )
                    fut.result(2)
                if name == "snapshot" and json.loads(line[6:])["calendar"] is not None:
                    break
                name = None
    kinds = [k for k, _ in events]
    assert kinds[0] == "snapshot"
    assert "ping" in kinds
    assert kinds[-1] == "snapshot"
