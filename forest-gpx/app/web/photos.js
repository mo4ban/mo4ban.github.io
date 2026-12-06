// 준공사진: 회사 NAS 준공사진 서버(junkong) 연결 화면
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const ST = { conn: null, years: [], year: null, sites: [], site: null, photos: [], match: null };
  const STAGES = [['BEFORE', '작업 전'], ['DURING', '작업 중'], ['AFTER', '작업 후']];
  const fx = () => window.FX;
  const esc = (s) => fx().esc(s);
  const img = (id, size) => '/api/photo/image/' + id + '?size=' + size;

  async function open() {
    try { ST.conn = await fx().api('/api/photo/status'); } catch (e) { ST.conn = { logged_in: false }; }
    if (ST.conn.logged_in) { renderPanel(); await loadYears(); } else { renderLogin(); }
  }
  function projectName() {
    const s = fx().state;
    return (s.design && s.design.book && s.design.book.project) || (document.querySelector('#pname') || {}).value || '';
  }
  function setStatus(t) { $('#phStatus').textContent = t; }

  // --- 로그인 ---
  function renderLogin(msg) {
    setStatus('');
    $('#phSites').innerHTML = '';
    $('#phContent').innerHTML = '<h3>준공사진</h3>';
    $('#phPanel').innerHTML =
      '<section class="sec"><div class="sec-head"><h3>서버 로그인</h3></div>' +
      '<form id="phForm"><label class="field">서버 주소<input id="phUrl" name="url" placeholder="예: https://회사주소.myds.me:5443" autocomplete="url" spellcheck="false" value="' + esc((ST.conn && ST.conn.url) || '') + '" required></label>' +
      '<label class="field">아이디<input id="phUser" name="username" autocomplete="username" spellcheck="false" required></label>' +
      '<label class="field">비밀번호<input id="phPass" name="password" type="password" autocomplete="current-password" required></label>' +
      '<button class="primary" type="submit" id="phLogin">로그인</button></form>' +
      '<p class="also" id="phMsg" role="status" aria-live="polite">' + esc(msg || '') + '</p></section>';
    $('#phForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = $('#phLogin'); btn.disabled = true; $('#phMsg').textContent = '서버에 연결하는 중';
      try {
        ST.conn = await fx().api('/api/photo/login', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url: $('#phUrl').value, username: $('#phUser').value, password: $('#phPass').value }) });
        renderPanel(); await loadYears();
      } catch (err) { $('#phMsg').textContent = err.message; btn.disabled = false; }
    });
  }
  function onErr(e) {
    if (/로그인/.test(e.message)) { ST.conn = { logged_in: false, url: ST.conn && ST.conn.url }; renderLogin(e.message); }
    else fx().toast(e.message);
  }

  // --- 연결된 상태 ---
  function renderPanel() {
    const u = ST.conn.user || {};
    $('#phPanel').innerHTML =
      '<section class="sec"><div class="sec-head"><h3>연결됨</h3></div><p class="facts"><b>' + esc(u.display_name || u.username || '') + '</b> (' + esc(ST.conn.url) + ')</p>' +
      '<label class="field">연도<select id="phYear"></select></label><button class="ghost" type="button" id="phOut">로그아웃</button></section>' +
      '<section class="sec" id="phLink"><div class="sec-head"><h3>사업과 연결</h3></div><p class="facts" id="phMatch"></p></section>' +
      '<section class="sec" id="phSiteBox"></section>';
    $('#phOut').addEventListener('click', async () => { try { ST.conn = await fx().api('/api/photo/logout', { method: 'POST' }); } catch (e) { /* 무시 */ } renderLogin('로그아웃했습니다.'); });
  }
  async function loadYears() {
    try {
      ST.years = await fx().api('/api/photo/years');
      const sel = $('#phYear');
      sel.innerHTML = '<option value="">모든 연도</option>' + ST.years.map((y) => '<option value="' + y.year + '">' + y.year + '년 (' + y.sites + '곳)</option>').join('');
      if (ST.year == null && ST.years.length) ST.year = ST.years[0].year;
      sel.value = ST.year || '';
      sel.addEventListener('change', () => { ST.year = sel.value ? Number(sel.value) : ''; loadSites(); });
      await loadSites();
    } catch (e) { onErr(e); }
  }
  async function loadSites() {
    setStatus('현장 목록을 받는 중');
    try {
      const name = projectName();
      const r = await fx().api('/api/photo/sites?' + (ST.year ? 'year=' + ST.year + '&' : '') + (name ? 'match=' + encodeURIComponent(name) : ''));
      ST.sites = r.sites; ST.match = r.match;
      $('#phMatch').textContent = name ? ('사업명 "' + name + '"' + (r.match ? ' → ' + (ST.sites.find((s) => s.id === r.match) || {}).name : ' 과 비슷한 현장이 이 연도에는 없습니다')) : '열린 사업이 없습니다.';
      renderSites();
      setStatus(ST.sites.length + '개 현장' + (ST.year ? ' (' + ST.year + '년)' : ''));
      const pick = ST.site && ST.sites.find((s) => s.id === ST.site.id) ? ST.site.id : (r.match || null);
      if (pick) openSite(pick); else $('#phContent').innerHTML = '<p class="also">왼쪽에서 현장을 고르세요.</p>';
    } catch (e) { onErr(e); }
  }
  function renderSites() {
    const box = $('#phSites');
    if (!ST.sites.length) { box.innerHTML = '<p class="also">현장이 없습니다.</p>'; return; }
    box.innerHTML = ST.sites.map((s) => '<button class="step tab" type="button" data-site="' + s.id + '"' + (ST.site && ST.site.id === s.id ? ' aria-current="step"' : '') + '><strong>' + esc(s.name) + (s.id === ST.match ? ' <span class="hint">사업</span>' : '') + '</strong>' +
      '<span>전 ' + (s.before || 0) + ' · 중 ' + (s.during || 0) + ' · 후 ' + (s.after || 0) + (s.last_taken ? ', ' + esc(String(s.last_taken).slice(0, 10)) : '') + '</span></button>').join('');
    box.querySelectorAll('button[data-site]').forEach((b) => b.addEventListener('click', () => openSite(Number(b.dataset.site))));
  }
  async function openSite(id) {
    ST.site = ST.sites.find((s) => s.id === id) || { id, name: '' };
    renderSites();
    $('#phContent').innerHTML = '<p class="also">사진 목록을 받는 중</p>';
    try {
      ST.photos = (await fx().api('/api/photo/sites/' + id + '/photos')).photos;
      renderPhotos();
    } catch (e) { onErr(e); }
  }
  function renderPhotos() {
    const s = ST.site; const ps = ST.photos;
    const sets = {};
    ps.forEach((p) => { const k = p.set_no == null ? '세트 없음' : p.set_no; (sets[k] = sets[k] || []).push(p); });
    const keys = Object.keys(sets).sort((a, b) => (a === '세트 없음') - (b === '세트 없음') || Number(a) - Number(b));
    const cell = (arr) => arr.length ? arr.map((p) => '<button class="thumb" type="button" data-photo="' + p.id + '"><img loading="lazy" alt="' + esc(p.stage_name + ' ' + (p.file_name || '')) + '" src="' + img(p.id, 's') + '"></button>').join('') : '<span class="state">없음</span>';
    let h = '<div class="sec-head"><h3>' + esc(s.name) + '</h3><span class="verdict pass">' + ps.length + '장</span></div>' +
      '<div class="links" style="margin:0 0 12px;display:flex;gap:12px"><a href="/api/photo/sites/' + s.id + '/gpx?name=' + encodeURIComponent(s.name) + '" download>사진 위치 GPX 받기</a>' +
      '<button class="linkish" type="button" id="phBiz">이 사업에 연결 (회사 NAS 사업)</button></div>';
    if (!ps.length) h += '<p class="also">아직 올라온 사진이 없습니다.</p>';
    else h += '<table class="btable phtable"><thead><tr><th>세트</th>' + STAGES.map((x) => '<th>' + x[1] + '</th>').join('') + '</tr></thead><tbody>' +
      keys.map((k) => '<tr><td class="nowrap">' + esc(k === '세트 없음' ? k : k + '세트') + '</td>' + STAGES.map((x) => '<td>' + cell(sets[k].filter((p) => p.stage === x[0])) + '</td>').join('') + '</tr>').join('') + '</tbody></table>';
    $('#phContent').innerHTML = h;
    $('#phBiz').addEventListener('click', () => window.FXBiz && window.FXBiz.saveTo({ name: s.name, source: 'photo', id: '-', link: true,
      what: '준공사진 현장 \'' + s.name + '\'', extra: { site: { id: s.id, name: s.name, year: s.year || ST.year || null } } }));
    $('#phContent').querySelectorAll('button[data-photo]').forEach((b) => b.addEventListener('click', () => showPhoto(Number(b.dataset.photo))));
    const box = $('#phSiteBox');
    if (box) {
      const withPos = ps.filter((p) => p.lat != null).length;
      box.innerHTML = '<div class="sec-head"><h3>현장 요약</h3></div><p class="facts">작업 전 ' + ps.filter((p) => p.stage === 'BEFORE').length + ', 작업 중 ' + ps.filter((p) => p.stage === 'DURING').length + ', 작업 후 ' + ps.filter((p) => p.stage === 'AFTER').length + '장</p>' +
        '<p class="facts">위치가 있는 사진 ' + withPos + '장</p><p class="facts">찍은 사람: ' + esc([...new Set(ps.map((p) => p.author_name).filter(Boolean))].join(', ') || '-') + '</p>';
    }
  }
  function showPhoto(id) {
    const p = ST.photos.find((x) => x.id === id); if (!p) return;
    let d = $('#phDialog');
    if (!d) { d = document.createElement('dialog'); d.id = 'phDialog'; d.className = 'photo-dialog'; document.body.appendChild(d); }
    const pos = p.lat != null ? p.lat.toFixed(6) + ', ' + p.lon.toFixed(6) : '-';
    d.innerHTML = '<figure><img alt="' + esc(p.file_name || '') + '" src="' + img(p.id, 'm') + '"><figcaption><b>' + esc(p.stage_name) + (p.set_no != null ? ' · ' + p.set_no + '세트' : '') + '</b><br>' +
      esc(String(p.taken_at || '').replace('T', ' ').slice(0, 16)) + (p.author_name ? ', ' + esc(p.author_name) : '') + '<br>' + esc(p.address || '') + '<br><span class="num">' + pos + '</span>' + (p.memo ? '<br>' + esc(p.memo) : '') + '</figcaption></figure>' +
      '<div class="dialog-actions"><a class="ghost" href="' + img(p.id, 'full') + '" target="_blank" rel="noopener">원본 크기로 열기</a>' + (p.lat != null ? '<a class="ghost" href="https://map.kakao.com/link/map/' + encodeURIComponent(p.file_name || '사진') + ',' + p.lat + ',' + p.lon + '" target="_blank" rel="noopener">지도에서 보기</a>' : '') + '<button class="primary narrow" type="button" id="phClose">닫기</button></div>';
    d.querySelector('#phClose').addEventListener('click', () => d.close());
    d.showModal();
  }
  window.FXPhotos = { open };
})();
