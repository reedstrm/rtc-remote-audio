// Minimal service worker to make it installable.
// Pass-through fetch keeps it simple; you can add caching later.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {}); // no-op
