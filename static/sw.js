// StudyMate service worker.
// - Navigations are network-first. The last good copy of the app shell ("/")
//   is kept and served when offline, so offline flashcard review can open; it
//   carries its own CSP header (and nonce), so it stays self-consistent. Any
//   other navigation falls back to /offline.html offline.
// - /static/ is cache-first. The SPA bundle in /static/spa/dist/assets/ has
//   content-hashed file names, so a new build never collides with a cached one.
//   Caching the shell also caches the scripts and styles it links to.
// - The signed-in profile (/api/auth/profile/) is network-first with the last
//   good copy as the offline answer; it is dropped on sign-in, sign-out and
//   on a 401/403, so a cached profile never outlives its session.
const CACHE = "studymate-v29";
const SHELL = "/";
const PROFILE = "/api/auth/profile/";
const SESSION_CHANGES = ["/api/auth/login/", "/api/auth/logout/", "/api/auth/register/"];

// Push notifications live in their own file.
try { importScripts("/static/sw-push.js"); } catch (e) { /* push disabled */ }
const PRECACHE = ["/static/manifest.json", "/offline.html"];

function shellIsCacheable(res) {
  return !!res && res.ok && res.type === "basic" && !res.redirected
    && (res.headers.get("content-type") || "").includes("text/html");
}

// Store the shell and the bundle files it links to (best effort).
async function cacheShell(response) {
  const cache = await caches.open(CACHE);
  await cache.put(SHELL, response.clone());
  const html = await response.text();
  const assets = Array.from(html.matchAll(/(?:src|href)="(\/static\/[^"?#]+)"/g), (m) => m[1]);
  await Promise.all(assets.map((url) => cache.match(url).then((hit) => hit || cache.add(url)).catch(() => null)));
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(PRECACHE))
      .then(() => fetch(SHELL, { credentials: "same-origin" })
        .then((res) => (shellIsCacheable(res) ? cacheShell(res) : null))
        .catch(() => null))
      .then(() => self.skipWaiting())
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
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (req.method !== "GET") {
    if (SESSION_CHANGES.includes(url.pathname)) {
      event.waitUntil(caches.open(CACHE).then((c) => c.delete(PROFILE)));
    }
    return;
  }
  if (req.mode === "navigate") {
    if (url.pathname === SHELL) {
      event.respondWith(
        fetch(req).then((res) => {
          if (shellIsCacheable(res)) event.waitUntil(cacheShell(res.clone()).catch(() => null));
          return res;
        }).catch(() => caches.match(SHELL).then((hit) => hit || caches.match("/offline.html")))
      );
    } else {
      event.respondWith(fetch(req).catch(() => caches.match("/offline.html")));
    }
    return;
  }
  if (url.pathname === PROFILE) {
    event.respondWith(
      fetch(req).then((res) => {
        if (res.ok) {
          const copy = res.clone();
          event.waitUntil(caches.open(CACHE).then((c) => c.put(PROFILE, copy)));
        } else if (res.status === 401 || res.status === 403) {
          event.waitUntil(caches.open(CACHE).then((c) => c.delete(PROFILE)));
        }
        return res;
      }).catch(() => caches.match(PROFILE).then((hit) => hit || Response.error()))
    );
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
