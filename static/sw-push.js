// Push-notification handlers for the service worker (imported by /sw.js).
// Owned by the notifications area.
//
// The server sends JSON: { id, title, body, url: "/#/planner", tag, kind }.
// 'push' shows it (icon from the web manifest); 'notificationclick' focuses
// an open StudyMate tab on that route or opens a new one.

const PUSH_DEFAULT_URL = "/#/notifications";
let pushIconPromise = null;

// First icon of the manifest, or undefined when there is none.
function pushIcon() {
  if (!pushIconPromise) {
    pushIconPromise = fetch("/static/manifest.json", { credentials: "same-origin" })
      .then((res) => (res.ok ? res.json() : {}))
      .then((manifest) => {
        const icons = Array.isArray(manifest.icons) ? manifest.icons : [];
        const best = icons.find((i) => /192/.test(i.sizes || "")) || icons[0];
        return best && best.src ? new URL(best.src, self.location.origin).href : undefined;
      })
      .catch(() => undefined);
  }
  return pushIconPromise;
}

// Only same-origin routes are ever opened.
function pushTarget(url) {
  try {
    const target = new URL(url || PUSH_DEFAULT_URL, self.location.origin);
    return target.origin === self.location.origin ? target.href : new URL(PUSH_DEFAULT_URL, self.location.origin).href;
  } catch (e) {
    return new URL(PUSH_DEFAULT_URL, self.location.origin).href;
  }
}

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (e) {
    data = { body: event.data ? event.data.text() : "" };
  }
  const title = data.title || "StudyMate";
  event.waitUntil(
    pushIcon().then((icon) =>
      self.registration.showNotification(title, {
        body: data.body || "",
        icon,
        badge: icon,
        tag: data.tag || undefined,
        renotify: Boolean(data.tag),
        data: { url: pushTarget(data.url), id: data.id || null },
      })
    )
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = pushTarget(event.notification.data && event.notification.data.url);
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      const same = windows.find((w) => w.url === url) || windows.find((w) => new URL(w.url).origin === self.location.origin);
      if (same) {
        return same.focus().then((client) => {
          if (client && client.url !== url && "navigate" in client) {
            return client.navigate(url).catch(() => self.clients.openWindow(url));
          }
          return client;
        });
      }
      return self.clients.openWindow(url);
    })
  );
});
