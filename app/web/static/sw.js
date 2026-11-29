// Marquee no longer installs as a home-screen web app. This worker only exists so
// a phone or browser that installed the old one picks it up and then removes it:
// it takes over, unregisters itself and clears any caches. It has no fetch
// handler, so every request goes straight to the network.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    try {
      const keys = await caches.keys();
      await Promise.all(keys.map((k) => caches.delete(k)));
    } catch (e) { /* nothing cached */ }
    await self.registration.unregister();
  })());
});
