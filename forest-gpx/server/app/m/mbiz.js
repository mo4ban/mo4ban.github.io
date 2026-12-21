// 폰 웹 「사업」 — 목록 · 상세(경계 지도·요약·파일) · 사업분석 (보기만)
(function () {
  'use strict';
  const F = window.FM;
  const { $, esc, api, toast, sheet, won } = F;
  const B = { items: null, q: '', st: '', year: '' };
  try { Object.assign(B, JSON.parse(localStorage.getItem('fm.biz') || '{}'), { items: null }); } catch (e) { /* 무시 */ }
  const keep = () => F.save('fm.biz', JSON.stringify({ q: B.q, st: B.st, year: B.year }));
  const ymd = (s) => String(s || '').replace(/-/g, '.');
  const period = (p) => p.start_date || p.end_date ? ymd(p.start_date) + ' ~ ' + ymd(p.end_date).slice(p.start_date && p.end_date && p.start_date.slice(0, 4) === p.end_date.slice(0, 4) ? 5 : 0) : '';
  const stChip = (s) => '<span class="chip ' + (s === '준공' ? 'none' : s === '진행 중' ? 'ok' : 'wait') + '">' + esc(s) + '</span>';
  const norm = (s) => String(s || '').replace(/[\s()·\-_,.]/g, '').toLowerCase();
  const amountOf = (p) => { const l = p.links || {}; return (l.bid && Number(l.bid.amount)) || (l.design && (l.design.award_amount || l.design.contract)) || null; };
  const row = (k, v) => v ? '<dt>' + esc(k) + '</dt><dd>' + v + '</dd>' : '';

  // ---------------- 목록 ----------------
  async function list() {
    if (!B.items) {
      F.loading();
      try { B.items = (await api('/api/projects')).items || []; } catch (e) { F.fail(e); return; }
    }
    const years = [...new Set(B.items.map((p) => p.year))].sort((a, b) => b - a);
    const chips = [['', '전체', 'st'], ['진행 중', '진행 중', 'st'], ['입찰 준비', '입찰 준비', 'st'], ['준공', '준공', 'st']]
      .map(([v, t]) => '<button type="button" data-st="' + esc(v) + '" aria-pressed="' + (B.st === v) + '">' + t + '</button>').join('') +
      years.map((y) => '<button type="button" data-y="' + y + '" aria-pressed="' + (String(B.year) === String(y)) + '">' + y + '</button>').join('');
    F.main().innerHTML = '<input class="search" id="bq" type="search" placeholder="사업명·지역·발주처 찾기" value="' + esc(B.q) + '" enterkeyhint="search">' +
      '<div class="chips" role="group" aria-label="거르기">' + chips + '</div><div id="bl"></div>';
    draw();
    let t; $('#bq').addEventListener('input', (e) => { clearTimeout(t); t = setTimeout(() => { B.q = e.target.value; keep(); draw(); }, 200); });
    F.main().querySelectorAll('[data-st]').forEach((b) => b.addEventListener('click', () => { B.st = b.dataset.st; keep(); list(); }));
    F.main().querySelectorAll('[data-y]').forEach((b) => b.addEventListener('click', () => { B.year = String(B.year) === b.dataset.y ? '' : b.dataset.y; keep(); list(); }));
  }
  function draw() {
    const k = norm(B.q);
    const rows = B.items.filter((p) => (!B.st || p.status === B.st) && (!B.year || String(p.year) === String(B.year)) &&
      (!k || norm(p.name + p.region + p.client).includes(k)));
    $('#bl').innerHTML = rows.length ? rows.map((p) => '<a class="card pc" href="#biz/' + encodeURIComponent(p.id) + '"><b>' + esc(p.name) + '</b>' +
      '<span class="pl"><span>' + esc([p.client, p.region].filter(Boolean).join(' · ') || p.year + '년') + '</span>' + stChip(p.status) + '</span>' +
      '<span class="pl"><span>' + esc(period(p)) + '</span><b class="num">' + (amountOf(p) ? won(amountOf(p)) : '') + '</b></span></a>').join('')
      : '<p class="empty">' + (B.items.length ? '맞는 사업이 없습니다' : '아직 사업이 없습니다') + '</p>';
  }

  // ---------------- 상세 ----------------
  async function detail(pid) {
    F.loading();
    let p, files, bnd, drw;
    try {
      [p, files, bnd, drw] = await Promise.all([api('/api/projects/' + encodeURIComponent(pid)), api('/api/projects/' + encodeURIComponent(pid) + '/files'),
        api('/api/projects/' + encodeURIComponent(pid) + '/boundary').catch(() => ({ tracks: [] })),
        api('/api/projects/' + encodeURIComponent(pid) + '/drawings').catch(() => ({ drawings: [] }))]);
    } catch (e) { F.fail(e); return; }
    if (F.S.tab !== 'biz') return;
    A.pname = p.name;
    const l = p.links || {}, d = l.design, b = l.bid, c = l.parcels;
    const hasDesign = files.some((f) => f.kind === '설계서' && /\.(xlsx|xlsm|xls)$/i.test(f.name));
    const kinds = {};
    files.forEach((f) => { (kinds[f.kind] = kinds[f.kind] || []).push(f); });
    const ow = c ? Object.entries(c.owners || {}).map((x) => x[0] + ' ' + x[1]).join(' · ') : '';
    F.main().innerHTML = '<a class="back" href="#biz">‹ 사업 목록</a><h1>' + esc(p.name) + '</h1>' +
      '<p class="muted">' + esc([p.client, p.region].filter(Boolean).join(' · ')) + ' ' + stChip(p.status) + '</p>' +
      (bnd.tracks.length || (drw.drawings || []).length ? '<div class="minimap" id="bmap"></div>' : '') +
      '<div class="btn2"><a class="btn" href="#map" id="bbig"' + (bnd.tracks.length ? '' : ' hidden') + '>경계 지도 크게</a>' +
      '<a class="btn primary" href="#biz/' + encodeURIComponent(pid) + '/analysis"' + (hasDesign ? '' : ' aria-disabled="true" data-nodesign="1"') + '>사업분석 보기</a></div>' +
      '<dl class="kv card">' + row('발주처', esc(p.client)) + row('기간', esc(period(p))) +
      row('도급액', d && d.contract ? won(d.contract) : '') +
      row('낙찰금액', b && b.amount ? '<b>' + won(Number(b.amount)) + '</b>' + (b.rate ? ' (' + esc(b.rate) + '%)' : '') : d && d.award_amount ? won(d.award_amount) : '') +
      row('예상 수익률', d && d.margin_pct != null ? esc(d.margin_pct) + '%' : '') +
      row('필지', c ? esc(c.count + '필지' + (c.area_ha != null ? ' · ' + c.area_ha + ' ha' : '')) : d && d.parcels ? esc(d.parcels + '필지' + (d.work_ha ? ' · ' + d.work_ha + ' ha' : '')) : '') +
      row('소유', esc(ow)) + row('소재지', esc(d && d.site)) +
      row('입찰', b ? esc((b.no || '') + (b.ord ? '-' + b.ord : '')) + (b.winner ? ' · 낙찰 ' + esc(b.winner) : '') : '') +
      row('메모', esc(p.memo)) + '</dl>' +
      '<h2 class="sec">파일 <small>누르면 폰에서 열기·받기</small></h2>' +
      (files.length ? '<div class="card files">' + Object.keys(kinds).map((k) => '<p class="fk">' + esc(k) + ' <small>' + kinds[k].length + '</small></p>' +
        kinds[k].map((f) => '<button type="button" class="f" data-f="' + f.id + '"><i>' + esc((f.name.split('.').pop() || '').slice(0, 4).toUpperCase()) + '</i><span>' + esc(f.name) + '</span><em>' + size(f.size) + '</em></button>').join('')).join('') + '</div>'
        : '<p class="empty">올린 파일이 없습니다</p>');
    const nd = F.main().querySelector('[data-nodesign]');
    if (nd) nd.addEventListener('click', (e) => { e.preventDefault(); toast('이 사업에 올린 설계서(엑셀)가 없습니다. PC 에서 사업 파일 → 설계서로 올려 주세요.'); });
    $('#bbig') && $('#bbig').addEventListener('click', () => { F.S.pid = pid; F.save('fm.pid', pid); });
    F.main().querySelectorAll('[data-f]').forEach((x) => x.addEventListener('click', () => openFile(pid, files.find((f) => String(f.id) === x.dataset.f))));
    if ($('#bmap')) miniMap(bnd, drw.drawings || []);
  }
  const size = (n) => n == null ? '' : n >= 1048576 ? (n / 1048576).toFixed(1) + 'MB' : Math.max(1, Math.round(n / 1024)) + 'KB';

  function miniMap(bnd, drawings) {
    const m = L.map('bmap', { zoomControl: false, attributionControl: false, maxZoom: 21, preferCanvas: true });
    F.BASES.sat().addTo(m);
    const g = L.featureGroup().addTo(m);
    bnd.tracks.forEach((t) => {
      L.polyline(t.coords, { color: '#000', weight: 5, opacity: 0.4, interactive: false }).addTo(g);
      L.polyline(t.coords, { color: t.color || '#FFE14D', weight: 2.5, interactive: false }).addTo(g);
    });
    drawings.filter((x) => x.version > 0 && x.bounds && x.bounds.length === 4).forEach((x) => {
      const bb = [[x.bounds[1], x.bounds[0]], [x.bounds[3], x.bounds[2]]];
      if (window.FMP) window.FMP.drawingLayer(x).then((ly) => { if (ly && m._loaded !== false) ly.addTo(m); }).catch(() => {});
      if (!bnd.tracks.length) g.addLayer(L.rectangle(bb, { color: '#38E1FF', weight: 1, fill: false, interactive: false }));
    });
    const b = g.getBounds();
    if (b.isValid()) m.fitBounds(b, { padding: [14, 14] }); else m.setView([37.9, 127.6], 9);
  }

  // 파일: 토큰을 붙여 받아 둔 뒤 '열기' 를 누르게 (폰 브라우저가 비동기 새 창을 막기 때문)
  async function openFile(pid, f) {
    if (!f) return;
    sheet('<h2>' + esc(f.name) + '</h2><p class="muted" id="fs">받는 중… (' + size(f.size) + ')</p><div class="stack" id="fa"></div>');
    try {
      const r = await fetch('/api/projects/' + encodeURIComponent(pid) + '/files/' + f.id, { headers: { Authorization: 'Bearer ' + F.S.token } });
      if (!r.ok) { let m = '받지 못했습니다 (' + r.status + ')'; try { m = (await r.json()).detail || m; } catch (e) { /* 무시 */ } throw new Error(m); }
      const ext = (f.name.split('.').pop() || '').toLowerCase();
      const type = { pdf: 'application/pdf', jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', gpx: 'application/gpx+xml', txt: 'text/plain' }[ext] || 'application/octet-stream';
      const url = URL.createObjectURL(new Blob([await r.blob()], { type }));
      const view = type !== 'application/octet-stream';
      $('#fs').textContent = view ? '받았습니다.' : '받았습니다. 엑셀·한글·도면 파일은 폰에 저장한 뒤 그 앱으로 엽니다.';
      $('#fa').innerHTML = (view ? '<a class="btn primary wide" href="' + url + '" target="_blank" rel="noopener">열기</a>' : '') +
        '<a class="btn ' + (view ? '' : 'primary ') + 'wide" href="' + url + '" download="' + esc(f.name) + '">폰에 저장</a><button class="btn wide" type="button" data-close>닫기</button>';
    } catch (e) { $('#fs').textContent = e.message; $('#fa').innerHTML = '<button class="btn wide" type="button" data-close>닫기</button>'; }
  }

  // ---------------- 사업분석 (보기만) ----------------
  const A = { pid: '', tab: 'cost', data: null, extras: null, photos: null, presets: null, use: null, pname: '', award: null };
  const ATABS = [['cost', '원가·수익률'], ['works', '작업공정'], ['equip', '투입 장비'], ['parcels', '필지·소유자'], ['photos', '사진'], ['notes', '유의사항']];
  const n1 = (v) => v == null ? '-' : (+v).toLocaleString('ko-KR', { maximumFractionDigits: 1 });
  const ha = (m2) => m2 == null ? '-' : (m2 / 10000).toLocaleString('ko-KR', { maximumFractionDigits: 4 }) + ' ha';
  const base = (pid) => '/api/m/analysis/' + encodeURIComponent(pid);
  async function analysis(pid, sub) {
    if (A.pid !== pid) Object.assign(A, { pid, tab: 'cost', data: null, extras: null, photos: null, use: null, award: null });
    if (sub && ATABS.some((t) => t[0] === sub)) A.tab = sub;
    const head = (note) => '<a class="back" href="#biz/' + encodeURIComponent(pid) + '">‹ ' + esc(A.pname || '사업') + '</a><h1>사업분석</h1><p class="muted" id="af">' + esc(note || '') + '</p>';
    if (!A.data || A.data.state !== 'done') {
      F.main().innerHTML = head('설계서 읽는 중') + '<p class="empty" id="ast">서버가 설계서를 읽고 있습니다</p>';
      try {
        if (!A.pname) A.pname = (await api('/api/projects/' + encodeURIComponent(pid))).name;
        for (;;) {
          A.data = await api(base(pid));
          if (F.S.tab !== 'biz' || A.pid !== pid) return;
          if (A.data.state === 'done') break;
          if (A.data.state === 'failed') throw new Error(A.data.error);
          const st = $('#ast'); if (st) st.textContent = (A.data.step || '읽는 중') + ' · ' + A.data.elapsed + '초 (큰 설계서는 1~2분)';
          await new Promise((r) => setTimeout(r, 1500));
        }
        if (!A.presets) A.presets = await api('/api/m/presets').catch(() => null);
      } catch (e) { F.main().innerHTML = head() + '<p class="empty">' + esc(e.message) + '</p>'; return; }
    }
    const book = A.data.design.book;
    F.main().innerHTML = head((book.project || A.pname) + ' · ' + A.data.design.file) +
      '<div class="chips" role="tablist">' + ATABS.map(([k, t]) => '<button type="button" role="tab" data-at="' + k + '" aria-pressed="' + (A.tab === k) + '">' + t + '</button>').join('') + '</div><div id="ab"></div>';
    F.main().querySelectorAll('[data-at]').forEach((b) => b.addEventListener('click', () => { A.tab = b.dataset.at; history.replaceState(null, '', '#biz/' + encodeURIComponent(pid) + '/analysis/' + A.tab); analysis(pid); }));
    const box = $('#ab');
    try { await ({ cost, works, equip, parcels, photos, notes })[A.tab](box, book); } catch (e) { box.innerHTML = '<p class="empty">' + esc(e.message) + '</p>'; }
  }
  async function needExtras() { if (!A.extras) A.extras = await api(base(A.pid) + '/extras'); return A.extras; }

  function cost(box, book) {
    const pr = (A.presets && A.presets.presets) || {};
    if (!A.use) A.use = Object.assign({}, (A.presets && A.presets.fallback) || {}, pr[(A.presets && A.presets.default) || '보통'] || {});
    if (A.award == null) A.award = A.data.award_amount || book.contract || 0;
    box.innerHTML = '<label class="inrow">낙찰금액<input id="aw" inputmode="numeric" value="' + (A.award ? A.award.toLocaleString('ko-KR') : '') + '" placeholder="원"> 원</label>' +
      '<p class="muted" style="margin:-4px 2px 8px">설계 도급액 ' + won(book.contract) + (A.data.award_amount ? ' · 사업에 연결된 낙찰금액을 넣어 둠' : '') + '</p>' +
      '<div class="chips">' + Object.keys(pr).map((k) => '<button type="button" data-pr="' + esc(k) + '" aria-pressed="' + same(pr[k]) + '">' + esc(k) + '</button>').join('') + '</div>' +
      '<div id="ar"><p class="empty">계산 중</p></div><p class="muted">숫자를 바꿔 보는 것만 됩니다. 저장·엑셀 만들기는 PC 사업분석에서.</p>';
    let t;
    $('#aw').addEventListener('input', (e) => { const v = Number(e.target.value.replace(/[^0-9]/g, '')); A.award = v; clearTimeout(t); t = setTimeout(run, 400); });
    $('#aw').addEventListener('blur', (e) => { if (A.award) e.target.value = A.award.toLocaleString('ko-KR'); });
    box.querySelectorAll('[data-pr]').forEach((b) => b.addEventListener('click', () => {
      A.use = Object.assign({}, A.presets.fallback, pr[b.dataset.pr]);
      box.querySelectorAll('[data-pr]').forEach((x) => x.setAttribute('aria-pressed', x === b)); run();
    }));
    return run();
  }
  const same = (u) => !!A.use && Object.keys(u).every((k) => Number(A.use[k]) === Number(u[k]));
  async function run() {
    const el = $('#ar'); if (!el) return;
    let r;
    try { r = await api(base(A.pid) + '/analyze', { method: 'POST', json: { award_amount: A.award || null, use: A.use } }); } catch (e) { el.innerHTML = '<p class="empty">' + esc(e.message) + '</p>'; return; }
    if (!$('#ar')) return;
    const kinds = Object.values(r.by_kind || {});
    el.innerHTML = '<div class="big3"><div><span>적용 도급액</span><b>' + won(r.contract_applied) + '</b></div>' +
      '<div class="' + (r.profit >= 0 ? 'g' : 'r') + '"><span>예상 이익</span><b>' + won(r.profit) + '</b></div><div><span>이익률</span><b>' + n1(r.margin_pct) + '%</b></div></div>' +
      (r.warning ? '<p class="err">' + esc(r.warning) + '</p>' : '') +
      '<table class="rows"><thead><tr><th>종류</th><th>투입률</th><td class="n">적용 → 예상 지출</td></tr></thead><tbody>' +
      kinds.map((k) => '<tr><th>' + esc(k.name) + '</th><td>' + pctOf(k.name, r) + '</td><td class="n">' + won(k.applied) + ' → ' + won(k.spend) + '</td></tr>').join('') +
      '</tbody></table><details><summary class="muted">원가계산서 항목별 보기</summary><table class="rows" style="margin-top:6px"><tbody>' +
      r.rows.filter((x) => !x.blank).map((x) => '<tr><td>' + esc(x.label) + '</td><td class="n">' + won(x.applied) + ' · ' + n1(x.use_pct) + '%</td></tr>').join('') + '</tbody></table></details>' +
      '<p class="muted">' + esc(r.ratio_note || '') + '</p>';
  }
  const pctOf = (name, r) => { const row = r.rows.find((x) => x.kind_name === name); return row ? n1(row.use_pct) + '%' : ''; };

  async function works(box) {
    box.innerHTML = '<p class="empty">공정 꺼내는 중</p>';
    const w = (await needExtras()).works;
    let h = '';
    if (w.days || w.total_people) h += '<div class="big3"><div><span>작업기간</span><b>' + (w.days ? w.days + '일' : '-') + '</b></div><div><span>총 소요인원</span><b>' + (w.total_people ? n1(w.total_people) + '명' : '-') + '</b></div><div><span>1일 소요인원</span><b>' + (w.daily_people ? n1(w.daily_people) + '명' : '-') + '</b></div></div>';
    if (w.procs.length) h += '<h2 class="sec">예정공정</h2><table class="rows"><tbody>' + w.procs.map((p) => '<tr><td>' + esc(p.name) + '</td><td class="n">' + (p.people != null ? n1(p.people) + '인 × ' + n1(p.days) + '일' : '') + '</td></tr>').join('') + '</tbody></table>';
    if (w.items.length) h += '<h2 class="sec">설계 공종</h2><table class="rows"><tbody>' + w.items.map((i) => '<tr><td' + (i.sub ? ' style="padding-left:20px"' : '') + '>' + (i.group ? '<b>' + esc(i.name) + '</b>' : esc(i.name)) + (i.code ? ' <small class="muted">' + esc(i.code) + '</small>' : '') + '</td><td class="n">' + (i.qty != null ? n1(i.qty) + ' ' + esc(i.unit) + '<br>' : '') + won(i.amount) + '</td></tr>').join('') + '</tbody></table>';
    if (w.steps.length) h += '<h2 class="sec">단위작업과 ha당 투입 인원</h2><table class="rows"><tbody>' + w.steps.map((s) => '<tr><td>' + esc(s.step) + '</td><td>' + esc(s.labor.join(', ')) + '</td></tr>').join('') + '</tbody></table>';
    box.innerHTML = h || '<p class="empty">공정 정보 없음</p>';
  }
  async function equip(box) {
    box.innerHTML = '<p class="empty">장비 꺼내는 중</p>';
    const eq = (await needExtras()).equipment;
    box.innerHTML = eq.length ? '<div class="card menu">' + eq.map((e) => '<div class="mi"><span><b>' + esc(e.name) + '</b>' + (e.detail ? '<small>' + esc(e.detail) + '</small>' : '') + '</span></div>').join('') + '</div>' : '<p class="empty">장비 정보 없음</p>';
  }
  function parcels(box, book) {
    const ps = book.parcels || [];
    if (!ps.length) { box.innerHTML = '<p class="empty">필지조서 없음</p>'; return; }
    const tot = ps.reduce((a, p) => a + (p.work_m2 || 0), 0);
    box.innerHTML = '<p class="muted">' + ps.length + '필지 · 사업면적 ' + ha(tot) + ' · ' + esc((book.parcel_sheet || '').split(':').pop()) + ' 시트</p>' +
      ps.map((p) => '<div class="card"><div class="w-top"><b>' + esc(p.label || p.jibun) + ' <small class="muted">' + esc(p.jimok) + '</small></b><span class="num">' + ha(p.work_m2) + '</span></div>' +
        '<div class="w-line">' + esc(p.address) + (p.parcel_m2 != null ? ' · 필지 ' + Math.round(p.parcel_m2).toLocaleString('ko-KR') + '㎡' : '') + '</div>' +
        (p.owner || p.owner_addr ? '<div class="w-line">소유 <b>' + esc(p.owner) + '</b> ' + esc(p.owner_addr) + '</div>' : '') +
        (p.contact ? '<div class="w-acts"><a class="btn" href="tel:' + esc(p.contact.replace(/[^0-9+]/g, '')) + '">전화 ' + esc(p.contact) + '</a></div>' : '') +
        (p.memo ? '<div class="w-line">' + esc(p.memo) + '</div>' : '') + '</div>').join('');
  }
  async function photos(box) {
    box.innerHTML = '<p class="empty">사진 꺼내는 중 (처음엔 조금 걸림)</p>';
    if (!A.photos) A.photos = (await api(base(A.pid) + '/photos')).photos;
    const site = A.photos.filter((p) => p.kind === '현장사진');
    if (!site.length) { box.innerHTML = '<p class="empty">설계서에 붙은 현장사진이 없습니다</p>'; return; }
    box.innerHTML = '<div class="photos">' + site.map((p, i) => '<figure><img alt="" data-ph="' + esc(p.file) + '"><figcaption>' + esc(p.caption || p.sheet + ' ' + (i + 1)) + '</figcaption></figure>').join('') + '</div>';
    // 사진도 로그인 토큰을 붙여 받아야 해서 하나씩 받아 붙임
    for (const img of box.querySelectorAll('[data-ph]')) {
      try {
        const r = await fetch(base(A.pid) + '/photo/' + encodeURIComponent(img.dataset.ph), { headers: { Authorization: 'Bearer ' + F.S.token } });
        if (!r.ok) continue;
        img.src = URL.createObjectURL(await r.blob());
        img.addEventListener('click', () => window.open(img.src, '_blank'));
      } catch (e) { /* 다음 사진 */ }
      if (!document.body.contains(box)) return;
    }
  }
  async function notes(box) {
    box.innerHTML = '<p class="empty">설명서 꺼내는 중</p>';
    const N = (await needExtras()).notes;
    const key = Array.isArray(N) ? [] : N.key; const ns = Array.isArray(N) ? N : N.sheets;
    let h = key.length ? '<h2 class="sec">먼저 볼 내용 (작업방법·유의·안전)</h2><div class="card"><ul class="nl">' + key.map((x) => '<li>' + esc(x.text) + (x.count > 1 ? ' <span class="chip none">' + x.count + '곳 공통</span>' : '') + '</li>').join('') + '</ul></div>' : '';
    h += ns.map((n) => '<details class="card"><summary><b>' + esc(n.sheet) + '</b> <small class="muted">' + n.lines.length + '줄</small></summary><ul class="nl">' + n.lines.map((l) => '<li>' + esc(l) + '</li>').join('') + '</ul></details>').join('');
    box.innerHTML = h || '<p class="empty">설명서·시방서 없음</p>';
  }
  window.FMA = { render: analysis };

  F.VIEWS.biz = (args) => {
    if (!args[0]) return list();
    if (args[1] === 'analysis') return analysis(args[0], args[2]);
    return detail(args[0]);
  };
  F.bizReset = () => { B.items = null; };
})();
