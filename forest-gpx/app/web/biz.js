// 사업: NAS 산림사업 서버의 사업 목록·사업 대시보드 (사무실 PC 여러 대가 같은 목록을 씀)
(function () {
  'use strict';
  const $ = (s, el) => (el || document).querySelector(s);
  const fx = () => window.FX;
  const esc = (s) => fx().esc(s == null ? '' : String(s));
  const STATUSES = ['입찰 준비', '진행 중', '준공'];
  const KINDS = ['설계서', '경계', '필지', '보고서', '사진', '도면', '기타'];
  const ST = { conn: null, year: '', status: '', q: '', list: [], cur: null, files: [] };
  try { ST.year = localStorage.getItem('fx.bizYear') || ''; } catch (e) { /* 무시 */ }

  // 서버 오류의 자세한 내용(비슷한 사업·다른 PC 수정)까지 받는 요청
  async function call(path, opts) {
    let r;
    try { r = await fetch(path, opts); } catch (e) { throw new Error('프로그램 내부 서버에 연결하지 못했습니다. (' + e.message + ')'); }
    const ct = r.headers.get('content-type') || '';
    const body = ct.includes('json') ? await r.json() : await r.text();
    if (!r.ok) {
      const d = body && body.detail;
      const err = new Error((d && d.message) || d || r.statusText);
      err.status = r.status; err.detail = d && typeof d === 'object' ? d : null;
      throw err;
    }
    return body;
  }
  const json = (method, data) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
  const root = () => $('#bzMain');
  const pill = (s) => '<span class="bz-pill" data-s="' + esc(s) + '">' + esc(s) + '</span>';
  const when = (t) => { if (!t) return ''; const d = new Date(t * 1000), n = new Date(); return d.toDateString() === n.toDateString() ? '오늘 ' + d.toTimeString().slice(0, 5) : (d.getMonth() + 1) + '-' + String(d.getDate()).padStart(2, '0'); };
  const span = (p) => (p.start_date || p.end_date) ? (p.start_date || '').slice(5) + ' ~ ' + (p.end_date || '').slice(5) : '';
  const size = (n) => n < 1024 ? n + 'B' : n < 1048576 ? (n / 1024).toFixed(0) + 'KB' : (n / 1048576).toFixed(1) + 'MB';
  function onErr(e) {
    if (e.status === 401 || /로그인/.test(e.message)) { ST.conn = { logged_in: false, url: ST.conn && ST.conn.url }; renderLogin(e.message); }
    else fx().toast(e.message);
  }

  async function open() {
    const m = location.hash.match(/^#\/biz\/([\w-]+)/);
    if (!ST.conn) { try { ST.conn = await call('/api/biz/status'); } catch (e) { ST.conn = { logged_in: false }; } }
    if (!ST.conn.logged_in) return renderLogin();
    if (m) return openProject(m[1]);
    return loadList();
  }

  // --- 로그인 ---
  function renderLogin(msg) {
    root().innerHTML =
      '<div class="bz-login"><h1>사업</h1><p class="facts">회사 NAS 의 <b>산림사업 서버</b>에 연결하면 사무실 PC 여러 대가 같은 사업 목록과 사업 파일을 씁니다. ' +
      '서버 설치는 <b>산림사업_서버.zip</b> 안의 설치 안내를 따르세요.</p>' +
      '<form id="bzForm"><label class="field">서버 주소<input id="bzUrl" placeholder="예: https://회사주소.myds.me:5444" autocomplete="url" spellcheck="false" value="' + esc((ST.conn && ST.conn.url) || '') + '" required></label>' +
      '<label class="field">아이디<input id="bzUser" autocomplete="username" spellcheck="false" required></label>' +
      '<label class="field">비밀번호<input id="bzPass" type="password" autocomplete="current-password" required></label>' +
      '<button class="primary" type="submit" id="bzLogin">연결</button></form>' +
      '<p class="also" id="bzMsg" role="status" aria-live="polite">' + esc(msg || '') + '</p></div>';
    $('#bzForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = $('#bzLogin'); btn.disabled = true; $('#bzMsg').textContent = '서버에 연결하는 중';
      try {
        ST.conn = await call('/api/biz/login', json('POST', { url: $('#bzUrl').value, username: $('#bzUser').value, password: $('#bzPass').value }));
        open();
      } catch (err) { $('#bzMsg').textContent = err.message; btn.disabled = false; }
    });
  }

  // --- 사업 목록 ---
  async function loadList() {
    let years = [];
    try {
      years = await call('/api/biz/years');
      const qs = new URLSearchParams();
      if (ST.year) qs.set('year', ST.year);
      if (ST.status) qs.set('status', ST.status);
      if (ST.q) qs.set('q', ST.q);
      ST.list = (await call('/api/biz/projects?' + qs)).items;
    } catch (e) { return onErr(e); }
    const cnt = (s) => ST.list.filter((p) => p.status === s).length;
    const u = ST.conn.user || {};
    root().innerHTML =
      '<div class="bz-head"><h1>사업 <span class="num">' + ST.list.length + '</span>개</h1>' +
      '<span class="facts">' + (ST.year ? ST.year + '년 · ' : '') + STATUSES.map((s) => s + ' ' + cnt(s)).join(' · ') + '</span>' +
      '<div class="bz-tools"><select id="bzYear" aria-label="연도"><option value="">모든 연도</option>' +
      years.map((y) => '<option value="' + y.year + '">' + y.year + '년 (' + y.projects + ')</option>').join('') + '</select>' +
      '<select id="bzStatus" aria-label="상태"><option value="">전체 상태</option>' + STATUSES.map((s) => '<option>' + s + '</option>').join('') + '</select>' +
      '<input id="bzQ" type="search" placeholder="사업명·지역·발주처 검색" value="' + esc(ST.q) + '">' +
      '<button class="btn pri" type="button" id="bzNew" title="착수계(엑셀·PDF·한글)를 올리면 칸이 채워집니다"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3v10M3 8h10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>새 사업</button></div></div>' +
      '<div class="bz-grid">' + (ST.list.length ? ST.list.map(card).join('') :
        '<p class="facts bz-empty">사업이 없습니다. <b>+ 새 사업</b>에 착수계를 올려 만들거나(목록에 끌어다 놓아도 됨), 사업분석·경계추출 결과에서 \'이 사업에 저장\'을 누르세요.</p>') + '</div>' +
      '<p class="facts bz-conn"><i class="st-dot" aria-hidden="true"></i>서버 연결됨 · <b>' + esc(u.display_name || u.username || '') + '</b>' +
      '<button class="btn danger sm" type="button" id="bzOut">연결 끊기</button></p>';
    $('#bzYear').value = ST.year; $('#bzStatus').value = ST.status;
    $('#bzYear').addEventListener('change', (e) => { ST.year = e.target.value; try { localStorage.setItem('fx.bizYear', ST.year); } catch (x) { /* 무시 */ } loadList(); });
    $('#bzStatus').addEventListener('change', (e) => { ST.status = e.target.value; loadList(); });
    let t; $('#bzQ').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { ST.q = e.target.value.trim(); loadList().then(() => { const q = $('#bzQ'); q.focus(); q.setSelectionRange(q.value.length, q.value.length); }); }, 300); });
    $('#bzNew').addEventListener('click', () => editDialog(null));
    $('#bzOut').addEventListener('click', async () => { try { ST.conn = await call('/api/biz/logout', { method: 'POST' }); } catch (e) { /* 무시 */ } renderLogin('연결을 끊었습니다.'); });
  }
  function card(p) {
    const sub = [p.region, span(p), '수정 ' + when(p.updated_at)].filter(Boolean).join(' · ');
    return '<a class="bz-card" href="#/biz/' + esc(p.id) + '"><div class="bz-card-t"><b>' + esc(p.name) + '</b>' + pill(p.status) + '</div>' +
      '<div class="facts">' + esc(sub) + '</div>' +
      '<dl class="bz-kv"><div><dt>발주처</dt><dd>' + esc(p.client || '-') + '</dd></div><div><dt>파일</dt><dd>' + p.files + '개</dd></div>' +
      '<div><dt>고친 사람</dt><dd>' + esc(p.updated_by_name || p.created_by_name || '-') + '</dd></div></dl></a>';
  }

  // --- 사업 하나 (대시보드) ---
  async function openProject(pid) {
    try {
      ST.cur = await call('/api/biz/projects/' + encodeURIComponent(pid));
      ST.files = await call('/api/biz/projects/' + encodeURIComponent(pid) + '/files');
    } catch (e) { if (e.status === 404) { fx().toast(e.message); location.hash = '#/biz'; return; } return onErr(e); }
    const p = ST.cur;
    const sub = [p.region, span(p), 'NAS 사업 폴더 산림사업\\' + p.folder.replace(/\//g, '\\')].filter(Boolean).join(' · ');
    const byKind = KINDS.map((k) => [k, ST.files.filter((f) => f.kind === k).length]).filter((x) => x[1]);
    const links = p.links || {};
    root().innerHTML =
      '<div class="bz-dhead"><div><div class="facts"><a href="#/biz">사업</a> ‹ ' + p.year + '</div><h1>' + esc(p.name) + '</h1><div class="facts">' + esc(sub) + '</div></div>' +
      '<div class="bz-acts">' + pill(p.status) + '<button class="btn line" type="button" id="bzEdit">정보 고치기</button>' +
      '<label class="btn pri bz-up">자료 넣기<input type="file" id="bzFile" multiple hidden></label></div></div>' +
      '<div class="bz-tiles">' +
      '<section class="bz-tile"><h3>사업 정보</h3><dl class="bz-rows">' +
      row('연도', p.year + '년') + row('지역', p.region) + row('발주처', p.client) + row('기간', (p.start_date || '') + (p.end_date ? ' ~ ' + p.end_date : '')) +
      row('입찰 공고번호', links.bid_no) + row('만든 사람', (p.created_by_name || '') + ' · ' + when(p.created_at)) + row('고친 사람', (p.updated_by_name || '') + ' · ' + when(p.updated_at)) + '</dl>' +
      (p.memo ? '<p class="bz-memo">' + esc(p.memo) + '</p>' : '') + '</section>' +
      designTile(links.design) + boundaryTile(links.boundary) + parcelTile(links.parcels) + bidTile(links.bid) + photoTile(links.photo_site) +
      '<section class="bz-tile"><h3>파일 <span class="num">' + ST.files.length + '</span></h3>' +
      (byKind.length ? '<p class="bz-chips">' + byKind.map((k) => '<span class="bz-chip">' + esc(k[0]) + ' ' + k[1] + '</span>').join('') + '</p>' : '<p class="facts">아직 없음. \'자료 넣기\'로 올리면 NAS 사업 폴더에 저장됩니다.</p>') +
      '</section></div>' +
      '<section class="bz-files"><div class="bz-fhead"><h3>이 사업의 파일 (NAS 사업 폴더)</h3><label class="facts">넣을 종류 <select id="bzKind">' + KINDS.map((k) => '<option>' + k + '</option>').join('') + '</select></label></div>' +
      (ST.files.length ? '<table class="bz-ftab"><tbody>' + ST.files.map(frow).join('') + '</tbody></table>' : '<p class="facts">파일을 이 화면에 끌어다 놓거나 \'자료 넣기\'를 누르세요.</p>') + '</section>' +
      '<p class="facts bz-del"><button class="btn danger sm" type="button" id="bzDel">목록에서 지우기</button> <span>NAS 폴더와 파일은 남습니다</span></p>';
    $('#bzEdit').addEventListener('click', () => editDialog(p));
    livePhoto(links.photo_site);
    const mk = $('#bzMkSite');
    if (mk) mk.addEventListener('click', async () => {
      mk.disabled = true;
      try { const r = await call('/api/biz/projects/' + encodeURIComponent(p.id) + '/photo-site', { method: 'POST' }); fx().toast(r.photo_note); openProject(p.id); }
      catch (e) { mk.disabled = false; fx().toast(e.message, 8000); }
    });
    $('#bzFile').addEventListener('change', (e) => upload(e.target.files));
    $('#bzDel').addEventListener('click', async () => {
      if (!confirm('\'' + p.name + '\' 사업을 목록에서 지울까요? NAS 폴더의 파일은 그대로 남습니다.')) return;
      try { await call('/api/biz/projects/' + encodeURIComponent(p.id), { method: 'DELETE' }); fx().toast('지웠습니다'); location.hash = '#/biz'; } catch (e) { onErr(e); }
    });
    root().querySelectorAll('[data-fdel]').forEach((b) => b.addEventListener('click', async () => {
      const f = ST.files.find((x) => String(x.id) === b.dataset.fdel);
      if (!confirm('\'' + f.name + '\' 을 지울까요? (NAS 휴지통으로 옮김)')) return;
      try { await call('/api/biz/projects/' + encodeURIComponent(p.id) + '/files/' + f.id, { method: 'DELETE' }); openProject(p.id); } catch (e) { onErr(e); }
    }));
  }
  const won = (n) => n == null ? '-' : n >= 1e8 ? (Math.floor(n / 1e8) + '억 ' + (Math.round(n % 1e8 / 1e4) ? Math.round(n % 1e8 / 1e4).toLocaleString('ko-KR') + '만' : '')).trim() : Math.round(n / 1e4).toLocaleString('ko-KR') + '만';
  function designTile(d) {
    const head = '<section class="bz-tile"><div class="bz-th"><h3>설계·원가</h3><a href="#/analysis">사업분석 열기 ›</a></div>';
    if (!d) return head + '<p class="facts">아직 없음. 사업분석에서 설계서를 열고 \'이 사업에 저장\'을 누르세요.</p></section>';
    return head + '<p class="bz-big">' + won(d.contract) + '<small>도급액</small></p><dl class="bz-rows">' +
      row('낙찰금액', d.award_amount ? won(d.award_amount) : '') + row('예상 수익률', d.margin_pct != null ? d.margin_pct + '%' : '') +
      row('필지', d.parcels ? d.parcels + '필지' + (d.work_ha ? ' · ' + d.work_ha + 'ha' : '') : '') + row('소재지', d.site) + row('저장', d.at) + '</dl></section>';
  }
  function boundaryTile(b) {
    const head = '<section class="bz-tile"><div class="bz-th"><h3>사업대상지 경계</h3><a href="#/boundary">경계추출 열기 ›</a></div>';
    if (!b) return head + '<p class="facts">아직 없음. 경계추출에서 점검을 마친 뒤 \'이 사업에 저장\'을 누르세요.</p></section>';
    return head + '<p class="bz-big">' + esc(b.area || '-') + '<small>' + (b.zones ? '구역 ' + b.zones : '') + '</small></p><dl class="bz-rows">' +
      row('GPX', b.gpx) + row('DXF', b.dxf) + row('도면', b.drawing) + row('저장', b.at) + '</dl></section>';
  }

  function parcelTile(c) {
    const head = '<section class="bz-tile"><div class="bz-th"><h3>필지</h3><a href="#/parcels">필지정보통합조회 열기 ›</a></div>';
    if (!c) return head + '<p class="facts">아직 없음. 필지정보통합조회에서 필지를 고르고 \'이 사업에 저장\'을 누르세요.</p></section>';
    const ow = Object.entries(c.owners || {}).map((x) => x[0] + ' ' + x[1]).join(' · ');
    return head + '<p class="bz-big">' + c.count + '필지<small>' + (c.area_ha != null ? c.area_ha + 'ha' : '') + '</small></p><dl class="bz-rows">' +
      row('소유', ow) + row('필지', (c.names || []).join(', ') + (c.count > (c.names || []).length ? ' 외' : '')) + row('엑셀', c.xlsx) + row('저장', c.at) + '</dl></section>';
  }
  function bidTile(b) {
    const head = '<section class="bz-tile"><div class="bz-th"><h3>입찰</h3><a href="#/bids">입찰정보 열기 ›</a></div>';
    if (!b) return head + '<p class="facts">아직 없음. 입찰정보에서 공고 옆 \'사업에 연결\'을 누르세요.</p></section>';
    return head + '<p class="bz-big">' + (b.winner ? '낙찰' : '입찰') + '<small>' + esc(b.close ? '마감 ' + String(b.close).slice(0, 10) : '') + '</small></p><dl class="bz-rows">' +
      row('공고번호', (b.no || '') + (b.ord ? '-' + b.ord : '')) + row('공고명', b.name) + row('공고기관', b.org) + row('추정가격', b.presmpt ? won(Number(b.presmpt)) : '') +
      row('낙찰업체', b.winner) + row('낙찰금액', b.amount ? won(Number(b.amount)) + (b.rate ? ' (' + b.rate + '%)' : '') : '') + row('참가', b.participants ? b.participants + '곳' : '') + '</dl></section>';
  }
  function photoTile(ps) {
    const head = '<section class="bz-tile"><div class="bz-th"><h3>준공사진</h3><a href="#/photos">준공사진 열기 ›</a></div>';
    if (!ps) return head + '<p class="facts">아직 연결된 준공사진 현장이 없습니다.</p><button class="btn line" type="button" id="bzMkSite">준공사진 현장 만들기 (사업명으로)</button></section>';
    return head + '<p class="bz-big" id="bzPhotoBig">…<small>' + esc(ps.name) + '</small></p><dl class="bz-rows" id="bzPhotoRows">' + row('현장', ps.name) + row('연도', ps.year) + '</dl></section>';
  }
  async function livePhoto(ps) {  // 준공사진 서버에서 지금 장수 (연결 안 됐으면 그대로)
    const big = $('#bzPhotoBig'); if (!ps || !big) return;
    try {
      const r = await fx().api('/api/photo/sites' + (ps.year ? '?year=' + ps.year : ''));
      const st = (r.sites || []).find((x) => x.id === ps.id);
      if (!st) { big.innerHTML = '-<small>준공사진 서버에서 현장을 못 찾음</small>'; return; }
      const n = (st.before || 0) + (st.during || 0) + (st.after || 0);
      big.innerHTML = n + '장<small>전 ' + (st.before || 0) + ' · 중 ' + (st.during || 0) + ' · 후 ' + (st.after || 0) + '</small>';
      $('#bzPhotoRows').insertAdjacentHTML('beforeend', row('마지막 사진', st.last_taken ? String(st.last_taken).slice(0, 16).replace('T', ' ') : ''));
    } catch (e) { big.innerHTML = '-<small>준공사진 서버 연결 안 됨</small>'; }
  }

  // --- 다른 기능에서 '이 사업에 저장' ---
  function guessYear(name) { const m = String(name || '').match(/20\d\d/); return m ? Number(m[0]) : new Date().getFullYear(); }
  async function saveTo(o) {
    let d = $('#bzSaveDlg');
    if (!d) { d = document.createElement('dialog'); d.id = 'bzSaveDlg'; d.setAttribute('aria-label', '이 사업에 저장'); document.body.appendChild(d); }
    try { ST.conn = await call('/api/biz/status'); } catch (e) { ST.conn = { logged_in: false }; }
    if (!ST.conn.logged_in) {
      d.innerHTML = '<h2>이 사업에 저장</h2><p class="facts">먼저 <b>사업</b> 메뉴에서 회사 NAS 산림사업 서버에 연결하세요.</p><div class="dialog-actions"><button class="btn line" type="button" id="bsClose">닫기</button><a class="btn pri" href="#/biz" id="bsGo">사업 메뉴로</a></div>';
      d.showModal(); $('#bsClose').onclick = $('#bsGo').onclick = () => d.close(); return;
    }
    const name = (o.name || '').trim();
    let cands = [];
    try { if (name) cands = (await call('/api/biz/match?' + new URLSearchParams({ name, year: guessYear(name) }))).items; } catch (e) { return onErr(e); }
    let last = null; try { last = JSON.parse(localStorage.getItem('fx.bizLast') || 'null'); } catch (e) { /* 무시 */ }
    if (last && !cands.some((c) => c.id === last.id)) cands.push(Object.assign({ last: true }, last));
    const opt = (c, i) => '<label class="bs-opt"><input type="radio" name="bsP" value="' + esc(c.id) + '"' + (i === 0 ? ' checked' : '') + '><span><b>' + esc(c.name) + '</b> <span class="facts">' + esc(c.year || '') +
      (c.score != null ? ' · 이름 ' + Math.round(c.score * 100) + '% 비슷' : '') + (c.last ? ' · 지난번 저장한 사업' : '') + '</span></span></label>';
    d.innerHTML = '<form method="dialog" id="bsForm"><h2>' + (o.link ? '사업에 연결 (회사 NAS)' : '이 사업에 저장 (회사 NAS)') + '</h2><p class="facts">' + (o.link ? esc(o.what) + '을(를) 고른 사업에 연결합니다. 사업 화면에 보입니다.' : esc(o.what || '결과 파일') + '을(를) 사업 폴더에 올리고, 사업 화면에 요약을 남깁니다. 같은 이름 파일은 새것으로 바뀝니다(예전 것은 NAS 휴지통).') + '</p>' +
      '<div class="bs-list">' + cands.map(opt).join('') +
      '<label class="bs-opt"><input type="radio" name="bsP" value="__new"' + (cands.length ? '' : ' checked') + '><span><b>새 사업 만들기</b><span class="bs-new"><input id="bsName" maxlength="120" value="' + esc(name) + '" aria-label="사업명"><input id="bsYear" type="number" min="2000" max="2100" value="' + guessYear(name) + '" aria-label="연도"></span></span></label></div>' +
      '<p class="also" id="bsMsg" role="status" aria-live="polite"></p><div class="dialog-actions"><button class="btn line" type="button" id="bsClose">닫기</button><button class="btn pri" type="submit" id="bsOk">저장</button></div></form>';
    d.showModal();
    $('#bsClose').onclick = () => d.close();
    $('#bsName').addEventListener('focus', () => { d.querySelector('input[value="__new"]').checked = true; });
    let force = false;
    $('#bsForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const ok = $('#bsOk'), msg = $('#bsMsg');
      let pid = (d.querySelector('input[name=bsP]:checked') || {}).value;
      ok.disabled = true;
      try {
        if (pid === '__new') {
          msg.textContent = '사업을 만드는 중';
          try {
            const p = await call('/api/biz/projects', json('POST', { name: $('#bsName').value.trim(), year: Number($('#bsYear').value), force }));
            pid = p.id;
            if (p.photo_note) fx().toast(p.photo_note, 8000);
          } catch (err) {
            if (err.status === 409 && err.detail && err.detail.similar) {
              force = true; ok.disabled = false;
              const list = $('.bs-list', d);
              err.detail.similar.filter((c) => !d.querySelector('input[value="' + c.id + '"]')).forEach((c) => list.insertAdjacentHTML('afterbegin', opt(c, 1)));
              msg.textContent = '비슷한 사업이 이미 있습니다. 위 목록에서 고르거나, 다른 사업이면 \'저장\'을 한 번 더 누르세요.';
              return;
            }
            throw err;
          }
        }
        msg.textContent = 'NAS 에 올리는 중';
        const r = await call('/api/biz/save', json('POST', Object.assign({ pid, source: o.source, id: o.id }, o.extra || {})));
        try { localStorage.setItem('fx.bizLast', JSON.stringify({ id: r.project.id, name: r.project.name, year: r.project.year })); } catch (x) { /* 무시 */ }
        d.innerHTML = '<h2>' + (r.files.length ? '저장했습니다' : '연결했습니다') + '</h2><p class="facts"><b>' + esc(r.project.name) + '</b>' + (r.files.length ? ' 사업 폴더에 ' + r.files.length + '개 파일' : ' 사업에 연결') + '</p><ul class="bs-files">' +
          r.files.map((f) => '<li>' + esc(f.kind) + ' · ' + esc(f.name) + '</li>').join('') + '</ul>' +
          '<div class="dialog-actions"><button class="btn line" type="button" id="bsClose">닫기</button><a class="btn pri" href="#/biz/' + esc(r.project.id) + '" id="bsGo">사업 화면 열기</a></div>';
        $('#bsClose').onclick = $('#bsGo').onclick = () => d.close();
      } catch (err) { ok.disabled = false; msg.textContent = err.message; }
    });
  }
  const row = (k, v) => '<div><dt>' + esc(k) + '</dt><dd>' + esc(v || '-') + '</dd></div>';
  function frow(f) {
    const href = '/api/biz/projects/' + encodeURIComponent(ST.cur.id) + '/files/' + f.id + '?name=' + encodeURIComponent(f.name);
    return '<tr><td><a href="' + href + '" download="' + esc(f.name) + '">' + esc(f.name) + '</a></td><td>' + esc(f.kind) + '</td>' +
      '<td class="num">' + size(f.size) + '</td><td>' + esc([f.source, f.uploaded_by, when(f.created_at)].filter(Boolean).join(' · ')) + '</td>' +
      '<td><button class="btn danger sm" type="button" data-fdel="' + f.id + '">지우기</button></td></tr>';
  }
  async function upload(list, replace) {
    if (!list || !list.length || !ST.cur) return;
    const fd = new FormData();
    Array.from(list).forEach((f) => fd.append('files', f, f.name));
    const kind = ($('#bzKind') || {}).value || '기타';
    fx().toast(list.length + '개 올리는 중');
    try {
      await call('/api/biz/projects/' + encodeURIComponent(ST.cur.id) + '/files?kind=' + encodeURIComponent(kind) + (replace ? '&replace=true' : ''), { method: 'POST', body: fd });
      fx().toast('올렸습니다'); openProject(ST.cur.id);
    } catch (e) { onErr(e); }
  }

  // --- 새 사업 / 정보 고치기 ---
  // 착수계(엑셀·PDF·한글) → 새 사업 칸 채우기
  const START_LABELS = { name: '사업명', year: '연도', region: '지역', client: '발주처', start_date: '시작일(착수일)', end_date: '끝날(준공일·준공예정일)' };
  async function readStart(file, st) {
    const box = $('#bzFound');
    box.className = 'bz-found'; box.textContent = '\'' + file.name + '\' 읽는 중';
    const fd = new FormData(); fd.append('file', file, file.name);
    let r;
    try { r = await call('/api/biz/parse-start', { method: 'POST', body: fd }); } catch (e) {
      box.className = 'bz-found bad'; box.textContent = e.message; st.file = null; return;
    }
    st.file = file;
    const form = $('#bzEditForm');
    const got = [], miss = [];
    Object.keys(START_LABELS).forEach((k) => {
      const el = form.elements[k];
      if (r[k]) { el.value = r[k]; el.classList.add('bz-auto'); got.push(START_LABELS[k]); } else miss.push(START_LABELS[k]);
    });
    if (r.memo) { const m = form.elements.memo; m.value = m.value.trim() ? m.value.trim() + '\n' + r.memo : r.memo; m.classList.add('bz-auto'); m.rows = Math.min(8, m.value.split('\n').length + 1); }
    box.className = 'bz-found ok';
    box.innerHTML = '<b>\'' + esc(file.name) + '\'에서 ' + got.length + '칸을 채웠습니다.</b> 맞는지 보고 \'만들기\'를 누르세요. 착수계 파일은 사업에 같이 올라갑니다.' +
      (miss.length ? '<br>못 찾은 칸: ' + miss.map(esc).join(', ') + ' (직접 적어 주세요)' : '');
  }
  function startDrop(st) {
    const z = $('#bzDrop'); const inp = $('#bzStartFile');
    z.addEventListener('click', () => inp.click());
    z.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); inp.click(); } });
    inp.addEventListener('change', () => { if (inp.files[0]) readStart(inp.files[0], st); inp.value = ''; });
    z.addEventListener('dragover', (e) => { e.preventDefault(); e.stopPropagation(); z.classList.add('over'); });
    z.addEventListener('dragleave', () => z.classList.remove('over'));
    z.addEventListener('drop', (e) => { e.preventDefault(); e.stopPropagation(); z.classList.remove('over'); if (e.dataTransfer.files[0]) readStart(e.dataTransfer.files[0], st); });
  }

  function editDialog(p, firstFile) {
    const d = $('#bzDialog');
    const v = p || { name: '', year: new Date().getFullYear(), region: '', client: '', start_date: '', end_date: '', status: '진행 중', memo: '', links: {} };
    const st = { file: null };
    d.innerHTML = '<form method="dialog" id="bzEditForm"><h2>' + (p ? '사업 정보 고치기' : '새 사업') + '</h2>' +
      (p ? '' : '<div class="bz-drop" id="bzDrop" role="button" tabindex="0"><b>착수계 파일을 여기에 끌어다 놓거나 눌러서 고르세요</b>' +
        '<span>엑셀·PDF·한글(hwp) → 사업명·지역·착수일·준공일·발주처를 알아서 채웁니다</span>' +
        '<input type="file" id="bzStartFile" hidden accept=".xlsx,.xlsm,.xls,.pdf,.hwp,.hwpx"></div><div id="bzFound" class="bz-found" role="status" aria-live="polite"></div>') +
      '<label class="field">사업명<input name="name" required maxlength="120" value="' + esc(v.name) + '"></label>' +
      '<div class="bz-2"><label class="field">연도<input name="year" type="number" min="2000" max="2100" required value="' + esc(v.year) + '"></label>' +
      '<label class="field">상태<select name="status">' + STATUSES.map((s) => '<option' + (s === v.status ? ' selected' : '') + '>' + s + '</option>').join('') + '</select></label></div>' +
      '<label class="field">지역<input name="region" maxlength="80" placeholder="예: 철원군 근남면 잠곡리 산54-1 외 5필지" value="' + esc(v.region) + '"></label>' +
      '<div class="bz-2"><label class="field">시작일 (착수일)<input name="start_date" type="date" value="' + esc(v.start_date) + '"></label>' +
      '<label class="field">끝날 (준공일·준공예정일)<input name="end_date" type="date" value="' + esc(v.end_date) + '"></label></div>' +
      '<div class="bz-2"><label class="field">발주처<input name="client" maxlength="80" value="' + esc(v.client) + '"></label>' +
      '<label class="field">입찰 공고번호<input name="bid_no" maxlength="40" value="' + esc((v.links || {}).bid_no || '') + '"></label></div>' +
      '<label class="field">메모<textarea name="memo" rows="3" maxlength="2000">' + esc(v.memo) + '</textarea></label>' +
      '<div id="bzSim"></div><p class="also" id="bzEMsg" role="status" aria-live="polite"></p>' +
      '<div class="dialog-actions"><button class="btn line" type="button" value="cancel" id="bzCancel">닫기</button><button class="btn pri" type="submit" id="bzSave">' + (p ? '저장' : '만들기') + '</button></div></form>';
    d.showModal();
    $('#bzCancel').addEventListener('click', () => d.close());
    if (!p) { startDrop(st); if (firstFile) readStart(firstFile, st); }
    let force = false;
    $('#bzEditForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const f = new FormData(e.target);
      const body = { name: f.get('name').trim(), year: Number(f.get('year')), status: f.get('status'), region: f.get('region').trim(), client: f.get('client').trim(),
        start_date: f.get('start_date'), end_date: f.get('end_date'), memo: f.get('memo'), links: Object.assign({}, v.links || {}, { bid_no: f.get('bid_no').trim() }) };
      if (!body.links.bid_no) delete body.links.bid_no;
      $('#bzSave').disabled = true; $('#bzEMsg').textContent = '저장하는 중';
      try {
        let r;
        if (p) r = await call('/api/biz/projects/' + encodeURIComponent(p.id), json('PATCH', Object.assign(body, { rev: p.rev })));
        else r = await call('/api/biz/projects', json('POST', Object.assign(body, { force })));
        if (!p && st.file) {
          const fd = new FormData(); fd.append('files', st.file, st.file.name);
          try { await call('/api/biz/projects/' + encodeURIComponent(r.id) + '/files?kind=' + encodeURIComponent('기타') + '&source=' + encodeURIComponent('착수계'), { method: 'POST', body: fd }); } catch (x) { r.photo_note = (r.photo_note || '') + ' 착수계 파일은 올리지 못했습니다: ' + x.message; }
        }
        d.close(); fx().toast(p ? '저장했습니다' : ('만들었습니다. ' + (r.photo_note || '')), p ? undefined : 8000);
        if (p) openProject(r.id); else location.hash = '#/biz/' + r.id;
      } catch (err) {
        $('#bzSave').disabled = false;
        if (err.status === 409 && err.detail && err.detail.similar) {
          force = true;
          $('#bzEMsg').textContent = '';
          $('#bzSim').innerHTML = '<div class="bz-sim"><b>비슷한 사업이 이미 있습니다.</b> 같은 사업이면 그 사업을 여세요.<ul>' +
            err.detail.similar.map((s) => '<li><a href="#/biz/' + esc(s.id) + '">' + esc(s.name) + '</a> <span class="facts">' + s.year + ' · ' + esc(s.status) + '</span></li>').join('') +
            '</ul>다른 사업이면 \'그래도 만들기\'를 누르세요.</div>';
          $('#bzSim').querySelectorAll('a').forEach((a) => a.addEventListener('click', () => d.close()));
          $('#bzSave').textContent = '그래도 만들기';
        } else if (err.status === 409 && err.detail && err.detail.project) {
          $('#bzEMsg').textContent = err.message;
          p.rev = err.detail.project.rev; ST.cur = err.detail.project;
          $('#bzSave').textContent = '내 내용으로 덮어쓰기';
        } else $('#bzEMsg').textContent = err.message;
      }
    });
  }

  // 사업 화면에 파일을 끌어다 놓으면 그 사업에 올림
  document.addEventListener('DOMContentLoaded', () => {
    const v = $('#view-biz');
    if (!v) return;
    const onList = () => /^#\/biz\/?$/.test(location.hash) && ST.conn && ST.conn.logged_in && !$('#bzDialog').open;
    v.addEventListener('dragover', (e) => { if ((ST.cur && /^#\/biz\//.test(location.hash)) || onList()) { e.preventDefault(); e.stopPropagation(); } });
    v.addEventListener('drop', (e) => {
      if (ST.cur && /^#\/biz\//.test(location.hash)) { e.preventDefault(); e.stopPropagation(); upload(e.dataTransfer.files); }
      else if (onList() && e.dataTransfer.files[0]) { e.preventDefault(); e.stopPropagation(); editDialog(null, e.dataTransfer.files[0]); }  // 사업 목록에 착수계를 놓으면 새 사업
    });
  });

  window.FXBiz = { open, call, saveTo };
})();
