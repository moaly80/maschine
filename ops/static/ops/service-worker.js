/* Internal accounts: never cache authenticated pages, exports, or attachments. */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  if (event.request.mode !== 'navigate') return;
  event.respondWith(fetch(event.request).catch(() => new Response(
    '<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>لا يوجد اتصال</title><h1>لا يوجد اتصال</h1><p>اتصل بالإنترنت وافتح النظام تاني. البيانات لا تُخزّن على الجهاز.</p></html>',
    {status:503,headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}}
  )));
});
