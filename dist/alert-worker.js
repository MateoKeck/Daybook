/* A notification opens the conversation. The lock screen contains no user data. */
self.addEventListener('push', event => {
  let payload;
  try { payload = event.data?.json(); } catch { /* Use the generic alert. */ }
  const tag = payload?.tag;
  event.waitUntil(self.registration.showNotification('Daybook', {
    body:payload?.kind === 'test' ? 'Your test alert reached this device.' : 'Open your assistant for an update.',
    icon:'/icon.svg',
    ...(typeof tag === 'string' && /^daybook-(?:activity|test)-[0-9]+$/.test(tag) ? {tag} : {})
  }));
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil((async () => {
    const destination = new URL('./#assistant', self.registration.scope).href;
    const windows = await self.clients.matchAll({type:'window',includeUncontrolled:true});
    const assistant = windows.find(client => client.url === destination);
    if (assistant) return assistant.focus();
    return self.clients.openWindow(destination);
  })());
});
