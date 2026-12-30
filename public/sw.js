const CACHE = "asaa-shell-v2";
const SHELL = ["/", "/manifest.webmanifest", "/asaa-mark.svg"];
const KEPT_ASSETS = 80; // code files of the last few versions; older ones are removed
self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(SHELL)));
  self.skipWaiting();
});
self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key !== CACHE).map(key => caches.delete(key)))));
  self.clients.claim();
});

// A code file's name changes with its content, so a kept copy is always right and is used without asking the server.
async function asset(request) {
  const cache = await caches.open(CACHE);
  const kept = await cache.match(request);
  if (kept) return kept;
  const response = await fetch(request);
  // A host may answer an unknown address with the start page; that is not the file and must not be kept.
  if (response.ok && !(response.headers.get("content-type") || "").includes("text/html")) {
    await cache.put(request, response.clone());
    const assets = (await cache.keys()).filter(key => new URL(key.url).pathname.startsWith("/assets/"));
    await Promise.all(assets.slice(0, Math.max(0, assets.length - KEPT_ASSETS)).map(key => cache.delete(key)));
  }
  return response;
}

self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.pathname.startsWith("/api/") || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/assets/")) { event.respondWith(asset(event.request)); return; }
  // The address of a page can hold a sign-in code, so pages are kept under "/" only, never under their full address.
  const key = event.request.mode === "navigate" ? "/" : event.request;
  event.respondWith(fetch(event.request).then(response => {
    if (response.ok) { const copy = response.clone(); caches.open(CACHE).then(cache => cache.put(key, copy)); }
    return response;
  }).catch(() => caches.match(key)));
});
