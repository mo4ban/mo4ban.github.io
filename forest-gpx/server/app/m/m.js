// 산림사업 관리자 휴대폰 화면 (/m) — 오늘 근로자 · 지도(동선·사업 경계) · 근로자(등록코드) · 더보기
(function () {
  'use strict';
  const $ = (s, el) => (el || document).querySelector(s);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const GAP_MS = 5 * 60 * 1000;      // 5분 넘게 비면 선을 끊음 (PC 동선 보기와 같은 기준)
  const LATE_MS = 45 * 60 * 1000;    // 기록 중인데 45분 넘게 못 받으면 '갱신 지연'
  const COLORS = ['#E8B931', '#4FB3E8', '#F07B55', '#9B7BE0', '#4CC38A', '#E86FB0', '#C9D04A', '#5C8DF0'];
  const BCOL = ['#FF5A4F', '#38E1FF', '#FFE14D', '#FF7AD9', '#9DFF5C', '#FFA94D'];
  const KEY = 'fm.token';
  const S = { token: null, me: null, tab: 'today', day: '', pid: '', workers: [], projects: [], sessions: [], pts: {}, assigned: [], timer: 0,
    map: null, lay: null, blay: null, sel: null, base: 'sat', bcache: {}, wq: '' };
  try { S.token = localStorage.getItem(KEY); S.pid = localStorage.getItem('fm.pid') || ''; S.base = localStorage.getItem('fm.base') || 'sat'; } catch (e) { /* 무시 */ }

  const today = () => { const d = new Date(Date.now() + 9 * 3600e3); return d.toISOString().slice(0, 10); };  // 한국 날짜
  const hm = (ms) => (ms ? new Date(ms).toTimeString().slice(0, 5) : '');
  const ago = (ms) => { const m = Math.round((Date.now() - ms) / 60000); return m < 1 ? '방금' : m < 60 ? m + '분 전' : m < 1440 ? Math.floor(m / 60) + '시간 ' + (m % 60) + '분 전' : Math.floor(m / 1440) + '일 전'; };
  const phone = (p) => (p || '').replace(/^(\d{3})(\d{3,4})(\d{4})$/, '$1-$2-$3');
  const main = () => $('#main');
  function toast(t) { const el = $('#toast'); el.textContent = t; el.classList.add('on'); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove('on'), 2600); }
  function save(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* 무시 */ } }

  async function api(path, opt) {
    opt = opt || {};
    const headers = Object.assign({}, opt.headers || {});
    if (S.token) headers.Authorization = 'Bearer ' + S.token;
    if (opt.json !== undefined) { headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(opt.json); }
    let r;
    try { r = await fetch(path, { method: opt.method || 'GET', headers, body: opt.body }); } catch (e) { throw new Error('서버에 연결하지 못했습니다. 인터넷 연결을 확인하세요.'); }
    if (r.status === 401 && path !== '/api/login') { logout(true); throw new Error('다시 로그인하세요'); }
    let data = null; try { data = await r.json(); } catch (e) { /* 무시 */ }
    if (!r.ok) {
      const d = data && data.detail;
      throw new Error(typeof d === 'string' ? d : (d && d.message) || '서버 오류 ' + r.status);
    }
    return data;
  }

  // ---------------- 로그인 ----------------
  function renderLogin(msg) {
    stop();
    $('#tabs').hidden = true; $('#who').textContent = '';
    main().className = '';
    main().innerHTML = '<div class="login card"><h1>산림사업 관리</h1><p class="muted">사무실 통합 프로그램과 같은 아이디로 로그인합니다.</p>' +
      '<form id="lf"><label class="field">아이디<input id="lu" autocomplete="username" autocapitalize="off" spellcheck="false" required></label>' +
      '<label class="field">비밀번호<input id="lp" type="password" autocomplete="current-password" required></label>' +
      '<p class="err" id="le">' + esc(msg || '') + '</p><button class="btn primary wide" id="lb">로그인</button></form>' +
      '<p class="muted" style="margin-top:14px">아이폰: 사파리 공유 버튼 → <b>홈 화면에 추가</b> · 안드로이드: 크롬 메뉴 → <b>홈 화면에 추가</b>하면 앱처럼 열립니다.</p></div>';
    $('#lf').addEventListener('submit', async (e) => {
      e.preventDefault();
      $('#lb').disabled = true; $('#le').textContent = '';
      try {
        const r = await api('/api/login', { method: 'POST', json: { username: $('#lu').value.trim(), password: $('#lp').value, device: '관리자 휴대폰' } });
        S.token = r.token; save(KEY, r.token); S.me = r.user;
        start();
      } catch (er) { $('#le').textContent = er.message; $('#lb').disabled = false; }
    });
  }
  function logout(expired) {
    if (!expired && S.token) fetch('/api/logout', { method: 'POST', headers: { Authorization: 'Bearer ' + S.token } }).catch(() => {});
    S.token = null; try { localStorage.removeItem(KEY); } catch (e) { /* 무시 */ }
    renderLogin(expired ? '로그인이 끝났습니다. 다시 로그인하세요.' : '로그아웃했습니다.');
  }

  async function start() {
    try {
      if (!S.me) S.me = await api('/api/me');
      const [ws, ps] = await Promise.all([api('/api/workers'), api('/api/projects')]);
      S.workers = ws;
      const y = new Date().getFullYear();
      S.projects = (ps.items || []).filter((p) => p.status !== '준공' || p.year >= y - 1);
    } catch (e) { if (S.token) renderLogin(e.message); return; }
    if (!S.projects.some((p) => p.id === S.pid)) S.pid = '';
    $('#who').textContent = S.me.display_name || S.me.username;
    $('#tabs').hidden = false;
    tab(location.hash.slice(1) || S.tab);
  }

  const VIEWS = { today: () => renderToday(), map: () => renderMap(), workers: () => renderWorkers(), more: () => renderMore() };
  const FULL = { map: 1, parcels: 1 };          // 지도가 화면 가득 차는 탭
  const UNDER = { map: 'more', workers: 'more' };  // 더보기 안에 있는 화면 → 아래 탭은 더보기에 불
  function tab(k) {
    const parts = String(k || '').split('/');
    let name = parts[0];
    if (!VIEWS[name]) name = 'today';
    stop();
    $('#sheet').hidden = true;  // 다른 화면으로 가면 아래 창은 닫음
    S.tab = name;
    const h = [name].concat(parts.slice(1)).join('/');
    if (location.hash.slice(1) !== h) history.replaceState(null, '', '#' + h);
    const lit = UNDER[name] || name;
    document.querySelectorAll('#tabs button').forEach((b) => b.setAttribute('aria-current', b.dataset.tab === lit ? 'page' : 'false'));
    S.map = null;
    main().className = FULL[name] ? 'full' : '';
    main().scrollTop = 0; window.scrollTo(0, 0);
    VIEWS[name](parts.slice(1).map(decodeURIComponent));
  }
  function stop() { clearTimeout(S.timer); S.timer = 0; }
  function projSelect(id, all) {
    return '<select class="sel" id="' + id + '" aria-label="사업"><option value="">' + (all || '전체 사업') + '</option>' +
      S.projects.map((p) => '<option value="' + esc(p.id) + '"' + (p.id === S.pid ? ' selected' : '') + '>' + esc(p.name) + '</option>').join('') + '</select>';
  }

  // ---------------- 기록 받기 · 근로자별로 묶기 ----------------
  async function loadDay(withPoints) {
    const q = new URLSearchParams({ day: S.day || today() });
    if (S.pid) q.set('project_id', S.pid);
    S.sessions = await api('/api/gps/sessions?' + q);
    S.assigned = S.pid ? await api('/api/projects/' + encodeURIComponent(S.pid) + '/assignments').catch(() => []) : [];
    if (withPoints) {
      await Promise.all(S.sessions.map(async (s) => {
        const have = S.pts[s.uuid];
        if (have && have.n === s.points) return;
        try { S.pts[s.uuid] = { n: s.points, p: await api('/api/gps/sessions/' + encodeURIComponent(s.uuid) + '/points') }; } catch (e) { /* 다음에 */ }
      }));
    }
  }
  function byWorker() {
    const m = new Map();
    S.sessions.forEach((s) => { if (!m.has(s.worker_id)) m.set(s.worker_id, { id: s.worker_id, name: s.worker, ss: [] }); m.get(s.worker_id).ss.push(s); });
    const isToday = (S.day || today()) === today();
    return [...m.values()].map((w, i) => {
      w.color = COLORS[i % COLORS.length];
      w.points = w.ss.reduce((a, s) => a + s.points, 0);
      w.start = Math.min(...w.ss.map((s) => s.started_at));
      w.last = Math.max(...w.ss.map((s) => s.last_t || s.started_at));
      w.recv = Math.max(...w.ss.map((s) => (s.received_at || 0) * 1000));
      w.open = w.ss.some((s) => !s.ended_at);
      w.end = w.open ? null : Math.max(...w.ss.map((s) => s.ended_at));
      w.late = w.open && isToday && Date.now() - w.recv > LATE_MS;
      w.projects = [...new Set(w.ss.map((s) => s.project || '사업 미지정'))];
      w.state = w.late ? 'late' : w.open ? (isToday ? 'rec' : 'open') : 'done';
      return w;
    });
  }
  function idleList(ws) {
    const t = S.day || today(); const seen = new Set(ws.map((w) => w.id));
    return S.assigned.filter((a) => a.active !== false && a.active !== 0 && (!a.start_date || a.start_date <= t) && (!a.end_date || a.end_date >= t) && !seen.has(a.worker_id))
      .map((a) => ({ id: a.worker_id, name: a.name }));
  }
  const chip = (w) => w.state === 'late' ? '<span class="chip wait">갱신 지연</span>' : w.state === 'rec' ? '<span class="chip ok">기록 중</span>'
    : w.state === 'open' ? '<span class="chip wait">종료 안 됨</span>' : '<span class="chip none">작업 끝</span>';
  const workerPhone = (id) => (S.workers.find((x) => x.id === id) || {}).phone || '';

  // ---------------- 오늘 ----------------
  async function renderToday() {
    S.day = S.day || today();
    main().innerHTML = '<div class="bar">' + projSelect('tp') + '<input type="date" id="td" value="' + S.day + '" max="' + today() + '"></div><div id="tbody"><p class="empty">받는 중</p></div>';
    $('#tp').addEventListener('change', (e) => { S.pid = e.target.value; save('fm.pid', S.pid); renderToday(); });
    $('#td').addEventListener('change', (e) => { S.day = e.target.value || today(); renderToday(); });
    await drawToday();
  }
  async function drawToday() {
    stop();
    try { await loadDay(false); } catch (e) { const b = $('#tbody'); if (b) b.innerHTML = '<p class="empty">' + esc(e.message) + '</p>'; return; }
    const box = $('#tbody'); if (!box || S.tab !== 'today') return;
    const ws = byWorker(); const idle = idleList(ws);
    const n = (k) => ws.filter((w) => w.state === k).length;
    const isToday = S.day === today();
    box.innerHTML = '<div class="sum"><div><b>' + (n('rec') + n('open')) + '</b><span>기록 중</span></div><div><b>' + n('late') + '</b><span>갱신 지연</span></div>' +
      '<div><b>' + n('done') + '</b><span>작업 끝</span></div><div><b>' + idle.length + '</b><span>' + (S.pid ? '기록 없음' : '배정 미확인') + '</span></div></div>' +
      ws.map((w) => '<div class="card"><div class="w-top"><b><i style="background:' + w.color + '"></i>' + esc(w.name) + '</b>' + chip(w) + '</div>' +
        '<div class="w-line">' + esc(w.projects.join(', ')) + '</div>' +
        '<div class="w-line">' + hm(w.start) + ' 시작 · 마지막 기록 ' + hm(w.last) + (w.end ? ' · ' + hm(w.end) + ' 끝' : '') + '</div>' +
        (w.late ? '<div class="w-line" style="color:var(--wait)">' + ago(w.recv) + ' 받음 — 통신이 안 되는 곳일 수 있음 (폰에 보관 중이면 연결될 때 들어옴)</div>' : '') +
        '<div class="w-acts"><button class="btn" data-mapw="' + w.id + '">지도에서 보기</button>' + (workerPhone(w.id) ? '<a class="btn" href="tel:' + esc(workerPhone(w.id)) + '">전화</a>' : '') + '</div></div>').join('') +
      idle.map((a) => '<div class="card"><div class="w-top"><b>' + esc(a.name) + '</b><span class="chip bad">기록 없음</span></div><div class="w-line">배정됨 · 작업 시작 안 함</div>' +
        (workerPhone(a.id) ? '<div class="w-acts"><a class="btn" href="tel:' + esc(workerPhone(a.id)) + '">전화</a></div>' : '') + '</div>').join('') +
      (ws.length + idle.length ? '' : '<p class="empty">' + (isToday ? '오늘' : S.day) + ' 기록이 없습니다.' + (S.pid ? '' : '<br>사업을 고르면 배정됐는데 기록 없는 사람도 보입니다.') + '</p>') +
      '<p class="muted" style="text-align:center">' + (isToday ? '1분마다 새로 받음 · ' : '') + '받은 때 ' + new Date().toTimeString().slice(0, 5) + '</p>';
    box.querySelectorAll('[data-mapw]').forEach((b) => b.addEventListener('click', () => { S.sel = +b.dataset.mapw; tab('map'); }));
    if (isToday) S.timer = setTimeout(() => { if (S.tab === 'today') drawToday(); }, 60000);
  }

  // ---------------- 지도 ----------------
  const BASES = {
    sat: () => L.tileLayer('https://mt{s}.google.com/vt/lyrs=s&x={x}&y={y}&z={z}', { subdomains: '0123', maxNativeZoom: 21, maxZoom: 21, attribution: 'Google' }),
    osm: () => L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxNativeZoom: 19, maxZoom: 21, attribution: '&copy; OpenStreetMap' }),
  };
  function renderMap() {
    S.day = S.day || today();
    main().innerHTML = '<div class="mapwrap"><div id="map"></div><div class="mapbar">' + projSelect('mp') + '<input type="date" id="md" value="' + S.day + '" max="' + today() + '"></div>' +
      '<span class="mapnote" id="mn"></span><button class="layerbtn" id="ml" type="button">' + (S.base === 'sat' ? '일반 지도' : '위성 지도') + '</button><div class="wchips" id="wc"></div></div>';
    const m = L.map('map', { zoomControl: false, attributionControl: true, maxZoom: 21, minZoom: 6, preferCanvas: true });
    m.attributionControl.setPrefix(false);
    let base = BASES[S.base]().addTo(m);
    m.setView([37.9, 127.6], 9);
    m.on('zoomend', fitNotes);
    S.map = m; S.blay = L.featureGroup().addTo(m); S.lay = L.featureGroup().addTo(m); S.bkey = null;
    S.bcache = {};  // 지도 탭을 열 때마다 경계·구역 이름 새로 (PC 에서 바꾼 이름이 보이게)
    $('#ml').addEventListener('click', () => {
      S.base = S.base === 'sat' ? 'osm' : 'sat'; save('fm.base', S.base);
      m.removeLayer(base); base = BASES[S.base]().addTo(m); base.bringToBack();
      $('#ml').textContent = S.base === 'sat' ? '일반 지도' : '위성 지도';
    });
    $('#mp').addEventListener('change', (e) => { S.pid = e.target.value; save('fm.pid', S.pid); S.sel = null; S.bkey = null; drawMap(true); });
    $('#md').addEventListener('change', (e) => { S.day = e.target.value || today(); S.sel = null; drawMap(true); });
    drawMap(true);
  }
  async function drawMap(fit) {
    stop();
    $('#mn').textContent = '받는 중';
    try { await loadDay(true); } catch (e) { $('#mn').textContent = e.message; return; }
    if (S.tab !== 'map' || !S.map) return;
    const ws = byWorker();
    S.lay.clearLayers(); S.wl = {};
    ws.forEach((w) => {
      const on = S.sel === w.id, dim = S.sel && !on;
      const G = S.wl[w.id] = L.featureGroup().addTo(S.lay);
      w.ss.forEach((s) => {
        const P = (S.pts[s.uuid] || {}).p || [];
        let seg = [];
        const flush = () => {
          if (seg.length > 1) {
            L.polyline(seg, { color: '#000', opacity: dim ? 0.2 : 0.5, weight: on ? 9 : 6, interactive: false }).addTo(G);
            L.polyline(seg, { color: w.color, weight: on ? 6 : 3.5, opacity: dim ? 0.4 : 1, interactive: false }).addTo(G);
          }
          seg = [];
        };
        P.forEach((q, k) => { if (k && q[0] - P[k - 1][0] > GAP_MS) flush(); seg.push([q[1], q[2]]); });
        flush();
        if (P.length) {
          const z = P[P.length - 1];
          L.circleMarker([z[1], z[2]], { radius: on ? 9 : 7, color: '#fff', weight: 2, fillColor: w.color, fillOpacity: dim ? 0.5 : 1 })
            .bindTooltip(esc(w.name) + ' ' + hm(z[0]), { permanent: !dim, direction: 'right', className: 'wtip' }).on('click', () => pick(w.id)).addTo(G);
        }
      });
    });
    if (S.sel && S.wl[S.sel]) S.wl[S.sel].bringToFront();
    $('#wc').innerHTML = (ws.length ? '<button type="button" data-w=""' + (S.sel ? '' : ' aria-pressed="true"') + '>전체</button>' : '') +
      ws.map((w) => '<button type="button" data-w="' + w.id + '"' + (S.sel === w.id ? ' aria-pressed="true"' : '') + '><i style="background:' + w.color + '"></i>' + esc(w.name) + ' ' + chip(w) + '</button>').join('');
    $('#wc').querySelectorAll('[data-w]').forEach((b) => b.addEventListener('click', () => pick(b.dataset.w ? +b.dataset.w : null)));
    $('#mn').textContent = ws.length ? '' : ((S.day === today() ? '오늘' : S.day) + ' 기록 없음');
    await drawBounds();
    if (fit) fitTo();
    if (S.day === today()) S.timer = setTimeout(() => { if (S.tab === 'map') drawMap(false); }, 60000);
  }
  function pick(id) { S.sel = S.sel === id ? null : id; drawMap(true); }
  function fitTo() {
    const m = S.map; if (!m) return;
    const b = L.latLngBounds([]);
    const g = S.sel && S.wl[S.sel] ? S.wl[S.sel] : S.lay;
    if (g.getLayers().length) b.extend(g.getBounds());
    if (!S.sel && S.blay.getLayers().length) b.extend(S.blay.getBounds());
    if (b.isValid()) m.fitBounds(b, { paddingTopLeft: [24, 70], paddingBottomRight: [70, 60], maxZoom: S.sel ? 18 : 17 });
  }
  // 구역 안 가장자리에서 가장 먼 점과 그 거리(m) — 메모 글상자를 늘 구역 안쪽에 넣으려고 (폰 앱 Inside.kt·PC 프로그램과 같은 방법)
  function insideSpot(coords) {
    if (coords.length < 3) return null;
    const lat0 = coords.reduce((a, c) => a + c[0], 0) / coords.length, lon0 = coords.reduce((a, c) => a + c[1], 0) / coords.length;
    const kx = 111320 * Math.cos(lat0 * Math.PI / 180), ky = 110540;
    const xs = coords.map((c) => (c[1] - lon0) * kx), ys = coords.map((c) => (c[0] - lat0) * ky);
    const inside = (x, y) => { let c = false; for (let i = 0, j = xs.length - 1; i < xs.length; j = i++) if ((ys[i] > y) !== (ys[j] > y) && x < (xs[j] - xs[i]) * (y - ys[i]) / (ys[j] - ys[i]) + xs[i]) c = !c; return c; };
    const edge = (x, y) => { let d = Infinity; for (let i = 0, j = xs.length - 1; i < xs.length; j = i++) {
      const dx = xs[i] - xs[j], dy = ys[i] - ys[j], l = dx * dx + dy * dy;
      const t = l ? Math.max(0, Math.min(1, ((x - xs[j]) * dx + (y - ys[j]) * dy) / l)) : 0;
      d = Math.min(d, Math.hypot(x - (xs[j] + t * dx), y - (ys[j] + t * dy))); } return d; };
    let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys), bx = 0, by = 0, best = -1;
    for (let k = 0; k < 3; k++) {
      const n = 24, sx = (x1 - x0) / n, sy = (y1 - y0) / n;
      for (let i = 0; i <= n; i++) for (let j = 0; j <= n; j++) { const x = x0 + i * sx, y = y0 + j * sy; if (!inside(x, y)) continue; const d = edge(x, y); if (d > best) { best = d; bx = x; by = y; } }
      if (best < 0) return null;
      const w = Math.max(sx, sy) * 2; x0 = bx - w; x1 = bx + w; y0 = by - w; y1 = by + w;
    }
    return { lat: lat0 + by / ky, lon: lon0 + bx / kx, r: best };
  }
  const _mctx = document.createElement('canvas').getContext('2d');
  // 메모 글상자: 구역 안 원(반지름 r)에 들어가는 크기로. 너무 작으면 숨김. 한 줄/두 줄 중 크게 들어가는 쪽
  function fitNote(m, el, sp, text) {
    const a = m.latLngToContainerPoint([sp.lat, sp.lon]);
    const b = m.latLngToContainerPoint([sp.lat, sp.lon + sp.r / (111320 * Math.cos(sp.lat * Math.PI / 180))]);
    const r = Math.hypot(b.x - a.x, b.y - a.y) * 0.92;
    _mctx.font = '700 100px sans-serif';
    const lays = [[text]];
    if (text.length >= 4) {
      const mid = text.length / 2; let cut = -1;
      for (let i = 0; i < text.length; i++) if (text[i] === ' ' && (cut < 0 || Math.abs(i - mid) < Math.abs(cut - mid))) cut = i;
      if (cut < 0) cut = Math.floor(mid);
      const l1 = text.slice(0, cut).trim(), l2 = text.slice(cut).trim();
      if (l1 && l2) lays.push([l1, l2]);
    }
    let best = 0, lines = lays[0];
    lays.forEach((l) => {
      const w1 = Math.max(...l.map((x) => _mctx.measureText(x).width)) / 100;
      const bw = w1 + 0.7, bh = l.length * 1.25 + 0.7;
      const ts = 2 * r / Math.hypot(bw, bh);
      if (ts > best) { best = ts; lines = l; }
    });
    const ts = Math.min(best, 15);
    el.style.display = ts < 7 ? 'none' : '';
    el.style.fontSize = ts.toFixed(1) + 'px';
    el.innerHTML = lines.map(esc).join('<br>');
  }
  const NOTE_INK = (c) => { const v = parseInt(c.slice(1), 16); return ((v >> 16) * 299 + ((v >> 8) & 255) * 587 + (v & 255) * 114) / 1000 > 150 ? '#111' : '#fff'; };
  function fitNotes() { (S.nlab || []).forEach(([mk, sp, txt]) => { const el = mk.getElement() && mk.getElement().firstChild; if (el) fitNote(S.map, el, sp, txt); }); }
  async function drawBounds() {
    const pids = S.pid ? [S.pid] : [...new Set(S.sessions.map((s) => s.project_id).filter(Boolean))].slice(0, 12);
    const key = pids.join(',');
    if (key === S.bkey) return;
    S.bkey = key;
    const got = await Promise.all(pids.map(async (pid) => {
      if (!S.bcache[pid]) S.bcache[pid] = api('/api/projects/' + encodeURIComponent(pid) + '/boundary').catch(() => { delete S.bcache[pid]; return { tracks: [] }; });
      return S.bcache[pid];
    }));
    if (key !== S.bkey || !S.blay) return;
    S.blay.clearLayers();
    S.nlab = [];
    got.forEach((r, i) => {
      if (!r.tracks || !r.tracks.length) return;
      const c = BCOL[i % BCOL.length]; const grp = L.featureGroup().addTo(S.blay);
      r.tracks.forEach((t) => {
        L.polyline(t.coords, { color: '#000', weight: 6, opacity: 0.45, interactive: false }).addTo(grp);
        L.polyline(t.coords, { color: t.color || (t.note ? '#FFE14D' : c), weight: 3, interactive: false }).addTo(grp);
        // 바꾼 구역 이름(구역 메모, 사업 전체): 근로자 폰처럼 구역 안쪽에 크기 맞춰
        if (t.note) {
          const sp = insideSpot(t.coords);
          if (!sp) return;
          const bg = t.color || '#FFE14D';
          const mk = L.marker([sp.lat, sp.lon], { interactive: false, keyboard: false, icon: L.divIcon({ className: 'nlbl', iconSize: [0, 0],
            html: '<span style="background:' + bg + ';color:' + NOTE_INK(bg) + '"></span>' }) }).addTo(grp);
          S.nlab.push([mk, sp, t.note]);
          fitNote(S.map, mk.getElement().firstChild, sp, t.note);
        }
      });
      const b = grp.getBounds();
      if (b.isValid()) L.tooltip({ permanent: true, direction: 'top', className: 'bname', interactive: false }).setLatLng([b.getNorth(), b.getCenter().lng]).setContent(esc(r.name || '')).addTo(grp);
    });
    S.blay.bringToBack();
  }

  // ---------------- 근로자 ----------------
  async function renderWorkers() {
    try { S.workers = await api('/api/workers'); } catch (e) { main().innerHTML = '<p class="empty">' + esc(e.message) + '</p>'; return; }
    const q = S.wq.trim();
    const list = S.workers.filter((w) => !q || w.name.includes(q) || (w.phone || '').includes(q.replace(/\D/g, '') || '@'));
    main().innerHTML = '<div class="row" style="margin-bottom:10px"><input class="search" id="wq" type="search" placeholder="이름·전화번호 찾기" value="' + esc(S.wq) + '" style="flex:1;margin:0">' +
      '<button class="btn primary" id="wadd" type="button">+ 추가</button></div>' +
      (list.length ? list.map((w) => '<div class="card"' + (w.active ? '' : ' style="opacity:.6"') + '><div class="w-top"><b>' + esc(w.name) + '</b>' +
        (!w.active ? '<span class="chip none">중지</span>' : w.devices ? '<span class="chip ok">폰 연결됨</span>' : w.code_expires ? '<span class="chip wait">코드 발급됨</span>' : '<span class="chip bad">폰 등록 안 됨</span>') + '</div>' +
        '<div class="w-line"><a href="tel:' + esc(w.phone) + '">' + esc(phone(w.phone)) + '</a>' + (w.device_model ? ' · ' + esc(w.device_model) : '') + (w.last_seen ? ' · ' + ago(w.last_seen * 1000) + ' 접속' : '') + '</div>' +
        (w.projects && w.projects.length ? '<div class="w-line">배정: ' + w.projects.map((p) => esc(p.name)).join(', ') + '</div>' : '') +
        (w.active ? '<div class="w-acts"><button class="btn" data-code="' + w.id + '">' + (w.devices ? '새 등록코드' : '등록코드') + '</button><a class="btn" href="tel:' + esc(w.phone) + '">전화</a></div>' : '') +
        '</div>').join('') : '<p class="empty">' + (q ? '찾는 근로자가 없습니다' : '근로자를 추가하면 등록코드가 나옵니다') + '</p>');
    let t; $('#wq').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { S.wq = e.target.value; renderWorkers().then(() => { const i = $('#wq'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }); }, 300); });
    $('#wadd').addEventListener('click', addWorker);
    main().querySelectorAll('[data-code]').forEach((b) => b.addEventListener('click', () => code(+b.dataset.code)));
  }
  function sheet(html) {
    $('#sheetIn').innerHTML = html; $('#sheet').hidden = false;
    $('#sheet').onclick = (e) => { if (e.target.id === 'sheet' || e.target.closest('[data-close]')) $('#sheet').hidden = true; };
  }
  function addWorker() {
    sheet('<h2>근로자 추가</h2><p class="muted">추가하면 바로 등록코드가 나옵니다.</p><form id="af"><label class="field">이름<input id="an" required maxlength="40"></label>' +
      '<label class="field">휴대폰 번호<input id="ap" type="tel" inputmode="numeric" placeholder="010-1234-5678" required></label><p class="err" id="ae"></p>' +
      '<div class="stack"><button class="btn primary wide">추가하고 등록코드 받기</button><button class="btn wide" type="button" data-close>취소</button></div></form>');
    $('#af').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        const r = await api('/api/workers', { method: 'POST', json: { name: $('#an').value.trim(), phone: $('#ap').value } });
        S.workers = await api('/api/workers'); renderWorkers(); code(r.id, true);
      } catch (er) { $('#ae').textContent = er.message; }
    });
  }
  async function code(wid, fresh) {
    const w = S.workers.find((x) => x.id === wid) || {};
    if (!fresh && w.devices && !confirm(w.name + ' 님은 이미 폰이 등록돼 있습니다. 새 폰용 등록코드를 만들까요?\n새 폰으로 등록하면 지금 폰은 연결이 끊깁니다 (지금 폰에 못 보낸 기록이 있으면 먼저 보내 주세요).')) return;
    let r; try { r = await api('/api/workers/' + wid + '/code', { method: 'POST' }); } catch (e) { toast(e.message); return; }
    const host = location.host;
    const until = new Date(r.expires_at * 1000);
    const u = (until.getMonth() + 1) + '/' + until.getDate() + ' ' + until.toTimeString().slice(0, 5);
    const text = '[산림 작업기록 앱 등록]\n서버 주소: ' + host + '\n휴대폰 번호: ' + phone(r.phone) + '\n등록코드: ' + r.code + '\n(' + u + '까지, 한 번만)';
    sheet('<h2>' + esc(r.name) + ' 님 등록코드</h2><p class="muted">근로자 폰의 「산림 작업기록」 앱 처음 화면에 넣습니다.</p>' +
      '<div class="code">' + r.code.slice(0, 3) + ' ' + r.code.slice(3) + '</div>' +
      '<dl class="kv"><dt>서버 주소</dt><dd>' + esc(host) + '</dd><dt>휴대폰 번호</dt><dd>' + esc(phone(r.phone)) + '</dd><dt>쓸 수 있는 때</dt><dd>' + u + '까지 · 한 번만</dd></dl>' +
      '<div class="stack"><a class="btn primary wide" href="sms:' + esc(r.phone) + '?&body=' + encodeURIComponent(text) + '">문자로 보내기</a>' +
      '<button class="btn wide" type="button" id="cc">글 복사 (카카오톡에 붙여 넣기)</button><button class="btn wide" type="button" data-close>닫기</button></div>' +
      '<p class="muted" style="margin-top:10px">이 창을 닫으면 코드를 다시 볼 수 없습니다 (잊으면 새로 만들기).</p>');
    $('#cc').addEventListener('click', async () => { try { await navigator.clipboard.writeText(text); toast('복사했습니다'); } catch (e) { prompt('아래 글을 복사하세요', text); } });
  }

  // ---------------- 더보기 ----------------
  async function renderMore() {
    let h = {}; try { h = await (await fetch('/api/health')).json(); } catch (e) { /* 무시 */ }
    const photo = 'https://' + location.hostname + ':5443/';
    const mi = (href, t, sub, end, ext) => '<a class="mi" href="' + href + '"' + (ext ? ' target="_blank" rel="noopener"' : '') + '><span><b>' + t + '</b><small>' + sub + '</small></span><em>' + end + '</em></a>';
    main().innerHTML = '<nav class="card menu" aria-label="더보기">' +
      mi('#map', '현장 지도', '근로자 위치·동선·사업 경계', '›') + mi('#workers', '근로자', '등록코드·연락', '›') +
      mi(esc(photo), '준공사진', '사진 서버로 바로 가기', '↗', true) +
      '<div class="mi off"><span><b>경계추출</b><small>PC 전용 — 만든 경계는 「사업」에서 보입니다</small></span><em>PC</em></div></nav>' +
      '<div class="card"><b>' + esc(S.me.display_name || S.me.username) + '</b> <span class="muted">(' + esc(S.me.username) + (S.me.role === 'admin' ? ' · 관리자' : '') + ')</span>' +
      '<div class="stack"><button class="btn wide" id="pw" type="button">내 비밀번호 바꾸기</button><button class="btn wide" id="lo" type="button">로그아웃</button></div></div>' +
      '<div class="card"><b>홈 화면에 추가</b><p class="muted">아이폰: 사파리 아래 공유 버튼 → 홈 화면에 추가<br>안드로이드: 크롬 오른쪽 위 메뉴 → 홈 화면에 추가 (또는 앱 설치)</p></div>' +
      '<div class="card"><b>PC 통합 프로그램에서 하는 것</b><p class="muted">폰에서는 보기만 합니다. 사업 만들기·파일 올리기, 사업분석 저장·엑셀, 배정 바꾸기, GPX 내보내기, 동선 재생, 계정 관리는 사무실 통합 프로그램에서 합니다.</p></div>' +
      '<p class="muted" style="text-align:center">' + esc(h.name || '산림사업 서버') + ' ' + esc(h.version || '') + ' · ' + esc(location.host) + '</p>';
    $('#lo').addEventListener('click', () => { if (confirm('로그아웃할까요?')) logout(false); });
    $('#pw').addEventListener('click', () => {
      sheet('<h2>내 비밀번호 바꾸기</h2><form id="pf"><label class="field">지금 비밀번호<input id="pc" type="password" autocomplete="current-password" required></label>' +
        '<label class="field">새 비밀번호 (8자 이상, 숫자·문자 섞기)<input id="pn" type="password" autocomplete="new-password" required></label><p class="err" id="pe"></p>' +
        '<div class="stack"><button class="btn primary wide">바꾸기</button><button class="btn wide" type="button" data-close>취소</button></div></form>');
      $('#pf').addEventListener('submit', async (e) => {
        e.preventDefault();
        try { await api('/api/me/password', { method: 'POST', json: { current: $('#pc').value, new: $('#pn').value } }); $('#sheet').hidden = true; toast('비밀번호를 바꿨습니다'); } catch (er) { $('#pe').textContent = er.message; }
      });
    });
  }

  // ---------------- 다른 화면 파일(mbiz·mparcels·mbids)과 같이 쓰는 것 ----------------
  const won = (n) => n == null || n === '' || isNaN(n) ? '-' : Math.abs(n) >= 1e8
    ? (Math.trunc(n / 1e8) + '억 ' + (Math.round(Math.abs(n) % 1e8 / 1e4) ? Math.round(Math.abs(n) % 1e8 / 1e4).toLocaleString('ko-KR') + '만' : '')).trim()
    : Math.round(n / 1e4).toLocaleString('ko-KR') + '만';
  window.FM = { S, $, esc, api, toast, sheet, save, main, tab, won, today, VIEWS, BASES,
    loading: (t) => { main().innerHTML = '<p class="empty">' + esc(t || '받는 중') + '</p>'; },
    fail: (e) => { main().innerHTML = '<p class="empty">' + esc(e && e.message || e) + '</p>'; } };

  // ---------------- 시작 ----------------
  document.querySelectorAll('#tabs button').forEach((b) => b.addEventListener('click', () => tab(b.dataset.tab)));
  window.addEventListener('hashchange', () => { if (S.token && S.me) tab(location.hash.slice(1)); });
  document.addEventListener('visibilitychange', () => {  // 앱으로 돌아오면 바로 새로 받음
    if (document.visibilityState === 'visible' && S.token && S.me && (S.tab === 'today' || S.tab === 'map')) tab(S.tab);
  });
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/m/sw.js', { scope: '/m/' }).catch(() => {});
  // 다른 화면 파일이 다 읽힌 뒤 시작
  window.addEventListener('DOMContentLoaded', () => { if (S.token) start(); else renderLogin(); });
})();
