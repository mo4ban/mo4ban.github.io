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
      '<section class="sec"><div class="sec-head"><h3>연결됨</h3></div><p class="facts ph-who"><i class="st-dot" aria-hidden="true"></i><b>' + esc(u.display_name || u.username || '') + '</b>' + (u.role === 'admin' && !/관리자/.test(u.display_name || u.username || '') ? ' · 관리자' : '') + '</p>' +
      '<label class="field">연도<select id="phYear"></select></label><button class="btn danger" type="button" id="phOut">로그아웃</button></section>' +
      '<section class="sec" id="phLink"><div class="sec-head"><h3>사업과 연결</h3></div><p class="facts" id="phMatch"></p></section>' +
      '<section class="sec" id="phSiteBox"></section>' +
      '<section class="sec"><div class="sec-head"><h3>준공사진 관리</h3></div><p class="facts">직원 계정 · 휴지통 사진 되살리기 · NAS 폴더 가져오기 · 폴더 권한 점검</p>' +
      (!u.role || u.role === 'admin'
        ? '<button class="primary" type="button" id="phAdm">관리 열기</button>'
        : '<p class="facts">지금은 직원 계정(' + esc(u.display_name || u.username || '') + ')으로 연결돼 있어 열 수 없습니다. 준공사진 <b>관리자 계정</b>으로 로그인하세요.</p>' +
          '<button class="primary" type="button" id="phAdmLogin">관리자로 다시 로그인</button>') +
      '</section>';
    const adm = $('#phAdm'); if (adm) adm.addEventListener('click', renderAdmin);
    const al = $('#phAdmLogin');
    if (al) al.addEventListener('click', async () => { try { ST.conn = await fx().api('/api/photo/logout', { method: 'POST' }); } catch (e) { /* 무시 */ } renderLogin('준공사진 관리자 아이디로 로그인하세요.'); });
    $('#phOut').addEventListener('click', async () => { try { ST.conn = await fx().api('/api/photo/logout', { method: 'POST' }); } catch (e) { /* 무시 */ } renderLogin('로그아웃했습니다.'); });
  }
  // --- 준공사진 관리 (준공사진 서버 /admin 화면과 같은 기능) ---
  const A = (path, opt) => fx().api('/api/photo/admin/' + path, opt);
  const J = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  const when = (t) => { if (!t) return '-'; const d = new Date(typeof t === 'number' && t < 1e12 ? t * 1000 : t); return isNaN(d) ? String(t) : d.toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }); };
  function renderAdmin() {
    ST.site = null; renderSites();
    setStatus('준공사진 관리');
    $('#phContent').innerHTML = '<div class="ph-adm"><h2>준공사진 관리</h2><p class="also" id="paMsg" role="status" aria-live="polite"></p>' +
      '<section class="ph-card"><h3>직원 계정</h3>' +
      '<form class="ph-row" id="paAdd"><input id="paU" placeholder="아이디 (영문·숫자)" required spellcheck="false" autocomplete="off"><input id="paN" placeholder="이름 (사진에 표시)" required>' +
      '<input id="paP" type="password" placeholder="처음 비밀번호 (8자+, 숫자·문자)" autocomplete="new-password" required><select id="paR"><option value="staff">직원</option><option value="admin">관리자</option></select><button class="btn pri">추가</button></form>' +
      '<p class="facts">퇴사·분실 때 \'사용 중지\'를 누르면 그 계정의 모든 폰이 바로 로그아웃됩니다.</p>' +
      '<table class="st-tbl"><thead><tr><th>이름</th><th>아이디</th><th>권한</th><th>마지막 사용</th><th></th></tr></thead><tbody id="paUsers"><tr><td colspan="5" class="st-empty">받는 중</td></tr></tbody></table></section>' +
      '<section class="ph-card"><h3>휴지통 <span class="facts">앱에서 지운 사진 (NAS 현장 폴더의 .휴지통에 보관)</span></h3>' +
      '<table class="st-tbl"><thead><tr><th>현장</th><th>사진</th><th>지운 사람</th><th>지운 때</th><th></th></tr></thead><tbody id="paTrash"><tr><td colspan="5" class="st-empty">받는 중</td></tr></tbody></table></section>' +
      '<section class="ph-card"><h3>NAS 폴더 가져오기</h3><p class="facts">연도 폴더 밖에 있는 현장 폴더(예전 업로드, 직접 넣은 폴더)를 연도 폴더로 옮기고 앱에 등록합니다. 서버가 10분마다 자동으로도 합니다.</p>' +
      '<button class="btn line" type="button" id="paScan">지금 가져오기</button></section>' +
      '<section class="ph-card"><h3>NAS 폴더 권한 점검</h3><p class="facts">\'고칠 것\'은 서버가 만들고 아직 DSM 예약 작업(5분마다)이 처리하지 않은 것입니다. [권한 고치기]는 그런 것을 예약 작업 목록에 다시 올립니다.</p>' +
      '<div class="ph-row"><button class="btn line" type="button" id="paPC">점검</button><button class="btn line" type="button" id="paPF">권한 고치기</button></div><div id="paPerm"></div></section>' +
      '<section class="ph-card"><h3>내 비밀번호 바꾸기</h3><form class="ph-row" id="paPw"><input id="paCur" type="password" placeholder="지금 비밀번호" autocomplete="current-password" required>' +
      '<input id="paNew" type="password" placeholder="새 비밀번호 (8자+)" autocomplete="new-password" required><button class="btn pri">바꾸기</button></form></section></div>';
    const msg = (t) => { $('#paMsg').textContent = t || ''; };
    const fail = (e) => { if (/로그인이 끝/.test(e.message)) onErr(e); else msg(e.message); };
    $('#paAdd').addEventListener('submit', async (e) => {
      e.preventDefault(); msg();
      try { await A('admin/users', J('POST', { username: $('#paU').value.trim(), display_name: $('#paN').value, password: $('#paP').value, role: $('#paR').value })); e.target.reset(); msg('계정을 추가했습니다.'); loadUsers(); } catch (er) { fail(er); }
    });
    $('#paScan').addEventListener('click', async () => {
      msg('가져오는 중');
      try { const r = await A('admin/rescan', { method: 'POST' }); msg('현장 ' + r.moved_sites + '곳을 옮기고 사진 ' + r.added_photos + '장을 등록했습니다.'); } catch (er) { fail(er); }
    });
    $('#paPC').addEventListener('click', loadPerm);
    $('#paPF').addEventListener('click', async () => {
      try { await A('admin/permissions/repair', { method: 'POST' }); msg('권한 고치기를 시작했습니다. 사진이 많으면 몇 분 걸립니다. 잠시 뒤 [점검]을 눌러 확인하세요.'); } catch (er) { fail(er); }
    });
    $('#paPw').addEventListener('submit', async (e) => {
      e.preventDefault(); msg();
      try { await A('me/password', J('POST', { current: $('#paCur').value, new: $('#paNew').value })); e.target.reset(); msg('비밀번호를 바꿨습니다.'); } catch (er) { fail(er); }
    });
    async function loadUsers() {
      const tb = $('#paUsers'); if (!tb) return;
      let rows; try { rows = await A('admin/users'); } catch (er) { tb.innerHTML = '<tr><td colspan="5" class="st-empty">' + esc(er.message) + '</td></tr>'; return; }
      tb.innerHTML = rows.map((u) => '<tr' + (u.active ? '' : ' class="st-off"') + '><td><b>' + esc(u.display_name) + '</b>' + (u.active ? '' : ' <span class="st-chip off">중지</span>') + '</td><td>' + esc(u.username) + '</td>' +
        '<td>' + (u.role === 'admin' ? '관리자' : '직원') + '</td><td>' + esc(when(u.last_seen)) + '</td>' +
        '<td class="st-acts"><button class="btn sm ' + (u.active ? 'danger' : 'line') + '" data-act="' + u.id + '">' + (u.active ? '사용 중지' : '다시 사용') + '</button><button class="btn line sm" data-pw="' + u.id + '">비밀번호 재설정</button></td></tr>').join('');
      tb.querySelectorAll('[data-act]').forEach((b) => b.addEventListener('click', async () => {
        const u = rows.find((x) => x.id === +b.dataset.act);
        if (u.active && !confirm(u.display_name + ' 계정을 중지할까요? 모든 폰에서 로그아웃됩니다.')) return;
        try { await A('admin/users/' + u.id, J('PATCH', { active: !u.active })); loadUsers(); } catch (er) { fail(er); }
      }));
      tb.querySelectorAll('[data-pw]').forEach((b) => b.addEventListener('click', async () => {
        const u = rows.find((x) => x.id === +b.dataset.pw);
        const pw = prompt(u.display_name + '의 새 비밀번호 (8자 이상, 숫자·문자 섞기)'); if (!pw) return;
        try { await A('admin/users/' + u.id, J('PATCH', { password: pw })); msg('비밀번호를 바꿨습니다. ' + u.display_name + ' 님은 모든 폰에서 다시 로그인해야 합니다.'); } catch (er) { fail(er); }
      }));
    }
    async function loadTrash() {
      const tb = $('#paTrash'); if (!tb) return;
      let rows; try { rows = await A('admin/trash'); } catch (er) { tb.innerHTML = '<tr><td colspan="5" class="st-empty">' + esc(er.message) + '</td></tr>'; return; }
      tb.innerHTML = rows.length ? rows.map((p) => '<tr><td>' + esc(p.year + ' / ' + p.site) + '</td><td>' + esc(p.file_name) + '</td><td>' + esc(p.deleted_by || '-') + '</td><td>' + esc(when(p.deleted_at)) + '</td>' +
        '<td class="st-acts"><button class="btn line sm" data-rs="' + p.id + '">되살리기</button></td></tr>').join('') : '<tr><td colspan="5" class="st-empty">비어 있음</td></tr>';
      tb.querySelectorAll('[data-rs]').forEach((b) => b.addEventListener('click', async () => {
        b.disabled = true;
        try { await A('admin/photos/' + b.dataset.rs + '/restore', { method: 'POST' }); msg('사진을 되살렸습니다.'); loadTrash(); } catch (er) { b.disabled = false; fail(er); }
      }));
    }
    async function loadPerm() {
      const box = $('#paPerm'); box.innerHTML = '<p class="facts">점검하는 중</p>';
      let rows; try { rows = await A('admin/permissions'); } catch (er) { box.innerHTML = ''; fail(er); return; }
      const bad = rows.filter((r) => !r.ok).length;
      box.innerHTML = '<p class="facts">' + (bad ? '<b class="ph-bad">고칠 것 ' + bad + '개</b>' : '모두 정상') + ' · ' + rows.length + '개 점검</p>' +
        '<table class="st-tbl"><thead><tr><th>상태</th><th>종류</th><th>위치</th><th>소유자</th><th>그룹</th><th>권한</th><th>확장 속성(ACL)</th></tr></thead><tbody>' +
        rows.map((r) => '<tr' + (r.ok ? '' : ' class="ph-bad"') + '><td>' + (r.ok ? '정상' : '고칠 것') + '</td><td>' + esc(r.kind) + '</td><td>' + esc(r.path) + '</td><td>' + esc(r.uid) + '</td><td>' + esc(r.gid) + '</td><td>' + esc(r.mode) + '</td><td>' + esc((r.xattrs || []).join(', ') || '-') + '</td></tr>').join('') +
        '</tbody></table>';
    }
    loadUsers(); loadTrash();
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
      '<div class="dialog-actions"><a class="btn line" href="' + img(p.id, 'full') + '" target="_blank" rel="noopener">원본 크기로 열기</a>' + (p.lat != null ? '<a class="btn line" href="https://map.kakao.com/link/map/' + encodeURIComponent(p.file_name || '사진') + ',' + p.lat + ',' + p.lon + '" target="_blank" rel="noopener">지도에서 보기</a>' : '') + '<button class="btn pri" type="button" id="phClose">닫기</button></div>';
    d.querySelector('#phClose').addEventListener('click', () => d.close());
    d.showModal();
  }
  window.FXPhotos = { open };
})();
