const CACHE_NAME = "training-ministry-v2";

const APP_FILES = [
  "/",
  "/index.html",
  "/manifest.json",
  "/static/ministry_header.jpg"
];

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(APP_FILES))
  );
  self.skipWaiting();
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(
        keys
          .filter(key => key !== CACHE_NAME)
          .map(key => caches.delete(key))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", event => {

  // صفحات النظام الديناميكية لا تستخدم النسخة المخزنة
  if (
    event.request.method !== "GET" ||
    event.request.url.includes("/admin-login") ||
    event.request.url.includes("/employee-login") ||
    event.request.url.includes("/employees") ||
    event.request.url.includes("/courses") ||
    event.request.url.includes("/attendance") ||
    event.request.url.includes("/messages") ||
    event.request.url.includes("/training-needs") ||
    event.request.url.includes("/logout")
  ) {
    event.respondWith(
      fetch(event.request)
    );

    return;
  }

  // الملفات الثابتة تعمل من الإنترنت أولاً
  event.respondWith(
    fetch(event.request)
      .then(response => {

        if (response && response.ok) {

          const responseClone = response.clone();

          caches.open(CACHE_NAME).then(cache => {
            cache.put(event.request, responseClone);
          });

        }

        return response;
      })
      .catch(() => caches.match(event.request))
  );
});
