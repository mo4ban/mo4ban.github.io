// 프로그램 업데이트: 새 버전을 프로그램이 직접 받아 설치 (브라우저를 거치지 않아 SmartScreen 이 뜨지 않는다)
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const fx = () => window.FX;
  let info = null;
  async function check(mode) {  // 'auto' 새 버전일 때만 알림, 'manual' 항상 알림, 'silent' 알림 없음
    const quiet = mode !== 'manual';
    const st = $('#updStatus'); const go = $('#updGo');
    let r; try { r = await fx().api('/api/update/check'); } catch (e) { if (!quiet) fx().toast(e.message); return; }
    try { localStorage.setItem('fx.updChecked', new Date().toISOString().slice(0, 10)); } catch (e) { /* 무시 */ }
    info = r;
    if (!r.ok) { st.textContent = '지금 버전 ' + r.current + ' · ' + r.error; go.hidden = true; if (!quiet) fx().toast(r.error); return; }
    if (r.newer) {
      st.textContent = '새 버전 ' + r.latest + ' 이 있습니다 (지금 ' + r.current + (r.published ? ', ' + r.published + ' 배포' : '') + ').';
      go.hidden = false;
      if (mode === 'auto') fx().toast('산림사업 통합 새 버전 ' + r.latest + ' 이 있습니다. 설정 → 프로그램 업데이트에서 바로 설치할 수 있습니다.', 8000);
    } else {
      st.textContent = '최신 버전입니다 (' + r.current + ').'; go.hidden = true;
      if (!quiet) fx().toast('최신 버전입니다 (' + r.current + ').');
    }
  }
  async function install() {
    if (!info || !info.newer) return;
    if (!confirm('새 버전 ' + info.latest + ' 을 받아 설치합니다. 프로그램이 잠시 꺼졌다가 다시 켜집니다. 진행할까요?')) return;
    const st = $('#updStatus'); const bar = $('#updBar'); const go = $('#updGo');
    go.disabled = true; bar.hidden = false;
    try { await fx().api('/api/update/install', { method: 'POST' }); } catch (e) { fx().toast(e.message); go.disabled = false; bar.hidden = true; return; }
    const t = setInterval(async () => {
      let s; try { s = await fx().api('/api/update/status'); } catch (e) { return; }  // 프로그램이 꺼지면 여기서 끝
      st.textContent = s.error || (s.message + (s.progress && s.progress < 1 ? ' ' + Math.round(s.progress * 100) + '%' : ''));
      bar.firstElementChild.style.width = Math.round((s.progress || 0) * 100) + '%';
      if (s.error) { clearInterval(t); go.disabled = false; bar.hidden = true; fx().toast(s.error); }
    }, 500);
  }
  function init() {
    if (!$('#updCheck') || ($('#updSec') && $('#updSec').hidden)) return;  // 업데이트 칸을 숨겼으면 확인도 안 함
    $('#updCheck').addEventListener('click', () => check('manual'));
    $('#updGo').addEventListener('click', install);
    $('#settingsBtn').addEventListener('click', () => check('silent'));
    let last = ''; try { last = localStorage.getItem('fx.updChecked') || ''; } catch (e) { /* 무시 */ }
    if (last !== new Date().toISOString().slice(0, 10)) setTimeout(() => check('auto'), 4000);  // 하루 한 번, 새 버전일 때만 알림
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
