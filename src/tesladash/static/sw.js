/* Offline shell: the page itself and its static assets survive a dropped
   connection or a reload with no signal. API calls and the SSE stream are
   never cached; the page keeps last-known data in localStorage instead. */
var CACHE = "tesladash-shell-v1";
var SHELL = ["/", "/static/dash.css", "/static/dash.js",
             "/static/vendor/leaflet.js", "/static/vendor/leaflet.css"];

self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(CACHE).then(function (c) { return c.addAll(SHELL); }));
  self.skipWaiting();
});
self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }));
  self.clients.claim();
});
self.addEventListener("fetch", function (e) {
  var url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.indexOf("/api/") === 0 || url.pathname === "/probe") return;
  // Network first, cache fallback: fresh when online, still loads when not.
  e.respondWith(fetch(e.request).then(function (r) {
    if (r.ok) { var copy = r.clone(); caches.open(CACHE).then(function (c) { c.put(e.request, copy); }); }
    return r;
  }).catch(function () { return caches.match(e.request); }));
});
