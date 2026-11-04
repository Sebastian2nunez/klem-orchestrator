// Klem Orchestrator: deja instalar la app y muestra una pagina simple si el PC esta apagado.
const CACHE = "klem-v5";
const BASE = ["/app", "/manifest.webmanifest", "/icono-192.png", "/icono-512.png",
              "/web/tema.css", "/web/app.css", "/web/disenos.css", "/web/markdown.js", "/web/disenos.js", "/web/app.js", "/web/chat.js",
              "/web/pixelify-latin-wght.woff2", "/web/silkscreen-latin-400.woff2", "/web/atkinson-latin-400.woff2",
              "/web/atkinson-latin-700.woff2"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(BASE)).then(() => self.skipWaiting())); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
  .then(() => self.clients.claim())); });
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/comfy/") || url.pathname.startsWith("/h3/") || url.pathname.startsWith("/voz/")) return;
  // la app siempre fresca; si no hay conexion, la copia guardada
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok && BASE.includes(url.pathname)) { const c = r.clone(); caches.open(CACHE).then(k => k.put(e.request, c)); }
    return r;
  }).catch(() => caches.match(e.request).then(r => r || new Response(
    "<meta name=viewport content='width=device-width'><body style='background:#0b0d12;color:#e7eaf1;font-family:system-ui,sans-serif;padding:30px'>" +
    "<h2>No llego al PC</h2><p>El PC esta apagado, dormido o sin internet, o el orquestador esta cerrado.</p></body>",
    { headers: { "Content-Type": "text/html; charset=utf-8" } }))));
});
self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: "window" }).then(l => l.length ? l[0].focus() : self.clients.openWindow("/app")));
});
