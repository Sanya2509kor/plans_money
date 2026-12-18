/* «Конвертик» — service worker: push-уведомления о тратах и пополнениях семьи. */
"use strict";

var DEFAULT_PAYLOAD = {
  title: "Конвертик",
  body: "Новая операция в семейном бюджете",
  url: "/",
  tag: ""
};

self.addEventListener("install", function () {
  self.skipWaiting();
});

self.addEventListener("activate", function (event) {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("push", function (event) {
  var payload = {
    title: DEFAULT_PAYLOAD.title,
    body: DEFAULT_PAYLOAD.body,
    url: DEFAULT_PAYLOAD.url,
    tag: DEFAULT_PAYLOAD.tag
  };

  if (event.data) {
    try {
      var data = event.data.json();
      if (data && typeof data === "object") {
        if (data.title) payload.title = String(data.title);
        if (data.body) payload.body = String(data.body);
        if (data.url) payload.url = String(data.url);
        if (data.tag) payload.tag = String(data.tag);
      }
    } catch (err) {
      var text = "";
      try {
        text = event.data.text();
      } catch (err2) {
        text = "";
      }
      if (text) payload.body = text;
    }
  }

  var options = {
    body: payload.body,
    icon: "/static/img/icon-192.png",
    badge: "/static/img/icon-192.png",
    lang: "ru",
    data: { url: payload.url }
  };
  if (payload.tag) {
    options.tag = payload.tag;
  }

  event.waitUntil(self.registration.showNotification(payload.title, options));
});

self.addEventListener("notificationclick", function (event) {
  event.notification.close();
  var rawUrl = (event.notification.data && event.notification.data.url) || "/";
  var target;
  try {
    target = new URL(rawUrl, self.location.origin);
  } catch (err) {
    target = new URL("/", self.location.origin);
  }

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (clientList) {
      var sameOrigin = clientList.filter(function (client) {
        try {
          return new URL(client.url).origin === self.location.origin;
        } catch (err) {
          return false;
        }
      });
      var active = sameOrigin.find(function (client) {
        return client.focused;
      });
      if (active && "focus" in active) {
        return active.focus();
      }
      if (sameOrigin.length && "navigate" in sameOrigin[0]) {
        return sameOrigin[0]
          .navigate(target.href)
          .then(function (client) {
            return client && "focus" in client ? client.focus() : client;
          })
          .catch(function () {
            return self.clients.openWindow(target.href);
          });
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(target.href);
      }
      return undefined;
    })
  );
});
