/* tesladash front end. No framework; one file. */
(function () {
  "use strict";
  var TZ = "America/Chicago";
  var CACHE_KEY = "tesladash.snapshot.v1";
  var WATCHDOG_MS = 45000;          // server pings every 15 s
  var STALE_MS = 20 * 60 * 1000;    // weather older than this is flagged
  var snap = null, lastMsg = 0, es = null, pollTimer = null;

  var $ = function (id) { return document.getElementById(id); };
  var fmtTime = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "numeric", minute: "2-digit" });
  var fmtHour = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "numeric" });
  var fmtDay = new Intl.DateTimeFormat("en-US", { timeZone: TZ, weekday: "long", month: "short", day: "numeric" });
  var fmtDate = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" });

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function ago(iso) {
    if (!iso) return "never";
    var s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return s + "s ago";
    if (s < 3600) return Math.round(s / 60) + "m ago";
    return Math.round(s / 3600) + "h ago";
  }
  function dur(ms) {
    var m = Math.max(0, Math.round(ms / 60000));
    if (m < 60) return m + " min";
    var h = Math.floor(m / 60), r = m % 60;
    return h + "h " + (r < 10 ? "0" : "") + r + "m";
  }

  // ---------------------------------------------------------------- calendar
  function renderCalendar() {
    var cal = snap && snap.calendar;
    var list = $("events"), next = $("next");
    if (!cal) { list.innerHTML = '<li class="allday">No calendar data yet</li>'; return; }
    var now = Date.now(), today = fmtDate.format(new Date()), html = "", lastDay = today, nextEv = null;
    cal.events.forEach(function (e) {
      var st = new Date(e.start), en = new Date(e.end), day = fmtDate.format(st);
      if (e.all_day) {
        if (day === today) html += '<li class="allday"><span class="t">All day</span><span>' + esc(e.title) + "</span></li>";
        return;
      }
      if (day !== lastDay) { html += '<li class="daybreak">' + esc(fmtDay.format(st)) + "</li>"; lastDay = day; }
      // Finished events are dropped: the car's tile is short, upcoming ones matter.
      if (en.getTime() <= now) return;
      var cls = "";
      if (!nextEv) { nextEv = e; return; }   // shown in the card above, not repeated
      html += '<li class="' + cls + '"><span class="t">' + esc(fmtTime.format(st)) + '</span><span><span class="ttl">' +
        esc(e.title) + "</span>" + (e.location ? '<br><span class="loc">' + esc(e.location) + "</span>" : "") + "</span></li>";
    });
    list.innerHTML = html;

    if (!nextEv) { next.innerHTML = ""; next.className = "next"; return; }
    var s = new Date(nextEv.start).getTime(), en2 = new Date(nextEv.end).getTime(), inProgress = s <= now;
    next.className = "next" + (inProgress ? " now" : "");
    next.innerHTML = '<div class="label">' + (inProgress ? "Now" : "Next") + ' · <span class="when">' +
      esc(fmtTime.format(new Date(s))) + " – " + esc(fmtTime.format(new Date(en2))) +
      (nextEv.location ? " · " + esc(nextEv.location) : "") + '</span></div><div class="title">' + esc(nextEv.title) +
      '</div><div class="countdown">' + (inProgress ? dur(en2 - now) + " left" : "in " + dur(s - now)) + "</div>";
  }

  // ----------------------------------------------------------------- weather
  function renderWeather() {
    var w = snap && snap.weather;
    if (!w) return;
    var c = w.current || {};
    $("wx-place").textContent = w.place || "Weather";
    $("wx-temp").textContent = (c.temp_f == null ? "--" : c.temp_f) + "°";
    $("wx-cond").textContent = c.text || "";
    var meta = [];
    if (c.wind) meta.push("Wind " + c.wind);
    if (c.humidity != null) meta.push("Humidity " + c.humidity + "%");
    $("wx-meta").textContent = meta.join(" · ");
    $("wx-obs").textContent = c.observed_at ? (c.station || "") + " " + ago(c.observed_at) : "";
    $("wx-alerts").innerHTML = (w.alerts || []).map(function (a) {
      return '<div class="' + esc(a.severity) + '">⚠ ' + esc(a.event) + (a.ends ? " until " + esc(fmtTime.format(new Date(a.ends))) : "") + "</div>";
    }).join("");
    $("wx-hourly").innerHTML = (w.hourly || []).map(function (h) {
      var icon = h.icon ? h.icon.replace(/size=\w+/, "size=small") : "";
      return '<li><div class="h">' + esc(fmtHour.format(new Date(h.time))) + "</div>" +
        (icon ? '<img alt="" loading="lazy" src="' + esc(icon) + '">' : "") +
        '<div class="tf">' + esc(h.temp_f) + '°</div><div class="pop">' + (h.pop ? esc(h.pop) + "%" : "") + "</div></li>";
    }).join("");
  }

  // ------------------------------------------------------------------- spurs
  var fmtGameDay = new Intl.DateTimeFormat("en-US", { timeZone: TZ, weekday: "short", month: "short", day: "numeric" });
  function renderSpurs() {
    var sp = snap && snap.spurs, body = $("sp-body");
    if (!sp) return;
    $("sp-record").textContent = sp.record ? sp.record + (sp.standing ? " · " + sp.standing.replace(" in ", " ").replace(" Division", "") : "") : "";
    var g = sp.game;
    if (!g) { body.innerHTML = '<div class="sp-meta">No games scheduled</div>'; return; }
    var us = '<div class="sp-team">' + (g.logo ? '<img alt="" src="' + esc(g.logo) + '">' : "") + '<div class="ab">SA</div></div>';
    var them = '<div class="sp-team">' + (g.opponent_logo ? '<img alt="" src="' + esc(g.opponent_logo) + '">' : "") + '<div class="ab">' + esc(g.opponent_abbr) + "</div></div>";
    var left = g.home ? them : us, right = g.home ? us : them;   // away team on the left
    var start = new Date(g.date), html;
    if (sp.mode === "last" || sp.mode === "live") {
      var ls = g.home ? g.opponent_score : g.score, rs = g.home ? g.score : g.opponent_score;
      html = '<div class="sp-label' + (sp.mode === "live" ? " live" : "") + '">' + (sp.mode === "live" ? "Live · " + esc(g.detail) : "Final · " + esc(fmtGameDay.format(start))) + "</div>" +
        '<div class="sp-match">' + left + '<div class="sp-score">' + esc(ls) + " – " + esc(rs) + "</div>" + right + "</div>";
      if (sp.mode === "last") html += '<div class="sp-result ' + (g.won ? "w" : "l") + '">' + (g.won ? "Win" : "Loss") + " " + (g.home ? "vs " : "at ") + esc(g.opponent) + "</div>";
    } else {
      html = '<div class="sp-label">Next game</div>' +
        '<div class="sp-match">' + left + '<div class="sp-vs">' + (g.home ? "vs" : "at") + "</div>" + right + "</div>" +
        '<div class="sp-when">' + esc(fmtGameDay.format(start)) + " · " + esc(fmtTime.format(start)) + "</div>" +
        '<div class="sp-meta">' + (g.home ? "Home" : "Away") + (g.venue ? " · " + esc(g.venue) : "") +
        (g.broadcasts && g.broadcasts.length ? "<br>" + esc(g.broadcasts.join(", ")) : "") + "</div>";
    }
    body.innerHTML = html;
    $("sp-radio").classList.toggle("live-game", sp.mode === "live");
  }

  // Spurs radio: plays in-page (the car's browser has no tabs, so a link would
  // replace the dashboard). Needs a tap. Direct AAC stream first; if playback has
  // not advanced after 8 s, lazy-load hls.js and switch to the station's HLS feed.
  var radioName = "radio", hls = null, watchdog = null;
  function setupRadio(r) {
    if (!r || !r.url) return;
    var btn = $("sp-radio"), audio = $("sp-audio");
    radioName = r.name || radioName;
    btn.hidden = false;
    var label = function () {
      var on = !audio.paused;
      btn.classList.toggle("on", on);
      btn.textContent = on ? "■ Stop · " + radioName : "▶ Listen · " + radioName;
    };
    var stop = function () {
      clearTimeout(watchdog);
      if (hls) { hls.destroy(); hls = null; }
      audio.pause(); audio.removeAttribute("src"); audio.load();
      label();   // load() drops the queued pause event, so relabel directly
    };
    var viaHls = function () {
      var go = function () {
        if (!window.Hls || !Hls.isSupported()) { btn.textContent = "Stream unavailable · tap to retry"; return; }
        hls = new Hls();
        hls.on(Hls.Events.ERROR, function (e, d) { if (d.fatal) { stop(); btn.textContent = "Stream error · tap to retry"; } });
        hls.loadSource(r.hls);
        hls.attachMedia(audio);
        audio.play().catch(function () {});
      };
      if (window.Hls) go(); else loadScript("/static/vendor/hls.light.min.js", go);
    };
    btn.addEventListener("click", function () {
      if (!audio.paused || hls) { stop(); return; }
      audio.src = r.url;   // fresh connection each time: it's a live stream
      audio.play().catch(function () {});
      var t0 = audio.currentTime;
      clearTimeout(watchdog);
      watchdog = setTimeout(function () {
        if (audio.currentTime <= t0 + 1 && r.hls) { audio.pause(); audio.removeAttribute("src"); audio.load(); viaHls(); }
      }, 8000);
    });
    audio.addEventListener("playing", label);
    audio.addEventListener("pause", label);
    audio.addEventListener("error", function () { if (!hls && r.hls) viaHls(); });
    label();
  }

  // ------------------------------------------------------------------ status
  function renderStatus() {
    var dot = $("conn"), live = es && es.readyState === 1 && Date.now() - lastMsg < WATCHDOG_MS;
    dot.className = "dot" + (live ? " live" : (lastMsg ? " down" : ""));
    var wUp = snap && snap.updated && snap.updated.weather;
    var stale = !wUp || Date.now() - new Date(wUp).getTime() > STALE_MS;
    document.body.classList.toggle("stale", !live || stale);
    var err = snap && snap.errors && snap.errors.weather ? " · weather error: " + snap.errors.weather.message : "";
    $("stamp").textContent = (live ? "Live" : "Offline — showing last known data") +
      " · weather updated " + ago(wUp) + err;
  }

  function apply(s, fromCache) {
    snap = s;
    if (!fromCache) { try { localStorage.setItem(CACHE_KEY, JSON.stringify(s)); } catch (e) { /* quota */ } }
    renderCalendar(); renderWeather(); renderSpurs(); renderStatus();
  }

  // --------------------------------------------------------------- transport
  function connect() {
    if (!window.EventSource) { startPolling(); return; }
    if (es) es.close();
    es = new EventSource("/api/stream");
    es.addEventListener("snapshot", function (ev) { lastMsg = Date.now(); apply(JSON.parse(ev.data)); });
    es.addEventListener("ping", function () { lastMsg = Date.now(); renderStatus(); });
    es.onopen = function () { lastMsg = Date.now(); renderStatus(); };
    es.onerror = function () { renderStatus(); };   // EventSource retries on its own
  }
  function startPolling() {
    if (pollTimer) return;
    var tick = function () {
      fetch("/api/snapshot", { cache: "no-store" }).then(function (r) { return r.json(); })
        .then(function (s) { lastMsg = Date.now(); apply(s); }).catch(renderStatus);
    };
    tick(); pollTimer = setInterval(tick, 60000);
  }
  // A half-open connection (LTE handover) never fires onerror; the watchdog catches it.
  setInterval(function () {
    if (es && Date.now() - lastMsg > WATCHDOG_MS) connect();
    renderStatus();
  }, 15000);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && Date.now() - lastMsg > WATCHDOG_MS) connect();
  });
  window.addEventListener("online", connect);

  // ------------------------------------------------------------------- radar
  function loadCss(href) { var l = document.createElement("link"); l.rel = "stylesheet"; l.href = href; document.head.appendChild(l); }
  function loadScript(src, cb) { var s = document.createElement("script"); s.src = src; s.onload = cb; document.head.appendChild(s); }

  function startRadar(lat, lon) {
    loadCss("/static/vendor/leaflet.css");
    loadScript("/static/vendor/leaflet.js", function () {
      var L = window.L;
      var map = L.map("map", { zoomControl: false, attributionControl: true, center: [lat, lon], zoom: 7,
        minZoom: 4, maxZoom: 10, fadeAnimation: false });
      // Esri dark-gray canvas: keyless (CARTO basemaps now require a key).
      var ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/";
      L.tileLayer(ESRI + "World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
        maxZoom: 10, attribution: 'Esri, HERE, Garmin, &copy; OpenStreetMap · <a href="https://www.rainviewer.com/">RainViewer</a>'
      }).addTo(map);
      // Place labels above the radar so towns stay readable through precipitation.
      map.createPane("labels"); map.getPane("labels").style.zIndex = 450; map.getPane("labels").style.pointerEvents = "none";
      L.tileLayer(ESRI + "World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}", { maxZoom: 10, pane: "labels" }).addTo(map);
      var car = L.circleMarker([lat, lon], { radius: 7, color: "#3ea6ff", weight: 2, fillOpacity: 0.7 }).addTo(map);
      window.__tesladashMap = map;

      var layers = [], frames = [], idx = 0, timer = null;
      function refresh() {
        fetch("https://api.rainviewer.com/public/weather-maps.json", { cache: "no-store" })
          .then(function (r) { return r.json(); })
          .then(function (d) {
            layers.forEach(function (l) { map.removeLayer(l); });
            frames = (d.radar && d.radar.past || []).slice(-8);
            layers = frames.map(function (f) {
              // RainViewer's free tier serves radar up to zoom 7; Leaflet upscales beyond.
              return L.tileLayer(d.host + f.path + "/256/{z}/{x}/{y}/2/1_1.png",
                { opacity: 0, maxNativeZoom: 7, maxZoom: 10, zIndex: 10 }).addTo(map);
            });
            idx = 0;
            if (timer) clearInterval(timer);
            timer = setInterval(step, 700);
          }).catch(function () { $("radar-time").textContent = "radar unavailable"; });
      }
      function step() {
        if (!layers.length) return;
        layers[idx].setOpacity(0);
        idx = (idx + 1) % layers.length;
        layers[idx].setOpacity(0.75);
        $("radar-time").textContent = fmtTime.format(new Date(frames[idx].time * 1000)) +
          (idx === layers.length - 1 ? " (latest)" : "");
      }
      refresh();
      setInterval(refresh, 10 * 60 * 1000);

      // Follow the car: the Model X browser gives a GPS fix (with speed and heading)
      // even while driving. Recenter only after ~2 km of movement so the map is calm.
      if (navigator.geolocation) {
        var last = null;
        navigator.geolocation.watchPosition(function (p) {
          var ll = [p.coords.latitude, p.coords.longitude];
          car.setLatLng(ll);
          if (!last || map.distance(last, ll) > 2000) { map.setView(ll, map.getZoom()); last = ll; }
        }, function () { /* denied or unavailable: stay on the default */ },
        { enableHighAccuracy: true, timeout: 20000, maximumAge: 30000 });
      }
    });
  }

  // -------------------------------------------------------------------- boot
  function clock() { $("clock").textContent = fmtTime.format(new Date()); }
  clock(); setInterval(clock, 1000);
  setInterval(renderCalendar, 30000);

  try { var cached = localStorage.getItem(CACHE_KEY); if (cached) apply(JSON.parse(cached), true); } catch (e) { /* none */ }
  connect();

  fetch("/api/config").then(function (r) { return r.json(); }).then(function (c) {
    TZ = c.timezone || TZ;
    setupRadio(c.spurs_radio);
    var go = function () { startRadar(c.lat, c.lon); };
    if (window.requestIdleCallback) requestIdleCallback(go, { timeout: 2000 }); else setTimeout(go, 500);
  }).catch(function () { setTimeout(function () { startRadar(30.47, -97.62); }, 500); });

  // Keep the screen on while the dashboard is showing (works in the car's browser).
  var wake = null;
  function holdWake() {
    if (!navigator.wakeLock || document.hidden) return;
    navigator.wakeLock.request("screen").then(function (l) { wake = l; }).catch(function () { /* needs a tap first */ });
  }
  holdWake();
  document.addEventListener("visibilitychange", holdWake);

  // Full screen hides the browser's address bar and toolbar; needs a tap.
  $("fs").addEventListener("click", function () {
    var el = document.documentElement, f = el.requestFullscreen || el.webkitRequestFullscreen;
    if (f) Promise.resolve(f.call(el)).catch(function () {});
    holdWake();
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(function () { /* unsupported in this browser */ });
  }
})();
