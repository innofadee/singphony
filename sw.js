const CACHE_NAME = 'singphony-cache-v77';
const ASSETS = [
  './',
  './index.html',
  './styles.css?v=69',
  './manifest.webmanifest',
  './icons/icon.svg?v=45',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/apple-touch-icon.png',
  './js/app.js?v=70',
  './js/audio-engine.js?v=66',
  './js/chord-engine.js?v=45',
  './js/crypto-vault.js?v=1',
  './js/harmony-engine.js?v=66',
  './js/musicxml-parser.js?v=45',
  './js/score-view.js?v=69',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) =>
      Promise.all(
        ASSETS.map((url) =>
          fetch(new Request(url, { cache: 'no-cache' }))
            .then((res) => {
              if (res && res.ok) return cache.put(url, res);
            })
            .catch(() => cache.add(url).catch(() => {}))
        )
      )
    )
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin || url.pathname.includes('/api/')) return;

  // Network-first for encrypted/legacy library scores (ignore ?t=... cache-buster offline)
  if (url.pathname.includes('/library-enc/') || url.pathname.includes('/library/')) {
    event.respondWith(
      fetch(event.request)
        .then((res) => {
          if (res && res.status === 200) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
          }
          return res;
        })
        .catch(() => caches.match(event.request, { ignoreSearch: true }))
    );
    return;
  }

  // Network-first for app shell (HTML/CSS/JS) so pushes reach installed PWAs promptly
  event.respondWith(
    fetch(new Request(event.request, { cache: 'no-cache' }))
      .then((res) => {
        if (res && res.status === 200 && res.type === 'basic') {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
        }
        return res;
      })
      .catch(() => caches.match(event.request, { ignoreSearch: true }))
  );
});
