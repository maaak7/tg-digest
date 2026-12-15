self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("push", (e) => {
  const d = e.data ? e.data.json() : { title: "Нічний дайджест", body: "" };
  e.waitUntil(self.registration.showNotification(d.title, { body: d.body, icon: "icon.png", tag: "digest" }));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil((async () => {
    const [open] = await self.clients.matchAll({ type: "window" });
    if (open) {
      open.postMessage("refresh");
      await open.focus();
    } else {
      await self.clients.openWindow(new URL("./?t=" + Date.now(), self.registration.scope).href);
    }
  })());
});
