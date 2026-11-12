// StudyMate service worker.
// - Navigations are network-first (the HTML carries a per-request CSP nonce,
//   so it must never be served stale); offline falls back to /offline.html.
// - /static/ is cache-first. The SPA bundle in /static/spa/dist/assets/ has
//   content-hashed file names, so a new build never collides with a cached one.
const CACHE = "studymate-v25";

// Push notifications live in their own file.
try { importScripts("/static/sw-push.js"); } catch (e) { /* push disabled */ }
const PRECACHE = ["/static/manifest.json", "/offline.html"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(PRECACHE)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (req.mode === "navigate") {
    event.respondWith(fetch(req).catch(() => caches.match("/offline.html")));
    return;
  }
  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(req).then((cached) => cached || fetch(req).then((res) => {
        if (res.ok) {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(req, copy));
        }
        return res;
      }))
    );
  }
});
