/* PWA shell cache. Essay content is never sent to this worker or a server. */
const CACHE_NAME = "essay-tracing-workbench-pwa-v9";
const LOCAL_FILES = [
  "./", "./index.html", "./styles.css", "./app.js", "./layout.js",
  "./manifest.webmanifest", "./README.md", "./assets/answer-template.pdf",
  "./assets/answer-template-preview.png", "./assets/app-icon.svg",
  "./assets/app-icon-180.png", "./assets/app-icon-512.png"
];
const PDF_LIB_URL = "https://cdn.jsdelivr.net/npm/pdf-lib@1.17.1/dist/pdf-lib.min.js";

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await cache.addAll(LOCAL_FILES.map(path => new URL(path, self.registration.scope).href));
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 4000);
    try {
      const response = await fetch(PDF_LIB_URL, { mode: "cors", cache: "reload", signal: controller.signal });
      if (response.ok && response.type !== "opaque") await cache.put(PDF_LIB_URL, response.clone());
    } catch (_) { /* PDF library can be fetched on demand. */ }
    finally { clearTimeout(timeoutId); }
    // Wait for an explicit user action before replacing the active worker.
  })());
});

self.addEventListener("message", event => {
  if (event.data === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(key => key.startsWith("essay-tracing-workbench-") && key !== CACHE_NAME).map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  const sameOrigin = url.origin === self.location.origin;
  if (!sameOrigin && request.url !== PDF_LIB_URL) return;

  // Navigation is network-first, so users receive the latest HTML whenever online.
  if (sameOrigin && request.mode === "navigate") {
    event.respondWith((async () => {
      try {
        const fresh = await fetch(request, { cache: "no-store" });
        if (fresh.ok) {
          const cache = await caches.open(CACHE_NAME);
          cache.put(new URL("./index.html", self.registration.scope).href, fresh.clone()).catch(() => {});
        }
        return fresh;
      } catch (_) {
        return (await caches.match(new URL("./index.html", self.registration.scope).href)) || Response.error();
      }
    })());
    return;
  }

  // README is checked against the network so the release dialog does not show stale notes.
  if (sameOrigin && url.pathname.endsWith("/README.md")) {
    event.respondWith((async () => {
      try {
        const fresh = await fetch(request, { cache: "no-store" });
        if (fresh.ok) (await caches.open(CACHE_NAME)).put(request, fresh.clone()).catch(() => {});
        return fresh;
      } catch (_) { return (await caches.match(request)) || Response.error(); }
    })());
    return;
  }

  event.respondWith((async () => {
    const cached = await caches.match(request);
    if (cached) return cached;
    try {
      const response = await fetch(request);
      if (response.ok && response.type !== "opaque") {
        const cache = await caches.open(CACHE_NAME);
        cache.put(request, response.clone()).catch(() => {});
      }
      return response;
    } catch (error) { throw error; }
  })());
});
