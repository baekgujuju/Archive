/* AI 회의실 푸시 알림 + 홈 화면 배지 */
self.addEventListener('push', (event) => {
  let data = {title: 'AI 회의실', body: '새 발언이 있습니다', count: 1};
  try { data = Object.assign(data, event.data.json()); } catch (e) {}
  event.waitUntil((async () => {
    await self.registration.showNotification(data.title, {
      body: data.body,
      icon: 'icon-v2-512.png',
      badge: 'icon-v2-512.png',
      tag: 'ai-office',
    });
    if (self.navigator && self.navigator.setAppBadge) {
      try { await self.navigator.setAppBadge(data.count || 1); } catch (e) {}
    }
  })());
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  event.waitUntil((async () => {
    const wins = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
    for (const w of wins) {
      if ('focus' in w) return w.focus();
    }
    return self.clients.openWindow('./');
  })());
});
