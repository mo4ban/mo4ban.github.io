// 홈 화면에 추가(앱 설치)용. 화면·자료는 항상 서버에서 새로 받음 (저장해 두지 않음)
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', () => {});
