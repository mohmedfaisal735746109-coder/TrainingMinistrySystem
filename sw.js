const CACHE_NAME = "training-ministry-v4";

self.addEventListener("install", event => {
  // لا نحمّل ملفات مسبقاً أثناء التثبيت حتى لا يتعطل تسجيل Service Worker
  event.waitUntil(self.skipWaiting());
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

/* ============================================================
   استقبال إشعارات الهاتف
   ============================================================ */

self.addEventListener("push", event => {

  let data = {
    title: "نظام إدارة التدريب والتأهيل",
    body: "لديك إشعار جديد",
    url: "/employee"
  };

  try {
    if (event.data) {
      data = {
        ...data,
        ...event.data.json()
      };
    }
  } catch (error) {
    console.log("Push data error:", error);
  }

  const options = {
    body: data.body,
    icon: "/static/ministry_header.jpg",
    badge: "/static/ministry_header.jpg",
    dir: "rtl",
    lang: "ar",
    vibrate: [200, 100, 200],
    requireInteraction: true,
    renotify: true,
    tag: data.tag || ("training-ministry-" + Date.now()),
    data: {
      url: data.url || "/employee"
    }
  };

  event.waitUntil(
    self.registration.showNotification(
      data.title || "نظام إدارة التدريب والتأهيل",
      options
    )
  );
});


/* ============================================================
   عند الضغط على الإشعار
   ============================================================ */

self.addEventListener("notificationclick", event => {

  event.notification.close();

  const url =
    event.notification.data &&
    event.notification.data.url
      ? event.notification.data.url
      : "/employee";

  event.waitUntil(
    clients.matchAll({
      type: "window",
      includeUncontrolled: true
    }).then(clientList => {

      for (const client of clientList) {

        if ("focus" in client) {
          client.navigate(url);
          return client.focus();
        }

      }

      if (clients.openWindow) {
        return clients.openWindow(url);
      }

    })
  );
});


/* ============================================================
   تحميل صفحات وملفات التطبيق
   ============================================================ */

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
