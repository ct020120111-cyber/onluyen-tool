const STATIC_CACHE = 'onluyen-static-v3';
const STATIC_ASSETS = [
  '/static/css/tokens.css',
  '/static/css/base.css',
  '/static/css/dashboard.css',
  '/static/css/auth.css',
  '/static/js/fx_probe.js',
  '/static/js/auth.js',
  '/static/js/charts.js',
  '/static/js/dock.js',
  '/static/js/app.js',
  '/static/js/sse.js'
];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then(cache => cache.addAll(STATIC_ASSETS)).catch(() => undefined)
  );
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== STATIC_CACHE).map(k => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET') return;
  if (!url.pathname.startsWith('/static/') && !url.pathname.startsWith('/assets/')) return;
  event.respondWith(
    caches.match(event.request).then(cached => {
      const netFetch = fetch(event.request).then(res => {
        if (res && res.ok) {
          const clone = res.clone();
          caches.open(STATIC_CACHE).then(c => c.put(event.request, clone)).catch(() => undefined);
        }
        return res;
      });
      return cached || netFetch;
    })
  );
});

self.addEventListener('notificationclick', event => {
  const action = event.action;
  event.notification.close();
  event.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    let client = wins[0];
    if (!client) client = await self.clients.openWindow('/');
    if (client) {
      await client.focus();
      if (action === 'end-all') client.postMessage({ type: 'end-all-ready' });
    }
  })());
});
