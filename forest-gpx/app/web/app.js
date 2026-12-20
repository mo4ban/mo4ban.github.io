(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const state = { id: null, info: null, preview: null, report: null, sel: { boundary: [], cadastre: [], jibun_text: [], design: [] },
    autoName: true, waypoints: false, batch: null, batchIdx: null };

  // 파일 이름에서 사업명 후보 만들기: 앞 번호, '_03.작업지시도' 같은 꼬리 제거, 괄호 안 사업명 우선
  function cleanName(file) {
    let s = file.replace(/\.(dwg|dxf)$/i, '').replace(/^\d+\.\s*/, '').trim();
    const paren = s.match(/\(([^)]*\d{4}[^)]*)\)/);
    const cut = s.replace(/[_\s]*\d*\.?\s*(작업지시도|도면|설계도)[^_]*$/, '').trim();
    if (cut) return cut;
    return paren ? paren[1].trim() : s;
  }
  function nameCandidates(info) {
    const list = (info.titles || []).slice();
    const c = cleanName(info.file);
    if (c && !list.includes(c)) list.push(c);
    return list;
  }
  const panel = $('#panel');
  const svg = $('#svg');
  const NS = 'http://www.w3.org/2000/svg';

  // ---------- 공통 ----------
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
  let toastT;
  window.forestToast = (m) => toast(m);
  function toast(msg, ms) {
    const t = $('#toast'); t.textContent = msg; t.dataset.show = 'true';
    clearTimeout(toastT); toastT = setTimeout(() => { t.dataset.show = 'false'; }, ms || 3200);
  }
  async function api(path, opts) {
    let r;
    try { r = await fetch(path, opts); }
    catch (e) {
      throw new Error(opts && opts.body instanceof FormData
        ? '파일을 프로그램으로 보내지 못했습니다. 엑셀에서 열려 있거나 네트워크 드라이브·압축파일 안에 있는 파일이면, 엑셀을 닫거나 바탕화면에 복사한 뒤 다시 넣어 주세요. (' + e.message + ')'
        : '프로그램 내부 서버에 연결하지 못했습니다. 프로그램을 다시 켜 주세요. (' + e.message + ')');
    }
    const ct = r.headers.get('content-type') || '';
    const body = ct.includes('json') ? await r.json() : await r.text();
    if (!r.ok) throw new Error((body && body.detail) || body || r.statusText);
    return body;
  }
  function setStep(name, st, sub) {
    const b = document.querySelector('.step[data-step="' + name + '"]');
    if (!b) return;
    b.dataset.state = st;
    if (sub != null) b.querySelector('span').textContent = sub;
  }
  function current(name) {
    document.querySelectorAll('.step').forEach((b) => b.removeAttribute('aria-current'));
    const b = document.querySelector('.step[data-step="' + name + '"]');
    if (b) b.setAttribute('aria-current', 'step');
  }
  // SVG 요소에는 hidden 속성 프로퍼티가 없어서 속성으로 직접 다룬다
  function show(el, on) { if (on) el.removeAttribute('hidden'); else el.setAttribute('hidden', ''); }

  // ---------- 1. 도면 열기 ----------
  const drop = $('#drop');
  const fileInput = $('#fileInput');
  ['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.dataset.over = 'true'; }));
  ['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, () => { drop.dataset.over = 'false'; }));
  function openFiles(list) {
    const fs = [...list].filter((f) => /\.(dwg|dxf)$/i.test(f.name));
    if (!fs.length) { toast('DWG 또는 DXF 파일만 열 수 있습니다.'); return; }
    if (fs.length > 1) batchOpen(fs); else { state.batch = null; openFile(fs[0]); }
  }
  drop.addEventListener('drop', (e) => { e.preventDefault(); openFiles(e.dataTransfer.files); });
  fileInput.addEventListener('change', () => openFiles(fileInput.files));
  $('#pname').addEventListener('input', () => { state.autoName = false; });
  $('#openBtn').addEventListener('click', () => { fileInput.value = ''; fileInput.click(); });

  async function openFile(f) {
    if (!/\.(dwg|dxf)$/i.test(f.name)) { toast('DWG 또는 DXF 파일만 열 수 있습니다.'); return; }
    state.report = null; state.preview = null; state.epsg = null; state.mapEpsg = null; state.view = 'map'; // 경계가 있으면 지도를 먼저 보여 준다 (없으면 applyView 가 도면으로)
    ['pick', 'dxf', 'crs', 'jibun', 'gpx'].forEach((s) => setStep(s, 'todo'));
    show(drop, false); show(svg, false); show($('#map'), false); show($('#coord'), false); show($('#busy'), true);
    $('#busyMsg').textContent = '도면을 올리는 중';
    $('#fileNote').textContent = f.name;
    setStep('open', 'todo', f.name);
    if (!$('#pname').value.trim() || state.autoName) { $('#pname').value = cleanName(f.name); state.autoName = true; }
    try {
      const fd = new FormData(); fd.append('file', f);
      const { id } = await api('/api/open', { method: 'POST', body: fd });
      state.id = id;
      poll();
    } catch (e) { fail(e.message); }
  }
  async function poll() {
    try {
      const j = await api('/api/jobs/' + state.id);
      $('#busyMsg').textContent = j.message;
      if (j.status === 'ready') { state.info = j; ready(); return; }
      if (j.status === 'error') { fail(j.message); return; }
      setTimeout(poll, 800);
    } catch (e) { fail(e.message); }
  }
  function fail(msg) {
    show($('#busy'), false); show(drop, true);
    panel.innerHTML = '<section class="sec"><div class="sec-head"><h3>도면을 열지 못했습니다</h3></div><p class="also">' + esc(msg) + '</p></section>';
  }

  // ---------- 2. 경계 고르기 ----------
  function ready() {
    show($('#busy'), false);
    setStep('open', 'done', state.info.file + (state.info.converter ? ' (' + state.info.converter + ')' : ''));
    current('pick');
    const sg = state.info.suggest;
    state.sel = { boundary: sg.boundary.slice(), cadastre: sg.cadastre.slice(0, 1), jibun_text: sg.jibun_text.slice(0, 1), design: sg.design.slice() };
    const names = nameCandidates(state.info);
    $('#nameList').innerHTML = names.map((n) => '<option value="' + esc(n) + '"></option>').join('');
    if (state.autoName && names[0]) $('#pname').value = names[0];
    renderPick();
    refreshPreview();
  }
  function layerOptions(list, chosen) {
    return '<option value="">없음</option>' + list.map((l) => '<option' + (chosen.includes(l.name) ? ' selected' : '') + ' value="' + esc(l.name) + '">' + esc(l.name) + '</option>').join('');
  }
  function renderPick() {
    const L = state.info.layers;
    const ringLayers = L.filter((l) => l.rings > 0);
    const textLayers = L.filter((l) => l.jibun_texts > 0).sort((a, b) => b.jibun_texts - a.jibun_texts);
    const lays = state.info.layouts || [];
    const site = lays.map((l) => l.location).find(Boolean);
    const legend = [...new Set(lays.flatMap((l) => l.legend || []))];
    const layHtml = lays.length ? '<section class="sec"><div class="sec-head"><h3>배치(인쇄 화면) 참고</h3></div>' +
      '<div class="lay-list">' + lays.map((l, i) => '<button class="mini" type="button" data-lay="' + i + '">' + esc(l.name) + '</button>').join('') +
      '<button class="mini" type="button" data-lay="-1">도면 미리보기</button></div>' +
      (site ? '<p class="facts">표제란 위치 <b>' + esc(site) + '</b></p>' : '') +
      (legend.length ? '<p class="facts">범례 ' + legend.map(esc).join(', ') + '</p>' : '') +
      '</section>' : '';
    // 전체 레이어 (면이 없는 열린 선 레이어 — 운재로 등 — 도 고를 수 있게)
    const items = L.map((l) => {
      const on = state.sel.boundary.includes(l.name);
      const lines = l.lines || 0;
      const meta = [l.rings ? l.rings + '개 ' + l.ha + 'ha' : '', lines ? '선 ' + lines + '개' : ''].filter(Boolean).join(' · ') || '면·선 없음';
      const hint = state.info.suggest.boundary.includes(l.name) ? '<span class="hint">추천</span> ' : '';
      return '<li><label><input type="checkbox" data-b="' + esc(l.name) + '"' + (on ? ' checked' : '') + (l.rings || lines ? '' : ' disabled') + '>' +
        '<span class="name">' + hint + esc(l.name) + (l.printed === '꺼짐' ? ' <span class="state">(인쇄 안 됨)</span>' : (l.printed && !l.printed.startsWith('0/') ? ' <span class="hint">인쇄 화면 안</span>' : '')) + '</span><span class="meta num">' + meta + '</span></label></li>';
    }).join('');
    panel.innerHTML =
      '<section class="sec"><div class="sec-head"><h3>레이어 선택</h3></div>' +
      '<ul class="layers">' + items + '</ul><p class="also" id="pickNote"></p></section>' + layHtml +
      '<section class="sec"><div class="sec-head"><h3>지번 대조에 쓸 레이어</h3></div>' +
      '<label class="field">도면 속 지적선<select id="selCad">' + layerOptions(ringLayers.slice().sort((a, b) => b.rings - a.rings), state.sel.cadastre) + '</select></label>' +
      '<label class="field">지번 문자<select id="selJib">' + layerOptions(textLayers, state.sel.jibun_text) + '</select></label>' +
      '<label class="field">설계 대상지적<select id="selDes">' + layerOptions(textLayers, state.sel.design) + '</select></label>' +
      '</section>' +
      '<section class="sec"><div class="sec-head"><h3>설계서 (선택)</h3></div>' + (state.design ? '<p class="facts">' + esc(state.design.file) + ': 필지 <b>' + state.design.book.parcels.length + '개</b>를 설계 지번으로 씁니다.</p>' : '<p class="also">설계서 엑셀을 넣으면 필지조서의 지번과 사업면적으로 더 정확히 대조합니다.</p>') +
      '<button class="ghost" type="button" id="addDesign">' + (state.design ? '다른 설계서' : '설계서 엑셀 넣기') + '</button></section>' +
      '<section class="sec"><label class="check"><input type="checkbox" id="wpt"' + (state.waypoints ? ' checked' : '') + '>GPX 에 지번 위치(웨이포인트) 넣기</label>' +
      '<button class="primary" type="button" id="runBtn">점검 실행</button>' +
      '</section>';
    panel.querySelectorAll('input[data-b]').forEach((c) => c.addEventListener('change', () => {
      state.sel.boundary = [...panel.querySelectorAll('input[data-b]:checked')].map((x) => x.dataset.b);
      refreshPreview();
    }));
    const bindSel = (id, key) => $(id).addEventListener('change', (e) => { state.sel[key] = e.target.value ? [e.target.value] : []; refreshPreview(); });
    bindSel('#selCad', 'cadastre'); bindSel('#selJib', 'jibun_text'); bindSel('#selDes', 'design');
    $('#runBtn').addEventListener('click', () => runCheck());
    panel.querySelectorAll('button[data-lay]').forEach((b) => b.addEventListener('click', () => showSheet(+b.dataset.lay)));
    $('#wpt').addEventListener('change', (e) => { state.waypoints = e.target.checked; });
    $('#addDesign').addEventListener('click', () => designInput.click());
    addBackToBatch();
  }

  let pvSeq = 0;
  async function refreshPreview() {
    const seq = ++pvSeq;
    const note = $('#pickNote');
    if (!state.sel.boundary.length) { show(svg, false); if (note) note.textContent = '경계 레이어를 하나 이상 고르세요.'; setStep('pick', 'todo', '레이어 선택'); return; }
    try {
      const pv = await api('/api/jobs/' + state.id + '/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ boundary: state.sel.boundary, cadastre: state.sel.cadastre, jibun_text: state.sel.jibun_text.concat(state.sel.design) }) });
      if (seq !== pvSeq) return;
      state.preview = pv;
      draw(pv);
      const nl = (pv.lines || []).length;
      if (note) note.textContent = (pv.rings.length ? '구역 ' + pv.rings.length + '개, 사업면적 ' + pv.total_ha + 'ha' : '닫힌 경계(면)가 없습니다. 면 레이어를 함께 고르세요.') +
        (nl ? ' · 선 ' + nl + '개 (GPX·DXF 에 선으로, 면적에는 안 넣음)' : '');
      setStep('pick', pv.rings.length ? 'done' : 'todo', pv.rings.length ? state.sel.boundary.join(', ') + ', ' + pv.rings.length + '개 구역' : '레이어 선택');
    } catch (e) { toast(e.message); }
  }

  // ---------- 도면 보기: 휠 확대(마우스 위치 기준, 부드럽게), 끌어서 이동, 두 번 눌러 확대 ----------
  const VB = { cur: null, goal: null, full: null, raf: 0 };
  function draw(pv) {
    show($('#sheet'), false);
    svg.innerHTML = ''; VB.sw = null;
    if (!pv.rings.length && !(pv.lines || []).length) { show(svg, false); return; }
    const [x0, y0, x1, y1] = pv.view;
    VB.full = [x0, -y1, x1 - x0, y1 - y0];
    if (!VB.keep) VB.cur = VB.goal = VB.full.slice();
    VB.keep = false;
    svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
    const pts = (a) => a.map((p) => p[0] + ',' + (-p[1])).join(' ');
    const g = (name) => { const e = document.createElementNS(NS, 'g'); e.setAttribute('class', 'layer'); e.dataset.name = name; svg.appendChild(e); return e; };
    const gc = g('cadastre');
    pv.parcels.forEach((p) => { const e = document.createElementNS(NS, 'polygon'); e.setAttribute('points', pts(p)); e.setAttribute('class', 'parcel'); gc.appendChild(e); });
    const gl = g('labels');
    pv.labels.forEach((l) => { const t = document.createElementNS(NS, 'text'); t.setAttribute('x', l.x); t.setAttribute('y', -l.y); t.setAttribute('class', 'label'); t.textContent = l.t; gl.appendChild(t); });
    const gb = g('boundary');
    pv.rings.forEach((r, i) => {
      const e = document.createElementNS(NS, 'polygon');
      e.setAttribute('points', pts(r.pts)); e.setAttribute('class', 'bnd drawing'); e.setAttribute('pathLength', '1');
      e.style.animationDelay = Math.min(i * 60, 600) + 'ms';
      const t = document.createElementNS(NS, 'title'); t.textContent = '구역 ' + (i + 1) + ': ' + r.ha + 'ha (' + r.layer + ')'; e.appendChild(t);
      gb.appendChild(e);
    });
    (pv.lines || []).forEach((r) => {  // 열린 선 (운재로 등)
      const e = document.createElementNS(NS, 'polyline');
      e.setAttribute('points', pts(r.pts)); e.setAttribute('class', 'bnd bnd-line');
      const t = document.createElementNS(NS, 'title'); t.textContent = '선 (' + r.layer + ')'; e.appendChild(t);
      gb.appendChild(e);
    });
    syncLayerToggles();
    applyVB();
    applyView();
  }
  // 화면 1px 이 도면에서 몇 m 인지 (preserveAspectRatio meet 기준)
  function unitPerPx(vb) { const r = svg.getBoundingClientRect(); return Math.max(vb[2] / Math.max(r.width, 1), vb[3] / Math.max(r.height, 1)); }
  function applyVB() {
    const v = VB.cur; if (!v) return;
    svg.setAttribute('viewBox', v.join(' '));
    if (!svg.getBoundingClientRect().width) return; // 숨겨져 있으면 굵기·글자는 보일 때 맞춘다
    const u = unitPerPx(v);
    const sw = (2.6 * u).toFixed(4);
    if (VB.sw !== sw) { VB.sw = sw; svg.querySelectorAll('.bnd').forEach((e) => { e.style.strokeWidth = sw; }); }
    const gl = svg.querySelector('.layer[data-name="labels"]');
    if (gl) { const fs = (12 * u).toFixed(4); if (gl.getAttribute('font-size') !== fs) gl.setAttribute('font-size', fs); scheduleDeclutter(); }
    // 좌표 글: 칸은 한 번만 만들고 숫자만 바꾼다 (확대·이동 중 매 프레임 다시 만들면 버벅임)
    const c = $('#coord');
    if (!c._n) {
      c.innerHTML = '<span>동 <span class="num"></span></span><span>북 <span class="num"></span></span><span>폭 <span class="num"></span></span>' +
        '<button class="mini" type="button" id="fitBtn">전체 보기</button>';
      c._n = c.querySelectorAll('.num');
      $('#fitBtn').addEventListener('click', () => animateTo(VB.full.slice()));
    }
    c._n[0].textContent = Math.round(v[0] + v[2] / 2).toLocaleString();
    c._n[1].textContent = Math.round(-(v[1] + v[3] / 2)).toLocaleString();
    c._n[2].textContent = Math.round(v[2]).toLocaleString() + 'm';
  }
  // 지번 글자 정리: 화면에서 서로 겹치면 뒤의 것을 숨긴다. 사업 경계에 가까운 지번부터 자리를 준다.
  let declT;
  function scheduleDeclutter() { clearTimeout(declT); declT = setTimeout(declutter, VB.raf ? 140 : 30); }
  function declutter() {
    const gl = svg.querySelector('.layer[data-name="labels"]'); const v = VB.cur;
    if (!gl || !v || !state.preview) return;
    const r = svg.getBoundingClientRect(); if (!r.width) return;
    const u = unitPerPx(v); const ox = (r.width - v[2] / u) / 2, oy = (r.height - v[3] / u) / 2;
    const texts = gl.children; const cell = 28; const occ = new Set();
    const cx = (state.preview.view[0] + state.preview.view[2]) / 2, cy = (state.preview.view[1] + state.preview.view[3]) / 2;
    if (!gl._order) {
      const L = state.preview.labels;
      gl._order = [...L.keys()].sort((a, b) => ((L[a].x - cx) ** 2 + (L[a].y - cy) ** 2) - ((L[b].x - cx) ** 2 + (L[b].y - cy) ** 2));
    }
    let shown = 0;
    for (const i of gl._order) {
      const l = state.preview.labels[i]; const t = texts[i]; if (!t) continue;
      const px = (l.x - v[0]) / u + ox, py = (-l.y - v[1]) / u + oy;
      const w = Math.max(1, l.t.length) * 7.2, h = 14;
      let ok = px > -w && px < r.width + w && py > -h && py < r.height + h;
      const keys = [];
      if (ok) {
        for (let gx = Math.floor(px / cell); gx <= Math.floor((px + w) / cell); gx++) for (let gy = Math.floor((py - h) / cell); gy <= Math.floor(py / cell); gy++) { const k = gx + ':' + gy; if (occ.has(k)) { ok = false; break; } keys.push(k); }
      }
      if (ok) { keys.forEach((k) => occ.add(k)); shown++; }
      const disp = ok ? '' : 'none';
      if (t.style.display !== disp) t.style.display = disp;  // 바뀐 글자만 건드려 다시 그리는 양을 줄인다
    }
    gl.dataset.shown = shown;
  }
  function animateTo(goal) {
    VB.goal = goal;
    if (VB.raf) return;
    const step = () => {
      const c = VB.cur, g = VB.goal; let done = true;
      for (let i = 0; i < 4; i++) { const d = g[i] - c[i]; if (Math.abs(d) > Math.abs(g[2]) * 1e-4) { c[i] += d * 0.22; done = false; } else c[i] = g[i]; }
      applyVB();
      VB.raf = done ? 0 : requestAnimationFrame(step);
    };
    VB.raf = requestAnimationFrame(step);
  }
  function svgPoint(ev, vb) {
    const r = svg.getBoundingClientRect(); const u = unitPerPx(vb);
    const ox = (r.width - vb[2] / u) / 2, oy = (r.height - vb[3] / u) / 2; // meet 여백
    return [vb[0] + (ev.clientX - r.left - ox) * u, vb[1] + (ev.clientY - r.top - oy) * u];
  }
  function zoomAt(ev, factor) {
    const g = VB.goal.slice(); const [px, py] = svgPoint(ev, g);
    const w = Math.min(Math.max(g[2] * factor, 5), VB.full[2] * 8);
    const k = w / g[2];
    animateTo([px - (px - g[0]) * k, py - (py - g[1]) * k, g[2] * k, g[3] * k]);
  }
  svg.addEventListener('wheel', (e) => { if (!VB.goal) return; e.preventDefault(); zoomAt(e, Math.exp(e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0018))); }, { passive: false });
  svg.addEventListener('dblclick', (e) => { if (VB.goal) zoomAt(e, e.shiftKey ? 2 : 0.5); });
  let dragFrom = null;
  svg.addEventListener('pointerdown', (e) => { if (!VB.goal || e.button !== 0) return; dragFrom = { x: e.clientX, y: e.clientY, vb: VB.goal.slice() }; svg.setPointerCapture(e.pointerId); svg.classList.add('grabbing'); });
  svg.addEventListener('pointermove', (e) => {
    if (!dragFrom) return;
    const u = unitPerPx(dragFrom.vb); const v = dragFrom.vb;
    VB.goal = VB.cur = [v[0] - (e.clientX - dragFrom.x) * u, v[1] - (e.clientY - dragFrom.y) * u, v[2], v[3]];
    applyVB();
  });
  const endDrag = () => { dragFrom = null; svg.classList.remove('grabbing'); };
  svg.addEventListener('pointerup', endDrag); svg.addEventListener('pointercancel', endDrag);
  window.addEventListener('resize', () => { if (VB.cur) applyVB(); });

  function layerOn(name) { const b = document.querySelector('.seg button[data-layer="' + name + '"]'); return !b || b.getAttribute('aria-pressed') === 'true'; }
  function syncLayerToggles() {
    ['cadastre', 'labels', 'boundary'].forEach((n) => { const L = svg.querySelector('.layer[data-name="' + n + '"]'); if (L) L.dataset.hidden = String(!layerOn(n)); });
    if (geo.map) syncGeoLayers();
  }
  document.querySelectorAll('.seg button[data-layer]').forEach((b) => b.addEventListener('click', () => {
    b.setAttribute('aria-pressed', String(b.getAttribute('aria-pressed') !== 'true'));
    syncLayerToggles();
  }));
  // 도면 / 지도 보기 바꾸기
  document.querySelectorAll('#viewSeg button').forEach((b) => b.addEventListener('click', () => { if (!b.disabled) { state.view = b.dataset.view; applyView(); } }));
  function mapEpsg() {
    if (state.mapEpsg) return state.mapEpsg;
    if (state.epsg) return state.epsg;
    let last = null; try { last = Number(localStorage.getItem('fx.lastEpsg')) || null; } catch (e) { /* 무시 */ }
    return last || 5174;
  }
  // 도면 보기에서 배경지도 칸을 누르면 먼저 지도로 넘어간다 (지도를 처음 열 때 배경지도 목록이 채워짐)
  $('#baseWrap').addEventListener('pointerdown', (e) => {
    if (state.view === 'map' || $('#crsSeg').hidden) return;
    e.preventDefault(); state.view = 'map'; applyView(); setTimeout(() => $('#baseSel').focus(), 50);
  });
  document.querySelectorAll('#crsSeg button').forEach((b) => b.addEventListener('click', () => {
    state.mapEpsg = Number(b.dataset.epsg); state.geoFitFor = null; state.view = 'map';
    if (state.epsg && state.epsg !== state.mapEpsg) toast('점검에서 정한 좌표계는 EPSG:' + state.epsg + ' 입니다. 지도에만 ' + state.mapEpsg + ' 로 얹어 봅니다.');
    applyView();
  }));
  function applyView() {
    show($('#sheet'), false);  // 배치 그림을 보던 중이면 닫음 (도면·지도 단추가 먹통이던 것)
    const canMap = !!(state.preview && state.preview.rings && (state.preview.rings.length || (state.preview.lines || []).length));
    const mb = document.querySelector('#viewSeg button[data-view="map"]');
    mb.disabled = !canMap;
    // 경계를 아직 안 골랐으면 잠시 도면을 보여 주되, 고르면 바로 지도로 (기본 보기 = 지도)
    const onMap = canMap && state.view === 'map';
    document.querySelectorAll('#viewSeg button').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.view === (onMap ? 'map' : 'drawing'))));
    // 경계를 고르면 도면 보기에서도 좌표계·배경지도 고르기를 늘 보여 준다 (누르면 지도로 넘어감)
    $('#baseWrap').hidden = !canMap; $('#crsSeg').hidden = !canMap; document.querySelector('.sheet-wrap').dataset.view = onMap ? 'map' : 'drawing';
    const ep = mapEpsg();
    document.querySelectorAll('#crsSeg button').forEach((x) => { x.setAttribute('aria-pressed', String(Number(x.dataset.epsg) === ep)); x.textContent = x.dataset.epsg + (state.epsg && Number(x.dataset.epsg) === state.epsg ? ' ✓' : ''); });
    if (!state.preview || !(state.preview.rings.length || (state.preview.lines || []).length)) return;
    show(svg, !onMap); show($('#coord'), !onMap);
    if (onMap) showGeo(); else { show($('#map'), false); applyVB(); }
  }

  // ---------- 3~6. 점검 ----------
  async function runCheck(epsg) {
    const name = $('#pname').value.trim();
    if (!name) { $('#pname').focus(); toast('사업명을 먼저 입력하세요. GPX 파일 이름이 됩니다.'); return; }
    if (!state.sel.boundary.length) { toast('경계 레이어를 고르세요.'); return; }
    const btn = $('#runBtn'); if (btn) { btn.disabled = true; btn.textContent = '점검 중'; }
    try {
      const rep = await api('/api/jobs/' + state.id + '/run', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project: name, boundary: state.sel.boundary, cadastre: state.sel.cadastre, jibun_text: state.sel.jibun_text, design: state.sel.design, epsg: epsg || null, waypoints: state.waypoints, design_id: state.design ? state.design.id : null }) });
      state.report = rep;
      if (state.batch && state.batchIdx != null) { const row = state.batch[state.batchIdx]; row.report = rep; row.name = name; row.sel = JSON.parse(JSON.stringify(state.sel)); }
      renderReport(rep);
    } catch (e) { toast(e.message); if (btn) { btn.disabled = false; btn.textContent = '점검 실행'; } }
  }

  function renderReport(rep) {
    const ok = rep['원도면 대조 통과'];
    setStep('dxf', ok ? 'done' : 'check', ok ? '원도면과 일치' : '불일치 항목 있음');
    const crs = rep['좌표계'] || {};
    setStep('crs', crs['확정'] ? 'done' : 'check', crs['확정'] ? 'EPSG:' + crs.epsg : '확인 필요');
    const rows = (rep['지번표'] || {})['브이월드'] || (rep['지번표'] || {})['도면'] || [];
    const nbad = rows.filter((r) => ['위치 불일치', '지번 외 침범', '지번 문자 없음', '걸침 확인 필요'].includes(r['판정'])).length;
    setStep('jibun', rows.length ? (nbad ? 'check' : 'done') : 'todo', rows.length ? (nbad ? nbad + '곳 확인 필요' : '모두 위치 일치') : '대조 레이어 없음');
    setStep('gpx', rep.GPX ? 'done' : 'todo', rep.GPX ? rep.GPX : '좌표계 확인 후 저장');
    current(rep.GPX ? 'gpx' : 'crs');

    const b = rep['경계'] || {};
    let h = '<section class="sec"><div class="sec-head"><h3>사업대상지</h3></div><p class="also">구역 ' + b['구역 수'] + '개, 사업면적 <b class="num">' + esc(b['사업면적']) + '</b></p>' +
      '<button class="ghost" type="button" id="backPick">경계 다시 고르기</button></section>';

    h += '<section class="sec"><div class="sec-head"><h3>원도면 대조</h3><span class="verdict ' + (ok ? 'pass">✓ 일치' : 'check">! 확인') + '</span></div><ul class="checks">' +
      (rep['원도면 대조'] || []).map((c) => '<li><span>' + esc(c.name) + '</span><span class="' + (c.ok ? 'ok">통과' : 'bad">불일치') + '</span><span class="d">' + esc(c.detail) + '</span></li>').join('') + '</ul></section>';

    const cands = crs['후보'] || [];
    h += '<section class="sec"><div class="sec-head"><h3>좌표계</h3><span class="verdict ' + (crs['확정'] ? 'pass">✓ EPSG:' + crs.epsg : 'check">! 골라 주세요') + '</span></div>' +
      '<div class="crs">' + cands.map((c) => '<button type="button" data-epsg="' + c.epsg + '" data-win="' + (crs.epsg === c.epsg) + '"><b>' + c.epsg + '</b>' + esc(c['이름']) +
      '<small class="num">' + c.lat.toFixed(4) + ', ' + c.lon.toFixed(4) + '</small></button>').join('') + '</div>' +
      '<p class="why">' + (crs['확정'] ? '' : '판정 불확실') + '</p>' +
      '<button class="ghost" type="button" id="showMap">지도에서 두 후보 위치 보기</button></section>';

    const tbl = (list) => '<table class="jibun"><thead><tr><th>지번</th><th>사업면적</th><th>판정</th></tr></thead><tbody>' +
      list.map((r) => { const bad = ['위치 불일치', '지번 외 침범', '지번 문자 없음', '걸침 확인 필요'].includes(r['판정']);
        return '<tr><td>' + esc(r['지번']) + '</td><td class="num" title="' + r['사업면적㎡'] + '㎡">' + esc(r['사업면적']) + '</td><td class="' + (bad ? 'chk">! ' : 'okc">✓ ') + esc(r['판정']) + '</td></tr>'; }).join('') + '</tbody></table>';
    const jt = rep['지번표'] || {};
    if (jt['브이월드'] || jt['도면']) {
      h += '<section class="sec"><div class="sec-head"><h3>지번 위치 대조</h3><span class="verdict ' + (nbad ? 'check">! ' + nbad + '곳 확인' : 'pass">✓ 일치') + '</span></div>';
      if (jt['브이월드']) h += '<p class="also">브이월드 실제 지적 기준</p>' + tbl(jt['브이월드']);
      if (jt['도면']) h += '<p class="also">도면 속 지적 기준' + (jt['생략'] ? ', 1㎡ 미만 접촉 ' + jt['생략'] + '곳 생략' : '') + '</p>' + tbl(jt['도면']);
      h += '</section>';
    }

    if ((rep['설계서 필지 대조'] || []).length) {
      h += '<section class="sec"><div class="sec-head"><h3>설계서 필지 대조</h3></div><table class="jibun"><thead><tr><th>지번</th><th>설계 / 경계</th><th>판정</th></tr></thead><tbody>' +
        (rep['설계서 필지표'] ? '<tr><td colspan="3" class="state">' + esc(rep['설계서 필지표']) + '</td></tr>' : '') + rep['설계서 필지 대조'].map((c) => '<tr><td>' + esc(c['지번']) + '</td><td class="num">' + esc(c['설계 사업면적']) + ' / ' + esc(c['경계 겹침']) + '</td><td class="' + (c['판정'] === '일치' ? 'okc">✓ ' : 'chk">! ') + esc(c['판정']) + '</td></tr>').join('') + '</tbody></table></section>';
    }
    if ((rep['경고'] || []).length) h += '<section class="sec"><div class="sec-head"><h3>확인 필요</h3></div><ul class="warns">' + rep['경고'].map((w) => '<li>' + esc(w) + '</li>').join('') + '</ul></section>';

    h += '<section class="sec"><div class="sec-head"><h3>GPX 받기</h3></div>';
    if (rep.GPX) {
      const base = '/api/jobs/' + state.id + '/file/';
      h += '<div class="file">파일명<span class="num">' + esc(rep.GPX) + '</span>트랙 ' + (rep['GPX 트랙'] || b['구역 수']) + '개, WGS84</div>' +
        '<a class="primary" href="' + base + encodeURIComponent(rep.GPX) + '" download>GPX 저장</a>' +
        '<div class="links"><a href="' + base + encodeURIComponent(rep.DXF) + '" download>경계 DXF 2007 저장</a>' +
        (rep['보고서'] ? '<a href="' + base + encodeURIComponent(rep['보고서']) + '" target="_blank" rel="noopener">점검 보고서 열기 (인쇄, PDF 저장)</a>' : '') +
        '<a href="/api/jobs/' + state.id + '/zip" download="' + esc(rep.GPX.replace(/\.gpx$/i, '')) + '">GPX, DXF, 점검 보고서 한꺼번에 저장 (zip)</a></div>' +
        (rep['웨이포인트'] != null ? '<p class="also">지번 웨이포인트 ' + rep['웨이포인트'] + '개 포함</p>' : '') +
        '<button class="ghost bz-save" type="button" id="bizSaveB">이 사업에 저장 (회사 NAS)</button>' +
        '<button class="ghost" type="button" id="rerun">다시 실행</button>';
    } else {
    }
    h += '</section>';
    panel.innerHTML = h;
    panel.scrollTop = 0;
    addBackToBatch();
    $('#backPick').addEventListener('click', () => { renderPick(); refreshPreview(); current('pick'); });
    panel.querySelectorAll('.crs button').forEach((bt) => bt.addEventListener('click', () => runCheck(Number(bt.dataset.epsg))));
    $('#showMap').addEventListener('click', () => showMap(cands, crs.epsg));
    const rr = $('#rerun'); if (rr) rr.addEventListener('click', () => runCheck(crs.epsg));
    const bzb = $('#bizSaveB'); if (bzb) bzb.addEventListener('click', () => window.FXBiz && window.FXBiz.saveTo({ name: rep['사업명'] || ($('#pname') || {}).value || '', source: 'boundary', id: state.id, what: 'GPX·DXF·점검 보고서와 원본 도면(현장관리 › 도면에서 폰에 보낼 때 씀)' }));
    state.epsg = crs['확정'] ? crs.epsg : null;
    if (state.epsg) { state.mapEpsg = null; try { localStorage.setItem('fx.lastEpsg', String(state.epsg)); } catch (e) { /* 무시 */ } }
    if (!crs['확정']) showMap(cands, null);
    else if (state.preview) { state.view = 'map'; VB.keep = true; draw(state.preview); }
  }

  // ---------- 화면 이동 (홈 / 사업분석 / 경계추출 / 준공사진 / 입찰정보) ----------
  const VIEWS = ['home', 'biz', 'analysis', 'boundary', 'photos', 'bids', 'parcels', 'site'];
  function route() {
    const m = (location.hash.match(/^#\/(\w+)/) || [])[1];
    const v = VIEWS.includes(m) ? m : 'home';
    VIEWS.forEach((x) => show($('#view-' + x), x === v));
    document.querySelectorAll('.modnav a').forEach((a) => { if (a.dataset.mod === v) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    document.title = ({ home: '산림사업 통합 프로그램', biz: '사업', analysis: '사업분석', boundary: '경계추출', photos: '준공사진', bids: '입찰정보', parcels: '필지정보통합조회', site: '현장관리' })[v] + (v === 'home' ? '' : ' - 산림사업 통합');
    if (v === 'analysis') openAnalysis();
    if (v === 'biz' && window.FXBiz) window.FXBiz.open();
    if (v === 'photos' && window.FXPhotos) window.FXPhotos.open();
    if (v === 'bids' && window.FXBids) window.FXBids.open();
    if (v === 'parcels' && window.FXParcels) window.FXParcels.open();
    if (window.FXSite) { if (v === 'site') window.FXSite.open(); else window.FXSite.stop(); }
  }
  window.addEventListener('hashchange', route);

  // ---------- 사업분석 (설계서 엑셀) ----------
  const KIND = { material: '재료비', labor: '노무비', expense: '경비', overhead: '일반관리비', profit: '이윤' };
  const KINDS = Object.keys(KIND);
  const won = (n) => (n == null ? '-' : Math.round(n).toLocaleString('ko-KR'));
  const haTxt = (m2) => (m2 == null ? '-' : (Math.floor(m2 / 100) / 100).toFixed(2) + 'ha');
  Object.assign(state, { design: null, extras: null, use: {}, award: { amount: null, rate: null, info: null }, presets: null, preset: null, atab: 'cost', ctab: 'cost', bill: null, billSheet: null, billRaw: false });
  const designInput = $('#designInput');
  const acontent = $('#acontent');
  const apanel = $('#apanel');
  $('#aOpen').addEventListener('click', () => designInput.click());
  designInput.addEventListener('change', () => { if (designInput.files.length) uploadDesign([...designInput.files]); });
  document.querySelectorAll('#atabs .tab').forEach((b) => b.addEventListener('click', () => { state.atab = b.dataset.tab; renderAnalysisAll(); }));

  async function loadPresets(force) {
    if (state.presets && !force) return;
    const r = await api('/api/presets');
    state.presets = r; state.fallback = r.fallback;
    if (!state.preset) { state.preset = r.default; state.use = Object.assign({}, r.fallback, presetUse(r.default)); }
  }
  // 설계서별로 낙찰금액·투입률·고른 내역서를 기억한다 (같은 설계서를 다시 열면 그대로)
  function designKey() { const d = state.design; return d ? 'fx.d.' + (d.book.project || '') + '|' + d.file : null; }
  function saveDesignState() {
    const k = designKey(); if (!k || state.restoring) return;
    const a = state.award;
    try { localStorage.setItem(k, JSON.stringify({ award: { amount: a.amount, rate: a.rate, info: a.info, bidNo: a.bidNo }, use: state.use, preset: state.preset, billSheet: state.billSheet, ctab: state.ctab, billRaw: state.billRaw, t: Date.now() })); } catch (e) { /* 무시 */ }
  }
  function restoreDesignState() {
    let v = null; try { v = JSON.parse(localStorage.getItem(designKey()) || 'null'); } catch (e) { /* 무시 */ }
    state.award = { amount: null, rate: null, info: null };  // 다른 설계서의 낙찰금액이 따라오지 않게
    state.nameCands = null; state.nameSearchFor = null; state.panelOpen = false;
    if (!v) { if (state.presets) { state.preset = state.presets.default; state.use = Object.assign({}, state.fallback, presetUse(state.preset)); } return; }
    state.award = Object.assign({ amount: null, rate: null, info: null }, v.award || {});
    if (v.use) state.use = v.use;
    if (v.preset) state.preset = v.preset;
    state.billSheet = v.billSheet || null; state.ctab = v.ctab || 'cost'; state.billRaw = !!v.billRaw;
    if (state.award.amount || state.award.rate) state.nameSearchFor = state.design.id;  // 저장된 낙찰값이 있으면 이름 검색은 버튼으로만
  }
  function presetUse(name) { const p = state.presets || {}; return (p.builtin || {})[name] || (p.user || {})[name] || {}; }
  // 설계서 읽기: 파일을 올리면 뒤에서 읽고, 파일마다 진행 상황을 보여 준다.
  let designSeq = 0;
  const FST = { waiting: '기다리는 중', reading: '읽는 중', done: '읽음', failed: '못 읽음' };
  function designProgress(files, step, sec) {
    if ($('#view-analysis').hidden) return;
    acontent.innerHTML = '<h3>설계서를 읽는 중</h3><p class="also" role="status" aria-live="polite">' + esc(step || '') + (sec ? ' · ' + sec + '초' : '') + '</p>' +
      '<ul class="file-prog">' + files.map((f) => '<li data-st="' + f.status + '"><span class="dot" aria-hidden="true"></span><b>' + esc(f.name) + '</b><span class="state">' + FST[f.status] + (f.info ? ' · ' + esc(f.info) : '') + '</span></li>').join('') + '</ul>';
  }
  async function uploadDesign(fs) {
    if (state.designBusy) { toast('앞의 설계서를 아직 읽고 있습니다. 끝나면 다시 넣어 주세요.'); designInput.value = ''; return; }
    const bad = fs.filter((f) => !/\.(xlsx|xlsm|xls)$/i.test(f.name));
    if (bad.length) { toast('엑셀 파일만 넣을 수 있습니다: ' + bad.map((f) => f.name).join(', ')); designInput.value = ''; return; }
    const seq = ++designSeq; state.designBusy = true;
    designInput.value = '';
    $('#aFile').textContent = '설계서 ' + fs.length + '개를 올리는 중';
    designProgress(fs.map((f) => ({ name: f.name, status: 'waiting' })), '파일을 올리는 중');
    try {
      const fd = new FormData(); fs.forEach((f) => fd.append('files', f));
      const start = await api('/api/design', { method: 'POST', body: fd });
      let j;
      for (;;) {
        j = await api('/api/design/job/' + start.job);
        if (seq !== designSeq) return;
        $('#aFile').textContent = '설계서를 읽는 중: ' + j.files.filter((f) => f.status === 'done' || f.status === 'failed').length + ' / ' + j.files.length;
        designProgress(j.files, j.step, j.elapsed);
        if (j.state === 'done' || j.state === 'failed') break;
        await new Promise((r) => setTimeout(r, 600));
      }
      if (j.state === 'failed') throw new Error(j.error);
      const r = j.design;
      state.design = r; state.extras = null; state.bill = null; state.billSheet = null; state.billLoading = null;
      await loadPresets();
      restoreDesignState();
      if ($('#pname') && !$('#pname').value.trim() && r.book.project) { $('#pname').value = r.book.project; state.autoName = false; }
      const failed = j.files.filter((f) => f.status === 'failed');
      toast('설계서를 읽었습니다: 원가 항목 ' + r.book.cost.length + '개, 필지 ' + r.book.parcels.length + '개' + (failed.length ? ' (못 읽은 파일 ' + failed.length + '개: 설계서 칸을 보세요)' : ''));
      if (!$('#view-analysis').hidden) renderAnalysisAll(); else if (state.info && !state.report) renderPick();
      loadExtras();
    } catch (e) {
      toast(e.message); $('#aFile').textContent = '설계서를 읽지 못했습니다';
      if (!$('#view-analysis').hidden) acontent.innerHTML = '<p class="also bad">' + esc(e.message) + '</p>';
    } finally { if (seq === designSeq) state.designBusy = false; }
  }
  async function loadExtras() {
    if (!state.design || state.extras) return;
    try { state.extras = await api('/api/design/' + state.design.id + '/extras'); if (!$('#view-analysis').hidden) renderAnalysisAll(); }
    catch (e) { state.extras = { error: e.message }; }
  }
  async function openAnalysis() {
    try { await loadPresets(); } catch (e) { toast(e.message); }
    renderAnalysisAll();
  }
  function ratio() {
    const b = state.design && state.design.book;
    if (state.award.amount && b && b.contract) return state.award.amount / b.contract;
    if (state.award.rate) return state.award.rate > 1.5 ? state.award.rate / 100 : state.award.rate;
    return 1;
  }
  function pctFor(l) { const u = state.use; return Number(u[l.label] != null ? u[l.label] : (u[l.kind] != null ? u[l.kind] : (state.fallback || {})[l.kind] ?? 100)); }
  // 항목별 낙찰 적용 금액 — 서버 cost.applied_amounts 와 똑같은 계산 (착수계 방식, tests/test_cost_parity.py 가 확인)
  // 직접비만 비율 k 로 줄이고 간접비·보험료·일반관리비·이윤은 설계서 요율로 다시 계산 (원 미만 버림).
  // 국민건강·국민연금·노인장기요양보험료, 산업안전보건관리비는 원설계금액 그대로. 끝수는 이윤으로 맞춘다.
  const COST_FIXED = ['건강보험', '국민연금', '노인장기요양', '산업안전보건관리비', '안전관리비'];
  const COST_RATE = [['간접재료', 'dm'], ['간접노무', 'dl'], ['산업재해', 'L'], ['산재', 'L'], ['고용보험', 'L'], ['석면', 'L'], ['임금채권', 'L'],
    ['퇴직공제', 'dl'], ['기타경비', 'ML'], ['기타법정', 'ML'], ['환경보전', 'D|ML'], ['보증서', 'D|dE|ML'], ['보증수수료', 'D|dE|ML']];
  const sig3 = (x) => (x <= 0 ? 0 : Number(x.toPrecision(3)));
  function costRole(l) {
    if (l.kind === 'overhead') return ['rate', 'MLE'];
    if (l.kind === 'profit') return ['rate', 'LEO'];
    if (COST_FIXED.some((w) => l.label.includes(w))) return ['fixed', null];
    const r = COST_RATE.find(([w]) => l.label.includes(w));
    return r ? ['rate', r[1]] : ['direct', null];
  }
  function costBase(items, roles, amt, base) {
    const t = (k) => items.reduce((a, l, i) => a + (l.kind === k ? amt[i] : 0), 0);
    const d = (k) => items.reduce((a, l, i) => a + (l.kind === k && roles[i][0] === 'direct' ? amt[i] : 0), 0);
    return { dm: () => d('material'), dl: () => d('labor'), dE: () => d('expense'), D: () => t('material') + d('labor') + d('expense'),
      L: () => t('labor'), ML: () => t('material') + t('labor'),
      MLE: () => t('material') + t('labor') + t('expense'), LEO: () => t('labor') + t('expense') + t('overhead') }[base]();
  }
  function costRecalc(items, roles, rates, direct) {
    const amt = items.map((l, i) => (roles[i][0] === 'direct' ? Math.floor(direct[i]) : roles[i][0] === 'fixed' ? l.amount : 0));
    for (const stage of [['material', 'labor'], ['expense'], ['overhead'], ['profit']]) {
      items.forEach((l, i) => {
        if (!stage.includes(l.kind) || roles[i][0] !== 'rate') return;
        amt[i] = Math.floor(costBase(items, roles, amt, roles[i][1]) * rates[i] + 1e-6);
      });
    }
    return { amt, sup: amt.reduce((a, x) => a + x, 0) };
  }
  function costPlan(items) {
    const r0 = items.map(costRole); const alts = r0.map(([, b]) => (b || '').split('|').slice(1));
    const roles = r0.map(([r, b]) => [r, b ? b.split('|')[0] : b]); const rates = items.map(() => 0); const d = items.map((l) => l.amount);
    for (let n = 0; n <= items.length * 4; n++) {
      roles.forEach(([role, base], i) => {
        if (role !== 'rate') return;
        const b = costBase(items, roles, d, base);
        if (b <= 0 || !items[i].amount) { roles[i] = items[i].amount ? ['direct', null] : ['rate', base]; rates[i] = 0; }
        else rates[i] = sig3(items[i].amount / b);
      });
      const { amt } = costRecalc(items, roles, rates, d);
      const bad = roles.map((r, i) => (r[0] === 'rate' && Math.abs(amt[i] - items[i].amount) > 1 ? i : -1)).filter((i) => i >= 0);
      if (!bad.length) break;
      bad.forEach((i) => { if (alts[i].length) roles[i] = ['rate', alts[i].shift()]; else { roles[i] = ['direct', null]; rates[i] = 0; } });
    }
    return { roles, rates };
  }
  function appliedAmounts(items, r) {
    const b = state.design.book; let target = state.award.amount && b.contract ? Number(state.award.amount) : 0;
    if (!items.length) return { amts: [], vat: 0, k: r, warn: '' };
    // 낙찰률만 알면 낙찰금액 = 설계 도급액 × 낙찰률 로 보고 같은 방식으로
    if (!target && r !== 1 && b.contract) target = Math.floor(b.contract * r);
    const dsum = items.reduce((a, l) => a + l.amount, 0);
    const vr = dsum && b.vat ? sig3(b.vat / dsum) : 0;
    const { roles, rates } = costPlan(items);
    const run = (k) => { const { amt, sup } = costRecalc(items, roles, rates, items.map((l) => l.amount * k)); return { amt, sup, vat: Math.floor(sup * vr + 1e-6) }; };
    if (target) {
      const tot = (x) => x.sup + x.vat;
      const warn = tot(run(0)) > target ? '낙찰금액이 고정 항목(산업안전보건관리비 등)만으로도 모자랄 만큼 작습니다. 낙찰금액을 확인하세요.'
        : tot(run(2)) < target ? '낙찰금액이 설계 도급액의 2배가 넘습니다. 낙찰금액을 확인하세요.' : '';
      let lo = 0, hi = 2;
      for (let n = 0; n < 60; n++) { const mid = (lo + hi) / 2; const x = run(mid); if (x.sup + x.vat <= target) lo = mid; else hi = mid; }
      const { amt, sup, vat } = run(lo);
      let want = null;
      for (let d = 0; d <= 15 && want == null; d++) {
        for (const x of d ? [sup - d, sup + d] : [sup]) {
          if (x >= sup - 5 && x < sup + 15 && x + Math.floor(x * vr + 1e-6) === target) { want = x; break; }
        }
      }
      if (want == null) want = target - vat;
      let pi = items.findIndex((l) => l.kind === 'profit');
      if (pi < 0) pi = items.reduce((m, l, j) => (l.amount > items[m].amount ? j : m), 0);
      amt[pi] += want - sup;
      return { amts: amt, vat: target - want, k: lo, warn };
    }
    return { amts: items.map((l) => l.amount), vat: b.vat || 0, k: 1, warn: '' };
  }
  function calc() {
    const r = ratio(); const rows = []; let supply = 0, spend = 0, design = 0;
    const items = state.design.book.cost.filter((l) => KINDS.includes(l.kind));
    const { amts, vat, k, warn } = appliedAmounts(items, r);
    items.forEach((l, i) => {
      const applied = amts[i]; const pct = pctFor(l); const sp = Math.floor(applied * pct / 100);
      rows.push({ label: l.label, kind: l.kind, blank: !!l.blank, design: l.amount, applied, pct, spend: sp, remain: applied - sp, own: state.use[l.label] != null });
      supply += applied; spend += sp; design += l.amount;
    });
    return { r, k, warn, rows, supply, spend, design, vat, profit: supply - spend, margin: supply ? (supply - spend) / supply * 100 : 0 };
  }

  function renderAnalysisAll() {
    document.querySelectorAll('#atabs .tab').forEach((b) => { if (b.dataset.tab === state.atab) b.setAttribute('aria-current', 'step'); else b.removeAttribute('aria-current'); });
    const b = state.design && state.design.book;
    $('#aFile').textContent = state.design ? (b.project || state.design.file) + '  (' + state.design.file + ')' : '설계서를 열어 주세요';
    if (!state.design) { renderDesignDrop(); apanel.innerHTML = '<section class="sec"><div class="sec-head"><h3>사업분석</h3></div><button class="primary" type="button" id="pickDesign">설계서 열기</button></section>'; $('#pickDesign').addEventListener('click', () => designInput.click()); return; }
    syncWide();
    if (state.atab === 'cost') { if (state.ctab === 'bill') renderBill(); else renderCost(); renderCostPanel(); return; }
    apanel.innerHTML = '<section class="sec"><div class="sec-head"><h3>설계서</h3></div><p class="facts"><b>' + esc(b.project || '') + '</b></p><p class="facts">' + esc(state.design.file) + '</p>' +
      (b.notes || []).map((n) => '<p class="also">' + esc(n.replace(/^[^:]*:'?/, (m) => m)) + '</p>').join('') + '</section>';
    if (state.atab === 'parcels') { renderParcels(); return; }
    if (!state.extras) { acontent.innerHTML = '<p class="also">읽는 중</p>'; loadExtras(); return; }
    if (state.extras.error) { acontent.innerHTML = '<p class="also bad">' + esc(state.extras.error) + '</p>'; return; }
    ({ works: renderWorks, equip: renderEquip, photos: renderPhotos, notes: renderNotes })[state.atab]();
  }
  function renderDesignDrop() {
    acontent.innerHTML = '<div class="drop" style="position:static;min-height:360px" id="designDrop" tabindex="0" role="button"><strong>설계서(엑셀)를 여기에 끌어다 놓으세요</strong><span>.xlsx / .xls, 파일이 나뉘어 있으면 함께 놓으세요</span></div>';
    const d = $('#designDrop');
    d.addEventListener('click', () => designInput.click());
    d.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); designInput.click(); } });
    ['dragenter', 'dragover'].forEach((ev) => d.addEventListener(ev, (e) => { e.preventDefault(); d.dataset.over = 'true'; }));
    d.addEventListener('dragleave', () => { d.dataset.over = 'false'; });
    d.addEventListener('drop', (e) => { e.preventDefault(); if (e.dataTransfer.files.length) uploadDesign([...e.dataTransfer.files]); });
  }

  // --- 원가·수익률 ---
  // 원가표: 처음 한 번 그리고, 투입률을 적는 동안에는 숫자 칸만 바꾼다 (입력 칸을 다시 그리면 글자가 날아감)
  // 원가계산서 / 설계내역서 두 탭
  // 설계내역서는 표가 넓어서 오른쪽 설정 칸을 접어 둔다 (버튼으로 다시 펼침)
  function syncWide() {
    const wide = state.atab === 'cost' && state.ctab === 'bill' && !state.panelOpen;
    const bench = document.querySelector('#view-analysis .bench'); if (bench) bench.classList.toggle('wide', wide);
    const t = $('#panelTog'); if (t) { t.textContent = wide ? '낙찰·투입률 설정 열기' : '설정 접기'; t.setAttribute('aria-expanded', String(!wide)); }
  }
  function costTabs() {
    const t = (id, name) => '<button class="mini" type="button" role="tab" data-ctab="' + id + '" aria-selected="' + (state.ctab === id) + '" aria-pressed="' + (state.ctab === id) + '">' + name + '</button>';
    return '<div class="ctabs"><div class="subtabs" role="tablist" aria-label="원가 보기">' + t('cost', '원가계산서') + t('bill', '설계내역서') + '</div>' +
      (state.ctab === 'bill' ? '<button class="ghost mini" type="button" id="panelTog"></button>' : '') + '</div>';
  }
  function bindCostTabs() {
    const pt = $('#panelTog'); if (pt) pt.addEventListener('click', () => { state.panelOpen = !state.panelOpen; syncWide(); });
    syncWide();
    acontent.querySelectorAll('[data-ctab]').forEach((bt) => bt.addEventListener('click', () => {
      if (state.ctab === bt.dataset.ctab) return;
      state.ctab = bt.dataset.ctab;
      if (state.ctab === 'bill') renderBill(); else renderCost();
      updateSummary();
    }));
  }
  function renderCost() {
    const c = calc(); const b = state.design.book;
    if (!c.rows.length) { acontent.innerHTML = costTabs() + '<p class="also">원가계산서 없음</p>'; bindCostTabs(); return; }
    const cell = (f, attr) => '<td class="num" ' + attr + ' data-f="' + f + '"></td>';
    let body = '';
    for (const k of KINDS) {
      const idx = c.rows.map((r, i) => (r.kind === k ? i : -1)).filter((i) => i >= 0);
      if (!idx.length) continue;
      idx.forEach((i) => {
        const r = c.rows[i];
        body += '<tr data-i="' + i + '"><td>' + KIND[k] + '</td><td>' + esc(r.label) + '</td>' + cell('design', 'data-i="' + i + '"') + cell('applied', 'data-i="' + i + '"') +
          '<td class="num"><input type="text" inputmode="decimal" autocomplete="off" data-use="' + esc(r.label) + '" data-i="' + i + '" aria-label="' + esc(r.label) + ' 투입률(%)"></td>' +
          cell('spend', 'data-i="' + i + '"') + cell('remain', 'data-i="' + i + '"') + '</tr>';
      });
      if (idx.length < 2) continue;
      body += '<tr class="sub"><td>' + KIND[k] + ' 계</td><td></td>' + ['design', 'applied'].map((f) => cell(f, 'data-sub="' + k + '"')).join('') + '<td></td>' + ['spend', 'remain'].map((f) => cell(f, 'data-sub="' + k + '"')).join('') + '</tr>';
    }
    body += '<tr class="total"><td>공급가액</td><td>총원가</td>' + cell('design', 'data-tot="1"') + cell('supply', 'data-tot="1"') + '<td></td>' + cell('spend', 'data-tot="1"') + cell('profit', 'data-tot="1"') + '</tr>' +
      '<tr><td>부가세</td><td>부가가치세</td><td class="num">' + won(b.vat) + '</td>' + cell('vat', 'data-tot="1"') + '<td></td><td></td><td></td></tr>' +
      '<tr class="total"><td>도급액</td><td></td><td class="num">' + won(b.contract) + '</td>' + cell('contract', 'data-tot="1"') + '<td></td><td></td><td></td></tr>' +
      (b.govt ? '<tr><td>관급자재대</td><td>제외</td><td class="num">' + won(b.govt) + '</td><td></td><td></td><td></td><td></td></tr>' : '');
    acontent.innerHTML = costTabs() + '<table class="btable atable"><thead><tr><th>구분</th><th>항목</th><th class="num">설계금액</th><th class="num">낙찰 적용</th><th class="num">투입률(%)</th><th class="num">예상 지출</th><th class="num">남는 금액</th></tr></thead><tbody>' + body + '</tbody></table>' +
      '';
    bindCostTabs();
    acontent.querySelectorAll('input[data-use]').forEach((el) => {
      el.addEventListener('focus', () => el.select());
      el.addEventListener('input', () => {
        const v = pctValue(el.value);
        if (v != null) state.use[el.dataset.use] = v;          // 다 지우고 새로 적는 중이면 값은 그대로 둔다
        refreshCost(); updateSummary();
      });
      el.addEventListener('change', () => {
        if (el.value.trim() === '') delete state.use[el.dataset.use];
        refreshCost(true); updateSummary();
      });
      el.addEventListener('keydown', (e) => { if (e.key === 'Enter') el.blur(); });
    });
    refreshCost(true);
  }
  // 설계내역서: 설계서의 내역서 시트를 원가계산서와 같은 직접비 적용 비율로 줄여 보여 준다 (원 미만 버림, 관급자재는 그대로)
  function loadBill() {
    const id = state.design.id;
    if (state.billLoading && state.billLoading.id === id) return state.billLoading.p;  // 이미 읽는 중이면 또 부르지 않음
    const p = (async () => {
      try { const r = await api('/api/design/' + id + '/bill'); if (state.design && state.design.id === id) state.bill = r; }
      catch (e) { if (state.design && state.design.id === id) state.bill = { error: '내역서를 읽지 못했습니다: ' + e.message, sheets: [] }; }
      finally { if (state.billLoading && state.billLoading.id === id) state.billLoading = null; }
      if (state.atab === 'cost' && state.ctab === 'bill' && !$('#view-analysis').hidden) renderBill();
    })();
    state.billLoading = { id, p };
    return p;
  }
  // 원가계산서 대조: 내역서 총계(설계 원본)와 원가계산서 직접비(직접재료비·직접노무비·기계경비 등)가 같은지
  function billCheck(sh) {
    const items = state.design.book.cost.filter((l) => KINDS.includes(l.kind));
    if (!items.length || !sh.totals) return '';
    const { roles } = costPlan(items);
    const direct = { material: 0, labor: 0, expense: 0 }; const lines = { material: [], labor: [], expense: [] };
    // 내역서에서 오는 것만: 직접비 중 요율·고정 항목(환경보전비·보증서 수수료·보험료 등)은 이름으로도 뺀다
    items.forEach((l, i) => { if (roles[i][0] === 'direct' && costRole(l)[0] === 'direct' && direct[l.kind] != null) { direct[l.kind] += l.amount; lines[l.kind].push(l); } });
    const names = { labor: '노무비', material: '재료비', expense: '경비' };
    const parts = Object.keys(names).filter((k) => sh.totals[k] != null && (sh.totals[k] || direct[k]));
    if (!parts.length) return '';
    const diff = (k) => Math.round(sh.totals[k] || 0) - Math.round(direct[k]);
    const open = parts.includes(state.billCheckOpen) ? state.billCheckOpen : null;
    const chips = parts.map((k) => {
      const d = diff(k); const no = Math.abs(d) > 1;
      return '<button type="button" class="chk ' + (no ? 'no' : 'ok') + '" data-chk="' + k + '" aria-expanded="' + (open === k) + '">' + names[k] +
        (no ? ' 차이 ' + (d > 0 ? '+' : '') + won(d) + '원' : ' 일치') + '</button>';
    });
    let detail = '';
    if (open) {
      const k = open; const d = diff(k);
      // 다른 내역서 시트에 같은 종류 금액이 있으면 함께 (차이와 같은 시트는 표시)
      const others = state.bill.sheets.filter((x) => x !== sh && x.totals && x.totals[k]);
      const sumOthers = others.reduce((a, x) => a + Math.round(x.totals[k]), 0);
      const row = (a, b, cls) => '<tr' + (cls ? ' class="' + cls + '"' : '') + '><td>' + a + '</td><td class="num">' + b + '</td></tr>';
      detail = '<div class="chkdetail"><table><tbody>' +
        row('<b>원가계산서 ' + names[k] + ' (직접비)</b>', '<b>' + won(direct[k]) + '원</b>') +
        lines[k].map((l) => row('　' + esc(l.label), won(l.amount) + '원')).join('') +
        row('<b>내역서 "' + esc(sh.sheet.split(':').pop()) + '" ' + names[k] + '</b>', '<b>' + won(sh.totals[k]) + '원</b>') +
        row('<b>차이</b> (내역서 − 원가계산서)', '<b>' + (d > 0 ? '+' : '') + won(d) + '원</b>', Math.abs(d) > 1 ? 'bad' : 'good') +
        (others.length && Math.abs(d) > 1 ? row('<b>다른 내역서 시트의 ' + names[k] + '</b>', '') +
          others.map((x) => row('　' + esc(x.sheet.split(':').pop()) + (Math.abs(Math.round(x.totals[k]) - Math.abs(d)) <= 1 ? ' <span class="chk ok">차이와 같음</span>' : ''), won(x.totals[k]) + '원')).join('') +
          (others.length > 1 && Math.abs(sumOthers - Math.abs(d)) <= 1 ? row('　다른 시트 합계 <span class="chk ok">차이와 같음</span>', won(sumOthers) + '원') : '') : '') +
        '</tbody></table>' +
        (k === 'expense' ? '<p class="also">보험료·기타경비·환경보전비·지급보증서 수수료처럼 원가계산서에서 요율로 계산하는 경비는 내역서에 없어서 대조에서 뺍니다.</p>' : '') + '</div>';
    }
    return '<div class="billcheck"><b>원가계산서 대조</b>' + chips.join('') + '</div>' + detail;
  }
  // 내역서 노무비 투입률 = 원가계산서 직접노무비 투입률 (한쪽에서 바꾸면 다른 쪽도 같은 값)
  function laborLine() { const ls = state.design.book.cost.filter((l) => l.kind === 'labor'); return ls.find((l) => l.label.includes('직접')) || ls[0] || null; }
  function billLaborPct() { const l = laborLine(); return l ? pctFor(l) : Number(state.use.labor ?? (state.fallback || {}).labor ?? 100); }
  function setBillLaborPct(v) { const l = laborLine(); state.use[l ? l.label : 'labor'] = v; }
  function renderBill() {
    if (!state.bill) { acontent.innerHTML = costTabs() + '<p class="also">읽는 중</p>'; bindCostTabs(); loadBill(); return; }
    const B = state.bill;
    if (B.error || !B.sheets.length) {
      acontent.innerHTML = costTabs() + '<p class="also' + (B.error ? ' bad' : '') + '">' + esc(B.error || '내역서 없음') + '</p>';
      if (B.error) acontent.insertAdjacentHTML('beforeend', '<button class="ghost" type="button" id="billRetry">다시 읽기</button>');
      const rt = $('#billRetry'); if (rt) rt.addEventListener('click', () => { state.bill = null; renderBill(); });
      bindCostTabs(); return;
    }
    const sh = B.sheets.find((x) => x.sheet === state.billSheet) || B.sheets[0];
    const raw = state.billRaw; const k = calc().k || 1;  // 원가계산서가 없으면 낙찰률 그대로
    const ap = (v, govt) => (v == null ? null : (raw || govt ? v : Math.floor(v * k)));
    const fmt = (v) => (v == null ? '' : (Number.isInteger(v) ? v : Math.round(v)).toLocaleString('ko-KR'));
    // 단가가 한 줄도 없는 묶음은 금액 칸만
    const groups = sh.groups.map((g) => Object.assign({}, g, { unit: g.unit && sh.rows.some((r) => r.money && r.money[g.key] && r.money[g.key].unit != null) }));
    const hasLab = groups.some((g) => g.key === 'labor');
    const lp = billLaborPct();
    // 왼쪽 칸 중 모든 줄이 비었거나 0인 칸은 숨긴다 (작업로연장 0 등). 첫 칸은 늘 둔다
    const keep = sh.left.map((_, i) => i === 0 || sh.rows.some((r) => { const t = (r.texts[i] || '').trim(); return t !== '' && !/^0(\.0+)?$/.test(t); }));
    const left = sh.left.filter((_, i) => keep[i]);
    const textsOf = (r) => r.texts.filter((_, i) => keep[i]);
    // 머리: 왼쪽 글자 칸 / 돈 묶음마다 (단가)·금액, 노무비는 투입 단가·투입 금액까지
    let head1 = left.map((n, i) => '<th rowspan="2" class="lc' + (i === 0 ? ' first' : '') + '">' + esc(n) + '</th>').join(''); let head2 = '';
    let ncol = left.length;
    groups.forEach((g) => {
      const lab = g.key === 'labor';
      const cols = [];
      if (g.unit) cols.push(['단가', '']);
      cols.push(['금액', '']);
      if (lab) { if (g.unit) cols.push(['투입 단가', 'spend']); cols.push(['투입 금액', 'spend']); }
      ncol += cols.length;
      head1 += '<th colspan="' + cols.length + '" class="grp g-' + g.key + '">' + esc(g.name) + (lab ? ' <span class="pct-tag" data-labtag>' + lp + '%</span>' : '') + '</th>';
      head2 += cols.map(([n, c], ci) => '<th class="num' + (ci === 0 ? ' gs' : '') + (c ? ' ' + c : '') + '">' + n + '</th>').join('');
    });
    if (sh.has_note) { head1 += '<th rowspan="2" class="note gs">비고</th>'; ncol++; }
    let body = '';
    sh.rows.forEach((r) => {
      const m = r.money || null;
      if (r.type === 'sec' && !m) { body += '<tr class="sec"><td colspan="' + ncol + '">' + esc(textsOf(r).filter(Boolean).join(' ')) + '</td></tr>'; return; }
      let tds = textsOf(r).map((t, i) => '<td class="lc' + (i === 0 ? ' first' : '') + (t && /^[\d.,]+$/.test(t) ? ' num' : '') + '">' + esc(t) + '</td>').join('');
      groups.forEach((g) => {
        const v = m ? m[g.key] || {} : {};
        const cells = [];
        if (g.unit) cells.push(['', fmt(ap(v.unit, r.govt))]);
        const a = ap(v.amount, r.govt);
        cells.push(['', fmt(a)]);
        if (g.key === 'labor') {
          const u = g.unit ? ap(v.unit, r.govt) : null;
          if (g.unit) cells.push([' spend" data-lab="' + (u == null ? '' : u), u == null ? '' : fmt(Math.floor(u * lp / 100))]);
          cells.push([' spend" data-lab="' + (a == null ? '' : a), a == null ? '' : fmt(Math.floor(a * lp / 100))]);
        }
        tds += cells.map(([c, t], ci) => '<td class="num' + (ci === 0 ? ' gs' : '') + c + '">' + t + '</td>').join('');
      });
      if (sh.has_note) tds += '<td class="note gs">' + esc(r.note || '') + '</td>';
      body += '<tr class="' + r.type + (r.govt ? ' govt' : '') + '">' + tds + '</tr>';
    });
    const awardSet = k !== 1;
    const labTot = ap(sh.totals && sh.totals.labor);
    const card = (label, val, sub, cls) => '<div class="kpi' + (cls ? ' ' + cls : '') + '"><span>' + label + '</span><b class="num"' + (cls === 'spend' ? ' id="kLabSpend"' : cls === 'remain' ? ' id="kLabRemain"' : '') + '>' + val + '</b>' + (sub || cls ? '<em' + (cls ? ' id="kLabSub' + cls + '"' : '') + '>' + sub + '</em>' : '') + '</div>';
    acontent.innerHTML = costTabs() +
      '<div class="billbar">' +
      (B.sheets.length > 1 ? '<label class="field">내역서 시트<select id="billSheet">' + B.sheets.map((x) => '<option value="' + esc(x.sheet) + '"' + (x === sh ? ' selected' : '') + '>' + esc(x.sheet.split(':').pop()) + ' (' + won(x.total) + '원)</option>').join('') + '</select></label>' : '<h3 class="billtitle">' + esc(sh.sheet.split(':').pop()) + '</h3>') +
      (hasLab ? '<label class="field labpct">노무비 투입률<span class="pctin"><input id="billLab" type="text" inputmode="decimal" autocomplete="off" value="' + lp + '"><i>%</i></span></label>' : '') +
      '<div class="subtabs" role="group" aria-label="금액 보기"><button class="mini" type="button" data-raw="0" aria-pressed="' + !raw + '">낙찰 적용</button><button class="mini" type="button" data-raw="1" aria-pressed="' + raw + '">설계 원본</button></div></div>' +
      '<div class="kpis billkpis">' +
      card('설계 금액', won(sh.total) + '원', '') +
      card(raw ? '설계 원본 보기' : '낙찰 적용 금액', won(ap(sh.total)) + '원', awardSet ? '직접비 적용 비율 ' + (k * 100).toFixed(4) + '%' : '낙찰 정보 없음') +
      (hasLab && labTot != null ? card('노무비', won(labTot) + '원', raw ? '설계 원본' : '낙찰 적용') + card('투입 노무비', '', '', 'spend') + card('남는 노무비', '', '', 'remain') : '') +
      '</div>' +
      billCheck(sh) +
      '<div class="tablewrap"><table class="btable bill"><thead><tr>' + head1 + '</tr><tr>' + head2 + '</tr></thead><tbody>' + body + '</tbody></table></div>' +
      '';
    bindCostTabs();
    saveDesignState();
    const sel = $('#billSheet'); if (sel) sel.addEventListener('change', () => { state.billSheet = sel.value; renderBill(); });
    acontent.querySelectorAll('[data-chk]').forEach((bt) => bt.addEventListener('click', () => { state.billCheckOpen = state.billCheckOpen === bt.dataset.chk ? null : bt.dataset.chk; renderBill(); }));
    acontent.querySelectorAll('[data-raw]').forEach((bt) => bt.addEventListener('click', () => { state.billRaw = bt.dataset.raw === '1'; renderBill(); }));
    const billLab = () => {  // 투입 칸·카드만 새 값으로 (적고 있는 칸은 그대로)
      const p = billLaborPct();
      acontent.querySelectorAll('td[data-lab]').forEach((td) => { td.textContent = td.dataset.lab === '' ? '' : fmt(Math.floor(Number(td.dataset.lab) * p / 100)); });
      acontent.querySelectorAll('[data-labtag]').forEach((x) => { x.textContent = p + '%'; });
      if (labTot != null && $('#kLabSpend')) {
        const sp = Math.floor(labTot * p / 100);
        $('#kLabSpend').textContent = won(sp) + '원'; $('#kLabSubspend').textContent = '노무비 × ' + p + '%';
        $('#kLabRemain').textContent = won(labTot - sp) + '원'; $('#kLabSubremain').textContent = '노무비의 ' + (100 - p).toFixed(1).replace(/\.0$/, '') + '%';
      }
    };
    billLab();
    const li = $('#billLab');
    if (li) {
      li.addEventListener('focus', () => li.select());
      li.addEventListener('input', () => { const v = pctValue(li.value); if (v != null) { setBillLaborPct(v); billLab(); updateSummary(); syncKindInputs(); } });
      li.addEventListener('change', () => { if (pctValue(li.value) == null) li.value = billLaborPct(); });
      li.addEventListener('keydown', (e) => { if (e.key === 'Enter') li.blur(); });
    }
  }
  // 내역서에서 노무비 투입률을 바꾸면 오른쪽 종류별 칸도 (직접노무비 항목이 없을 때) 같은 값으로
  function syncKindInputs() {
    apanel.querySelectorAll('input[data-kind]').forEach((el) => { if (el !== document.activeElement) el.value = state.use[el.dataset.kind] ?? (state.fallback || {})[el.dataset.kind] ?? 100; });
  }
  function pctValue(t) {
    const v = Number(String(t).replace(/[,\s%]/g, ''));
    return String(t).trim() === '' || isNaN(v) || v < 0 || v > 300 ? null : v;
  }
  // 숫자 칸과 (지금 적고 있지 않은) 투입률 칸만 새 값으로
  function refreshCost(all) {
    if (state.ctab === 'bill') { renderBill(); return; }
    const c = calc(); const t = acontent.querySelector('table.atable'); if (!t) return;
    const active = document.activeElement;
    c.rows.forEach((r, i) => {
      t.querySelectorAll('[data-i="' + i + '"][data-f]').forEach((td) => { td.textContent = r.blank ? '' : won(r[td.dataset.f]); });
      const inp = t.querySelector('input[data-i="' + i + '"]');
      if (inp && (all || inp !== active)) inp.value = r.blank ? '' : r.pct;
      if (inp) inp.hidden = r.blank;  // 원가계산서에서 빈칸인 항목은 빈칸 그대로
      if (inp) inp.closest('tr').dataset.changed = r.own;
    });
    KINDS.forEach((k) => {
      const rs = c.rows.filter((r) => r.kind === k);
      const sum = { design: 0, applied: 0, spend: 0, remain: 0 };
      rs.forEach((r) => { for (const f in sum) sum[f] += r[f]; });
      t.querySelectorAll('[data-sub="' + k + '"]').forEach((td) => { td.textContent = won(sum[td.dataset.f]); });
    });
    const tot = { design: c.design, supply: c.supply, spend: c.spend, profit: c.profit, vat: c.vat, contract: c.supply + c.vat };
    t.querySelectorAll('[data-tot]').forEach((td) => { td.textContent = won(tot[td.dataset.f]); });
  }
  function updateSummary() {
    saveDesignState();
    if (!state.design || !$('#profitBig')) return;
    const c = calc();
    $('#profitBig').textContent = won(c.profit) + '원';
    $('#profitNote').textContent = '수익률 ' + c.margin.toFixed(1) + '%';
    $('#ratioNote').textContent = (state.award.amount || state.award.rate ? '적용 비율 ' + (c.r * 100).toFixed(3) + '%' + (c.k !== 1 ? ' · 직접비 ' + (c.k * 100).toFixed(4) + '%' : '') : '') + (c.warn ? ' · ' + c.warn : '');
  }
  function renderCostPanel() {
    const b = state.design.book; const P = state.presets || { builtin: {}, user: {} };
    const presetBtn = (n, own) => '<button class="mini" type="button" data-preset="' + esc(n) + '" aria-pressed="' + (n === state.preset) + '">' + esc(n) + (n === P.default ? ' (기본)' : '') + '</button>';
    let h = '<section class="sec"><div class="sec-head"><h3>설계서</h3></div><p class="facts">설계 도급액 <b class="num">' + won(b.contract) + '원</b>, 공급가액 <b class="num">' + won(b.supply) + '원</b>' + (b.govt ? ', 관급자재 ' + won(b.govt) + '원 (제외)' : '') + '</p>' +
      (b.parcel_tables && b.parcel_tables.length > 1 ? '<label class="field">필지표<select id="tableSel">' +
        b.parcel_tables.map((t) => '<option value="' + esc(t.sheet) + '"' + (t.sheet === b.parcel_sheet ? ' selected' : '') + '>' + esc(t.sheet.split(':').pop()) + ' (' + t.count + '필지, ' + t.work_ha + 'ha' + (t.region ? ', ' + esc(t.region) : '') + ')</option>').join('') + '</select></label>' : '') + '</section>';
    h += '<section class="sec"><div class="sec-head"><h3>낙찰 정보</h3></div>' +
      '<div class="bidrow"><label class="field">나라장터 공고번호<input id="bidNo" placeholder="예: 20261234567-00" autocomplete="off" value="' + esc(state.award.bidNo || '') + '"></label><button class="mini" type="button" id="findAward">불러오기</button></div>' +
      '<div class="links"><button class="mini" type="button" id="findByName">사업명으로 찾기</button></div>' +
      '<div id="nameCands"></div>' +
      '<div class="grid2"><label class="field">낙찰금액(원)<input id="awAmt" inputmode="numeric" value="' + (state.award.amount || '') + '"></label>' +
      '<label class="field">또는 낙찰률(%)<input id="awRate" inputmode="decimal" value="' + (state.award.rate || '') + '"></label></div>' +
      '<p class="also" id="awardInfo">' + esc(state.award.info || '') + '</p><p class="facts" id="ratioNote"></p></section>';
    h += '<section class="sec"><div class="sec-head"><h3>투입률 프리셋</h3></div>' +
      '<p class="also">기본 제공</p><div class="preset-list">' + Object.keys(P.builtin || {}).map((n) => presetBtn(n)).join('') + '</div>' +
      (Object.keys(P.user || {}).length ? '<p class="also">내 프리셋</p><div class="preset-list">' + Object.keys(P.user).map((n) => presetBtn(n, true)).join('') + '</div>' : '') +
      '<div class="grid2">' + KINDS.map((k) => '<label class="field">' + KIND[k] + ' 투입률(%)<input type="text" inputmode="decimal" autocomplete="off" data-kind="' + k + '" value="' + (state.use[k] ?? (state.fallback || {})[k] ?? 100) + '"></label>').join('') + '</div>' +
      '<label class="field">내 프리셋 이름<input id="presetName" value="' + esc(P.builtin && P.builtin[state.preset] ? '' : (state.preset || '')) + '" placeholder="예: 우리 회사 숲가꾸기"></label>' +
      '<div class="links"><button class="ghost" type="button" id="savePreset">지금 값을 내 프리셋으로 저장</button><button class="ghost" type="button" id="defPreset">선택한 프리셋을 처음 값으로</button>' +
      ((P.user || {})[state.preset] ? '<button class="ghost" type="button" id="delPreset">선택한 내 프리셋 지우기</button>' : '') + '<button class="ghost" type="button" id="resetItems">항목별 값 지우기</button></div></section>';
    h += '<section class="sec"><div class="sec-head"><h3>예상수익</h3></div><p class="big num" id="profitBig"></p><p class="also" id="profitNote"></p>' +
      '<button class="primary" type="button" id="exportX">낙찰 적용 원가계산서·설계내역서 엑셀로 저장</button>' +
      '<button class="ghost bz-save" type="button" id="bizSaveD">이 사업에 저장 (회사 NAS)</button></section>';
    apanel.innerHTML = h;
    const num = (v) => { const n = Number(String(v).replace(/[,\s원%]/g, '')); return v === '' || isNaN(n) ? null : n; };
    const ts = $('#tableSel');
    if (ts) ts.addEventListener('change', async () => {
      try { state.design = await api('/api/design/' + state.design.id + '/table', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ sheet: ts.value }) });
        toast('필지표를 바꿨습니다: ' + ts.value.split(':').pop()); } catch (e) { toast(e.message); }
    });
    $('#awAmt').addEventListener('input', (e) => { state.award.amount = num(e.target.value); refreshCost(true); updateSummary(); });
    $('#awRate').addEventListener('input', (e) => { state.award.rate = num(e.target.value); refreshCost(true); updateSummary(); });
    $('#findByName').addEventListener('click', () => findAwardByName(true));
    if (!state.award.amount && !state.award.rate && state.design.book.project && state.nameSearchFor !== state.design.id) findAwardByName(false);
    else renderNameCands();
    $('#findAward').addEventListener('click', async () => {
      const no = $('#bidNo').value.trim(); if (!no) { toast('공고번호를 입력하세요.'); return; }
      $('#awardInfo').textContent = '나라장터에서 찾는 중';
      try {
        const r = await api('/api/award?bid_no=' + encodeURIComponent(no));
        const a = r.awards.find((x) => x.amount) || r.awards[0];
        if (!a) { $('#awardInfo').textContent = '낙찰 결과 없음'; return; }
        setAward(a);
      } catch (e) { $('#awardInfo').textContent = e.message; }
    });
    apanel.querySelectorAll('button[data-preset]').forEach((bt) => bt.addEventListener('click', () => {
      state.preset = bt.dataset.preset; state.use = Object.assign({}, state.fallback, presetUse(state.preset));
      renderCost(); renderCostPanel();
    }));
    apanel.querySelectorAll('input[data-kind]').forEach((el) => {
      el.addEventListener('focus', () => el.select());
      el.addEventListener('input', () => { const v = pctValue(el.value); if (v != null) state.use[el.dataset.kind] = v; refreshCost(); updateSummary(); });
      el.addEventListener('change', () => { if (pctValue(el.value) == null) el.value = state.use[el.dataset.kind] ?? (state.fallback || {})[el.dataset.kind] ?? 100; refreshCost(true); updateSummary(); });
    });
    const call = async (url, name, use) => { const r = await api(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, use: use || {} }) }); state.presets = Object.assign(r, { fallback: state.fallback }); };
    $('#savePreset').addEventListener('click', async () => {
      const name = $('#presetName').value.trim();
      try { await call('/api/presets', name, state.use); state.preset = name; renderCostPanel(); toast('"' + name + '" 프리셋으로 저장했습니다.'); } catch (e) { toast(e.message); }
    });
    $('#defPreset').addEventListener('click', async () => { try { await call('/api/presets/default', state.preset); renderCostPanel(); toast('"' + state.preset + '"을(를) 처음 값으로 정했습니다.'); } catch (e) { toast(e.message); } });
    const dp = $('#delPreset'); if (dp) dp.addEventListener('click', async () => { try { const n = state.preset; await call('/api/presets/delete', n); state.preset = state.presets.default; state.use = Object.assign({}, state.fallback, presetUse(state.preset)); renderCost(); renderCostPanel(); toast('"' + n + '" 프리셋을 지웠습니다.'); } catch (e) { toast(e.message); } });
    $('#resetItems').addEventListener('click', () => { const keep = {}; KINDS.forEach((k) => { if (state.use[k] != null) keep[k] = state.use[k]; }); state.use = keep; renderCost(); updateSummary(); });
    $('#bizSaveD').addEventListener('click', () => window.FXBiz && window.FXBiz.saveTo({
      name: (state.design.book && state.design.book.project) || '', source: 'design', id: state.design.id, what: '설계서와 낙찰 적용 원가분석 엑셀',
      extra: { award_amount: state.award.amount ? Math.round(state.award.amount) : null, award_rate: state.award.rate, use: state.use } }));
    $('#exportX').addEventListener('click', async () => {
      try {
        const r = await fetch('/api/design/' + state.design.id + '/export', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ award_amount: state.award.amount ? Math.round(state.award.amount) : null, award_rate: state.award.rate, use: state.use }) });
        if (!r.ok) throw new Error((await r.json()).detail || '저장하지 못했습니다.');
        const blob = await r.blob(); const a = document.createElement('a');
        const cd = r.headers.get('content-disposition') || ''; const m = cd.match(/filename\*=utf-8''([^;]+)/i);
        a.href = URL.createObjectURL(blob); a.download = m ? decodeURIComponent(m[1]) : '원가분석.xlsx'; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      } catch (e) { toast(e.message); }
    });
    updateSummary();
  }
  // 사업명으로 낙찰 찾기: 설계서를 열고 처음 원가 화면을 볼 때 한 번 자동으로, 이후엔 버튼으로
  async function findAwardByName(manual) {
    const b = state.design && state.design.book; if (!b || !b.project) { if (manual) toast('설계서에 사업명이 없습니다.'); return; }
    let f = {}; try { f = JSON.parse(localStorage.getItem('fx.bidForm') || '{}'); } catch (e) { /* 무시 */ }
    const region = ((f.bidSido != null ? f.bidSido : '강원특별자치도') + ' ' + (f.bidSgg != null ? f.bidSgg : '철원군')).trim();
    const industry = f.bidInd != null && f.bidInd !== '' ? f.bidInd : '1475';
    const did = state.design.id; state.nameSearchFor = did;
    state.nameCands = { busy: true, region, industry };
    renderNameCands();
    try {
      const r = await api('/api/award/by-name?' + new URLSearchParams({ name: b.project, region, industry }).toString());
      if (!state.design || state.design.id !== did) return;
      state.nameCands = { ...r, region, industry };
      const best = r.candidates[0];
      // 아주 비슷한 공고 하나에 낙찰금액까지 있으면 바로 넣는다 (직접 넣은 값이 있으면 건드리지 않음)
      if (best && best.score >= 0.9 && best.award && best.award.amount && !state.award.amount && !state.award.rate) { setAward(best.award); return; }
    } catch (e) { state.nameCands = { error: e.message }; }
    renderNameCands();
  }
  function renderNameCands() {
    const el = $('#nameCands'); const c = state.nameCands; if (!el || !c) return;
    if (c.busy) { el.innerHTML = '<p class="also">나라장터에서 "' + esc(state.design.book.project) + '" 공고를 찾는 중 (' + esc(c.region) + ', 업종 ' + esc(c.industry) + ')</p>'; return; }
    if (c.error) { el.innerHTML = '<p class="also bad">' + esc(c.error) + '</p>'; return; }
    if (!c.candidates.length) { el.innerHTML = '<p class="also">비슷한 공고 없음 (' + c.searched + '건 확인)</p>'; return; }
    el.innerHTML = '<ul class="cands">' + c.candidates.map((x, i) => '<li><button class="ghost" type="button" data-cand="' + i + '"><b>' + esc(x.name) + '</b><span class="also">' + esc(x.bid_no + '-' + x.bid_ord) + ' · ' + esc(x.posted) +
      (x.award && x.award.amount ? ' · 낙찰 ' + won(x.award.amount) + '원' + (x.award.winner ? ' (' + esc(x.award.winner) + ')' : '') : '') + '</span></button></li>').join('') + '</ul>' +
      (c.award_error ? '<p class="also">' + esc(c.award_error) + '</p>' : '') + '';
    el.querySelectorAll('button[data-cand]').forEach((bt) => bt.addEventListener('click', async () => {
      const x = c.candidates[Number(bt.dataset.cand)];
      if (x.award && x.award.amount) { setAward(x.award); return; }
      $('#bidNo').value = x.bid_no + '-' + x.bid_ord; $('#findAward').click();
    }));
  }
  function setAward(a) {
    state.award.amount = a.amount; state.award.rate = a.rate; if (a.bid_no) state.award.bidNo = a.bid_no + (a.bid_ord ? '-' + String(a.bid_ord).slice(-2) : '');
    state.award.info = a.name + ' / 낙찰 ' + (a.winner || '-') + ' / ' + won(a.amount) + '원, 낙찰률 ' + (a.rate != null ? a.rate + '%' : '-') + (a.date ? ' (' + a.date + ')' : '');
    if (!$('#view-analysis').hidden && state.design) { renderCost(); renderCostPanel(); }
  }

  // --- 작업공정 ---
  function renderWorks() {
    const w = state.extras.works;
    const n1 = (v) => (v == null ? '-' : (+v).toLocaleString('ko-KR', { maximumFractionDigits: 1 }));
    let h = '';
    // 핵심 숫자: 작업기간, 총 소요인원, 1일 소요인원 (= 총 소요인원 ÷ 작업기간)
    if (w.days || w.total_people) {
      h += '<div class="kpis">' +
        '<div class="kpi"><span>작업기간</span><b class="num">' + (w.days ? w.days + '일' : '-') + '</b></div>' +
        '<div class="kpi"><span>총 소요인원</span><b class="num">' + (w.total_people ? n1(w.total_people) + '명' : '-') + '</b></div>' +
        '<div class="kpi"><span>1일 소요인원</span><b class="num">' + (w.daily_people ? n1(w.daily_people) + '명' : '-') + '</b>' +
        (w.daily_people ? '<em>' + n1(w.total_people) + '명 ÷ ' + w.days + '일</em>' : '') + '</div>' +
        (w.team ? '<div class="kpi"><span>영림단 평균인원</span><b class="num">' + n1(w.team) + '명</b></div>' : '') + '</div>';
    }
    if (w.procs.length) {
      const maxD = Math.max(1, ...w.procs.map((p) => p.days || 0));
      h += '<h3>예정공정</h3><ol class="procs">' + w.procs.map((p) =>
        '<li><span class="pn">' + esc(p.name) + '</span>' +
        (p.people != null ? '<span class="pp num">' + n1(p.people) + '인 × ' + n1(p.days) + '일</span><span class="pbar"><i style="width:' + Math.max(2, (p.days || 0) / maxD * 100) + '%"></i></span>' : '') + '</li>').join('') + '</ol>';
    }
    if (w.items.length) h += '<h3>설계 공종</h3><table class="btable"><thead><tr><th>공종</th><th>임소반</th><th class="num">수량</th><th class="num">금액</th></tr></thead><tbody>' +
      w.items.map((i) => '<tr' + (i.group ? ' class="sub"' : '') + '><td' + (i.sub ? ' style="padding-left:24px"' : '') + '>' + (i.group ? '<b>' + esc(i.name) + '</b>' : esc(i.name)) + '</td><td>' + esc(i.code || '') + '</td><td class="num">' + (i.qty != null ? n1(i.qty) + ' ' + esc(i.unit) : '') + '</td><td class="num">' + won(i.amount) + '</td></tr>').join('') + '</tbody></table>';
    if (w.steps.length) h += '<h3>단위작업과 투입 인원 (단가산출서)</h3><table class="btable"><thead><tr><th>단위작업</th><th>ha당 투입 인원</th></tr></thead><tbody>' +
      w.steps.map((s) => '<tr><td>' + esc(s.step) + '</td><td>' + esc(s.labor.join(', ')) + '</td></tr>').join('') + '</tbody></table>';
    acontent.innerHTML = h || '<p class="also">공정 정보 없음</p>';
  }
  // --- 투입 장비 ---
  // 장비 아이콘 (24×24 선 그림)
  const EQ_ICON = {
    '엔진톱(체인톱)': '<rect x="2" y="9" width="8" height="7" rx="1.5"/><path d="M10 11h11a1.5 1.5 0 0 1 0 3H10"/><path d="M4 9V7h4v2"/><path d="M12 11v-1M15 11v-1M18 11v-1M12 15v1M15 15v1M18 15v1"/>',
    '예초기': '<path d="M3 3l13 13"/><circle cx="18.5" cy="18.5" r="3"/><path d="M5 9l4-4"/><path d="M16.5 20.5l-2 1.5M20.5 16.5l1.5-2"/>',
    '굴삭기': '<rect x="2" y="13" width="9" height="4" rx="1"/><path d="M4 13V9h5l2 4"/><path d="M11 12l5-6 4 3"/><path d="M20 9l1 4h-4z"/><circle cx="4" cy="19" r="1.5"/><circle cx="9" cy="19" r="1.5"/><path d="M4 20.5h5"/>',
    '집재기·윈치': '<circle cx="8" cy="14" r="5"/><circle cx="8" cy="14" r="1.5"/><path d="M8 9l13-5"/><path d="M19 4v6"/><path d="M17 10h4"/>',
    '트럭·운반차': '<rect x="2" y="7" width="12" height="9" rx="1"/><path d="M14 10h4l3 3v3h-7z"/><circle cx="6" cy="18" r="2"/><circle cx="17" cy="18" r="2"/>',
    '크레인': '<path d="M5 21V4h2v17"/><path d="M7 5h13"/><path d="M7 5l6 4M3 21h8"/><path d="M17 5v6"/><rect x="15.5" y="11" width="3" height="3"/>',
    '파쇄기': '<rect x="3" y="9" width="12" height="9" rx="1"/><path d="M15 11l5-5M17 13h4"/><path d="M6 12l2 2 2-2 2 2"/><circle cx="6" cy="20" r="1.5"/><circle cx="12" cy="20" r="1.5"/>',
    '분무기': '<rect x="4" y="8" width="9" height="12" rx="3"/><path d="M8.5 8V5h3"/><path d="M13 12h4l3-3"/><path d="M21 6v.01M22 9v.01M21 12v.01"/>',
    '임업용 트랙터': '<path d="M3 15V9h6l2-4h4v10"/><circle cx="7" cy="17" r="3"/><circle cx="18" cy="17" r="2"/><path d="M10 17h6"/>',
    '지게차': '<path d="M4 18V7h6l3 6v5"/><path d="M17 4v15h4"/><path d="M13 13h4"/><circle cx="6" cy="19" r="1.5"/><circle cx="12" cy="19" r="1.5"/>',
    '천공기': '<rect x="3" y="6" width="9" height="7" rx="2"/><path d="M12 9.5h9"/><path d="M15 8l1.5 3M18 8l1.5 3"/><path d="M6 13l-1 7h4l-1-7"/>',
    '약제주입기': '<path d="M15 3l6 6"/><path d="M18 6l-9 9-3 1 1-3 9-9"/><path d="M6.5 17.5L3 21"/><path d="M11 9l4 4"/>',
  };
  function renderEquip() {
    const eq = state.extras.equipment;
    const icon = (n) => '<svg viewBox="0 0 24 24" aria-hidden="true">' + (EQ_ICON[n] || '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>') + '</svg>';
    acontent.innerHTML = eq.length ? '<h3>설계상 투입 장비</h3><ul class="equip">' + eq.map((e) => '<li>' + icon(e.name) + '<b>' + esc(e.name) + '</b></li>').join('') + '</ul>'
      : '<p class="also">장비 정보 없음</p>';
  }
  // --- 필지·소유자 ---
  function renderParcels() {
    const ps = state.design.book.parcels;
    if (!ps.length) { acontent.innerHTML = '<p class="also">필지조서 없음</p>'; return; }
    const tot = ps.reduce((a, p) => a + (p.work_m2 || 0), 0);
    acontent.innerHTML = '<h3>필지 목록 (' + ps.length + '필지, 사업면적 ' + haTxt(tot) + ')</h3><p class="also">' + esc((state.design.book.parcel_sheet || '').split(':').pop()) + ' 시트</p>' +
      '<table class="btable"><thead><tr><th>소재지</th><th>지번</th><th>지목</th><th class="num">필지면적</th><th class="num">사업면적</th><th>소유자</th><th>주소</th><th>연락처</th><th>비고</th></tr></thead><tbody>' +
      ps.map((p) => '<tr><td>' + esc(p.address) + '</td><td class="nowrap">' + esc(p.label) + '</td><td>' + esc(p.jimok) + '</td><td class="num">' + (p.parcel_m2 != null ? won(p.parcel_m2) + '㎡' : '-') + '</td><td class="num">' + haTxt(p.work_m2) + '</td><td>' + esc(p.owner) + '</td><td>' + esc(p.owner_addr) + '</td><td class="nowrap">' + (p.contact ? '<a href="tel:' + esc(p.contact.replace(/[^0-9+]/g, '')) + '">' + esc(p.contact) + '</a>' : '') + '</td><td>' + esc(p.memo) + '</td></tr>').join('') + '</tbody></table>';
  }
  // --- 대상지 사진 ---
  async function renderPhotos() {
    if (!state.photos || state.photos.id !== state.design.id) {
      const id = state.design.id;
      acontent.innerHTML = '<p class="also">사진 꺼내는 중</p>';
      try { const r = await api('/api/design/' + id + '/photos'); state.photos = { id, list: r.photos }; }
      catch (e) { if (state.atab === 'photos') acontent.innerHTML = '<p class="also bad">' + esc(e.message) + '</p>'; return; }
      if (state.atab !== 'photos' || !state.design || state.design.id !== id) return;
    }
    const ph = state.photos.list;
    if (!ph.length) { acontent.innerHTML = '<p class="also">사진 없음</p>'; return; }
    const fig = (p, i) => '<figure><a href="/api/design/' + state.design.id + '/photo/' + encodeURIComponent(p.file) + '" target="_blank" rel="noopener"><img loading="lazy" alt="' + esc(p.caption || p.sheet) + '" src="/api/design/' + state.design.id + '/photo/' + encodeURIComponent(p.file) + '"></a><figcaption>' + esc(p.caption || (p.sheet + ' ' + (i + 1))) + '</figcaption></figure>';
    const site = ph.filter((p) => p.kind === '현장사진'); const other = ph.filter((p) => p.kind !== '현장사진');
    acontent.innerHTML = (site.length ? '<h3>현장사진 (' + site.length + '장)</h3><div class="photo-grid">' + site.map(fig).join('') + '</div>' : '<p class="also">현장사진 없음</p>') +
      (other.length ? '<details><summary class="also" style="margin-top:16px;cursor:pointer">기타 그림 ' + other.length + '개</summary><div class="photo-grid" style="margin-top:8px">' + other.map(fig).join('') + '</div></details>' : '');
  }
  // --- 작업방법·유의사항 ---
  function renderNotes() {
    const N = state.extras.notes; const dn = (state.report && state.report['도면 노트']) || null;
    const ns = Array.isArray(N) ? N.map((n) => ({ ...n, also: [], only: [], common: 0 })) : N.sheets;
    const key = Array.isArray(N) ? [] : N.key;
    let h = '';
    // 먼저 볼 내용: 작업방법·유의·안전 문장 (되풀이되는 문장은 한 번만, 몇 번 나왔는지 표시)
    if (key.length) h += '<h3>먼저 볼 내용 (작업방법·유의·안전)</h3><ul class="notes-list">' +
      key.map((x) => '<li>' + esc(x.text) + (x.count > 1 ? ' <span class="badge">' + x.count + '곳 공통</span>' : '') + '</li>').join('') + '</ul>';
    // 시트별: 앞 시트와 같은 문장은 빼고, 그 시트에만 있는 내용(특이사항)만
    ns.forEach((n) => {
      const extra = (n.common ? '앞과 같은 ' + n.common + '줄 생략' : '') + (n.also.length ? (n.common ? ', ' : '') + '같은 내용: ' + n.also.join(', ') : '');
      h += '<details><summary><h3 style="display:inline">' + esc(n.sheet) + '</h3> <span class="state">' + n.lines.length + '줄' + (extra ? ' · ' + esc(extra) : '') + '</span></summary><ul class="notes-list">' +
        n.lines.map((l) => '<li>' + esc(l) + '</li>').join('') + '</ul>' +
        n.only.map((o) => '<p class="also"><b>' + esc(o.sheet) + '에만 있는 내용</b></p><ul class="notes-list">' + o.lines.map((l) => '<li>' + esc(l) + '</li>').join('') + '</ul>').join('') + '</details>';
    });
    if (dn) h += '<h3>도면에 적힌 작업방법·유의사항</h3><ul class="notes-list">' + [...new Set(dn)].map((l) => '<li>' + esc(l) + '</li>').join('') + '</ul>';
    acontent.innerHTML = h || '<p class="also">설명서·시방서 없음</p>';
  }

  window.FX = { state, api, esc, toast, won, setAward, mapLayers, riOverlay, go: (h) => { location.hash = h; } };

  // ---------- 배치 그림 ----------
  function showSheet(i) {
    const box = $('#sheet');
    if (i < 0) { show(box, false); if (state.preview) draw(state.preview); return; }
    show(svg, false); show($('#map'), false); show($('#coord'), false); show(box, true);
    const img = $('#sheetImg');
    $('#sheetMsg').textContent = '그리는 중';
    img.onload = () => { $('#sheetMsg').textContent = (state.info.layouts[i] || {}).name || ''; };
    img.onerror = () => { $('#sheetMsg').textContent = '배치를 그리지 못했습니다.'; };
    img.src = '/api/jobs/' + state.id + '/layout/' + i + '.png';
  }

  // ---------- 일괄 처리 ----------
  function addBackToBatch() {
    if (!state.batch) return;
    const b = document.createElement('section'); b.className = 'sec';
    b.innerHTML = '<button class="ghost" type="button">일괄 목록으로 돌아가기</button>';
    b.querySelector('button').addEventListener('click', showBatch);
    panel.prepend(b);
  }
  async function batchOpen(files) {
    state.batch = files.map((f) => ({ file: f.name, status: '올리는 중', id: null, info: null, sel: null, name: cleanName(f.name), report: null }));
    state.batchIdx = null;
    setStep('open', 'todo', '도면 ' + files.length + '개'); current('open');
    showBatch();
    for (let i = 0; i < files.length; i++) {
      const row = state.batch[i];
      try {
        const fd = new FormData(); fd.append('file', files[i]);
        row.id = (await api('/api/open', { method: 'POST', body: fd })).id;
        row.status = '대기 중';
      } catch (e) { row.status = '오류: ' + e.message; }
      renderBatch();
    }
    pollBatch();
  }
  async function pollBatch() {
    const batch = state.batch;
    if (!batch) return;  // 그 사이 다른 도면을 열어 일괄 처리가 끝났으면 멈춤
    let busy = false;
    for (const row of batch) {
      if (!row.id || row.info || row.status.startsWith('오류')) continue;
      busy = true;
      try {
        const j = await api('/api/jobs/' + row.id);
        if (j.status === 'ready') {
          row.info = j; row.status = '준비됨';
          const sg = j.suggest;
          row.sel = { boundary: sg.boundary.slice(), cadastre: sg.cadastre.slice(0, 1), jibun_text: sg.jibun_text.slice(0, 1), design: sg.design.slice() };
          row.name = nameCandidates(j)[0] || row.name;
        } else if (j.status === 'error') row.status = '오류: ' + j.message;
        else row.status = j.message;
      } catch (e) { row.status = '오류: ' + e.message; }
    }
    if (batch !== state.batch) return;
    renderBatch();
    const done = batch.filter((r) => r.info).length;
    setStep('open', done === batch.length ? 'done' : 'todo', '도면 ' + batch.length + '개 중 ' + done + '개 준비');
    if (busy) setTimeout(pollBatch, 1200);
  }
  function showBatch() {
    show(drop, false); show(svg, false); show($('#map'), false); show($('#coord'), false); show($('#busy'), false);
    show($('#batch'), true);
    $('#fileNote').textContent = '일괄 처리: 도면 ' + state.batch.length + '개';
    state.batchIdx = null;
    renderBatch(); renderBatchPanel();
  }
  function rowResult(r) {
    const rep = r.report;
    if (!rep) return { area: '-', crs: '-', jibun: '-', acts: '' };
    const crs = rep['좌표계'] || {};
    const rows = (rep['지번표'] || {})['브이월드'] || (rep['지번표'] || {})['도면'] || [];
    const nbad = rows.filter((x) => ['위치 불일치', '지번 외 침범', '지번 문자 없음', '걸침 확인 필요'].includes(x['판정'])).length;
    const base = '/api/jobs/' + r.id + '/file/';
    return {
      area: esc((rep['경계'] || {})['사업면적'] || '-'),
      crs: crs['확정'] ? 'EPSG:' + crs.epsg : '<span class="bad">골라 주세요</span>',
      jibun: rows.length ? (nbad ? '<span class="bad">확인 ' + nbad + '곳</span>' : '<span class="ok">일치</span>') : '-',
      acts: (rep.GPX ? '<a href="' + base + encodeURIComponent(rep.GPX) + '" download>GPX</a>' : '') +
            (rep['보고서'] ? '<a href="' + base + encodeURIComponent(rep['보고서']) + '" target="_blank" rel="noopener">보고서</a>' : ''),
    };
  }
  function renderBatch() {
    if (!state.batch) return;
    const rows = state.batch.map((r, i) => {
      let layerCell = '<span class="state">' + esc(r.status) + '</span>';
      if (r.info) {
        const ringLayers = r.info.layers.filter((l) => l.rings > 0);
        layerCell = '<select data-i="' + i + '" data-k="layer" aria-label="경계 레이어">' +
          '<option value="">경계 레이어 고르기</option>' +
          ringLayers.map((l) => '<option value="' + esc(l.name) + '"' + (r.sel.boundary[0] === l.name ? ' selected' : '') + '>' + esc(l.name) + ' (' + l.ha + 'ha)</option>').join('') +
          '</select>' + (r.sel.boundary.length > 1 ? '<span class="state">외 ' + (r.sel.boundary.length - 1) + '개</span>' : '');
      }
      const res = rowResult(r);
      const crsCell = r.report && !(r.report['좌표계'] || {})['확정']
        ? '<button class="mini" data-i="' + i + '" data-epsg="5174">5174</button> <button class="mini" data-i="' + i + '" data-epsg="5186">5186</button>'
        : res.crs;
      return '<tr><td class="fname">' + esc(r.file) + '</td><td>' + layerCell + '</td>' +
        '<td><input data-i="' + i + '" data-k="name" value="' + esc(r.name) + '" aria-label="사업명"' + (r.info ? '' : ' disabled') + '></td>' +
        '<td class="num">' + res.area + '</td><td>' + crsCell + '</td><td>' + res.jibun + '</td>' +
        '<td><div class="acts">' + res.acts + (r.info ? '<button class="mini" data-i="' + i + '" data-open="1">자세히</button>' : '') + '</div></td></tr>';
    }).join('');
    const box = $('#batch');
    box.innerHTML = '<table class="btable"><thead><tr><th>도면</th><th>경계 레이어</th><th>사업명 (GPX 파일 이름)</th><th>사업면적</th><th>좌표계</th><th>지번</th><th>받기</th></tr></thead><tbody>' + rows + '</tbody></table>';
    box.querySelectorAll('select[data-k="layer"]').forEach((el) => el.addEventListener('change', () => { const r = state.batch[+el.dataset.i]; r.sel.boundary = el.value ? [el.value] : []; }));
    box.querySelectorAll('input[data-k="name"]').forEach((el) => el.addEventListener('input', () => { state.batch[+el.dataset.i].name = el.value; }));
    box.querySelectorAll('button[data-epsg]').forEach((el) => el.addEventListener('click', () => runRow(+el.dataset.i, +el.dataset.epsg)));
    box.querySelectorAll('button[data-open]').forEach((el) => el.addEventListener('click', () => openRow(+el.dataset.i)));
    const gpxN = state.batch.filter((r) => r.report && r.report.GPX).length;
    if (state.batch.some((r) => r.report)) setStep('gpx', gpxN === state.batch.length ? 'done' : (gpxN ? 'check' : 'todo'), 'GPX ' + gpxN + '/' + state.batch.length + '개');
    const any = state.batch.some((r) => r.report);
    const z = $('#batchZip'); if (z) { z.hidden = !any; z.href = '/api/batch/zip?ids=' + state.batch.filter((r) => r.report).map((r) => r.id).join(','); }
  }
  function renderBatchPanel() {
    const n = state.batch.length;
    panel.innerHTML = '<section class="sec"><div class="sec-head"><h3>일괄 처리</h3></div>' +
      '<label class="check"><input type="checkbox" id="wptB"' + (state.waypoints ? ' checked' : '') + '>GPX 에 지번 위치(웨이포인트) 넣기</label>' +
      '<button class="primary" type="button" id="runAll">전체 점검</button>' +
      '<div class="links"><a id="batchZip" href="#" download hidden>전체 결과 한꺼번에 저장 (zip)</a></div>' +
      '</section>';
    $('#wptB').addEventListener('change', (e) => { state.waypoints = e.target.checked; });
    $('#runAll').addEventListener('click', runAll);
    renderBatch();
  }
  async function runRow(i, epsg) {
    const r = state.batch[i];
    if (!r.info) return;
    if (!r.sel.boundary.length) { r.status = '경계 레이어를 고르세요'; toast(r.file + ': 경계 레이어를 고르세요.'); return; }
    if (!r.name.trim()) { toast(r.file + ': 사업명을 입력하세요.'); return; }
    try {
      r.report = await api('/api/jobs/' + r.id + '/run', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project: r.name.trim(), boundary: r.sel.boundary, cadastre: r.sel.cadastre, jibun_text: r.sel.jibun_text, design: r.sel.design, epsg: epsg || null, waypoints: state.waypoints, design_id: state.design ? state.design.id : null }) });
    } catch (e) { toast(r.file + ': ' + e.message); }
    renderBatch();
  }
  async function runAll() {
    const btn = $('#runAll'); btn.disabled = true;
    const todo = state.batch.map((r, i) => i).filter((i) => state.batch[i].info);
    for (let k = 0; k < todo.length; k++) {
      btn.textContent = '점검 중 ' + (k + 1) + '/' + todo.length;
      await runRow(todo[k]);
    }
    btn.disabled = false; btn.textContent = '전체 점검';
    const ok = state.batch.filter((r) => r.report && r.report.GPX).length;
    toast('점검을 마쳤습니다. GPX ' + ok + '개, 확인할 도면 ' + (state.batch.length - ok) + '개');
  }
  function openRow(i) {
    const r = state.batch[i];
    state.batchIdx = i; state.id = r.id; state.info = r.info; state.report = r.report;
    state.sel = JSON.parse(JSON.stringify(r.sel)); state.autoName = false;
    $('#pname').value = r.name;
    $('#nameList').innerHTML = nameCandidates(r.info).map((n) => '<option value="' + esc(n) + '"></option>').join('');
    $('#fileNote').textContent = r.file;
    show($('#batch'), false);
    current('pick');
    if (r.report) { refreshPreview().then(() => renderReport(r.report)); } else { renderPick(); refreshPreview(); }
  }

  // ---------- 지도 (Leaflet): 배경 = 브이월드 위성·일반 / 구글 위성, 위에 브이월드 연속지적도와 사업 경계 ----------
  const geo = { map: null, base: null, bases: {}, cad: null, cadLbl: null, hyb: null, bnd: null, marks: null, settings: null, gAttr: '' };
  // 바탕지도·지적도·지명 타일 (경계추출과 필지정보통합조회가 같이 씀)
  async function mapLayers(S) {
    const L_ = { bases: {}, hyb: null, cad: null, cadLbl: null };
    // 타일은 끌거나 확대하는 동안 받지 않고 멈췄을 때 한꺼번에 받는다 (중간 타일 요청이 쌓여 버벅이던 것), 주변 타일은 넉넉히 남겨 둔다
    const T = { updateWhenIdle: true, updateWhenZooming: false, keepBuffer: 4 };
    const B = T;  // (1.8.9 에서 끄는 중에도 받게 했더니 요청이 늘어 더 느려져 되돌림)
    const vw = (layer, ext, name) => L.tileLayer('/api/tiles/vworld/' + layer + '/{z}/{y}/{x}', { ...B, maxNativeZoom: 19, maxZoom: 21, attribution: '브이월드 (국토교통부)', name });
    if (S.has_key) { L_.bases['브이월드 위성'] = vw('Satellite', 'jpeg'); L_.bases['브이월드 일반'] = vw('Base', 'png'); L_.bases['브이월드 회색'] = vw('gray', 'png'); }
    let xyz = []; try { xyz = (await api('/api/basemaps')).items; } catch (e) { /* 무시 */ }
    xyz.forEach((b) => { L_.bases[b.name] = L.tileLayer(b.url, { ...B, subdomains: b.subdomains || 'abc', maxNativeZoom: b.maxzoom || 19, maxZoom: 21, attribution: /google/i.test(b.url) ? 'Google' : '' }); });
    if (S.has_google) {
      L_.bases['구글 위성 (API)'] = L.tileLayer('/api/tiles/google/{z}/{x}/{y}', { ...B, maxNativeZoom: 21, maxZoom: 21 }); // 저작권 문구는 googleAttribution()
    }
    L_.bases['오픈스트리트맵'] = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { ...B, maxNativeZoom: 19, maxZoom: 21, attribution: '&copy; OpenStreetMap' });
    if (S.has_key) {
      L_.hyb = L.tileLayer('/api/tiles/vworld/Hybrid/{z}/{y}/{x}', { ...T, maxNativeZoom: 19, maxZoom: 21, opacity: 0.9 });
      L_.cad = L.tileLayer('/api/tiles/cadastral/{z}/{x}/{y}?v=3', { ...T, minZoom: 15, maxNativeZoom: 19, maxZoom: 21, zIndex: 5 });
      L_.cadLbl = L.tileLayer('/api/tiles/cadastral/{z}/{x}/{y}?labels=1&v=3', { ...T, minZoom: 16, maxNativeZoom: 19, maxZoom: 21, zIndex: 6 });
    }
    // 타일을 못 받으면 조용히 비어 있지 않게 이유를 한 번 알려 준다
    const tileErr = (label) => (ev) => {
      if (L_.errShown && L_.errShown[label]) return; (L_.errShown = L_.errShown || {})[label] = true;
      fetch(ev.tile.src).then((r) => r.json()).then((j) => toast(label + '를 받지 못했습니다: ' + (j.detail || ''))).catch(() => toast(label + '를 받지 못했습니다.'));
    };
    [[L_.cad, '브이월드 지적도'], [L_.cadLbl, '브이월드 지적도'], [L_.hyb, '브이월드 지명']].forEach(([l, n]) => { if (l) l.on('tileerror', tileErr(n)); });
    Object.entries(L_.bases).forEach(([n, l]) => { if (/^브이월드|API/.test(n)) l.on('tileerror', tileErr(n)); });
    return L_;
  }
  // 리(법정리) 경계·이름 겹치기 — 필지정보 통합조회·동선 보기가 같이 씀. 11단계부터, 받아 둔 범위 안에서는 다시 안 받음
  function riOverlay(m, note) {
    const R = { on: false, line: null, box: null, z: 0, seq: 0, t: 0 };
    const say = (t) => { if (note) note.textContent = t; };
    const clear = () => { if (R.line) { m.removeLayer(R.line); R.line = null; } R.box = null; };
    const draw = () => {
      clearTimeout(R.t);
      R.t = setTimeout(async () => {
        const seq = ++R.seq;
        if (!R.on) { clear(); say(''); return; }
        const z = Math.round(m.getZoom());
        if (z < 11) { clear(); say('더 확대하면 보입니다'); return; }
        const view = m.getBounds();
        if (R.line && R.box && R.box.contains(view) && R.z === z) return;
        const b = view.pad(0.3); say('불러오는 중');
        let g; try { g = await api('/api/ri?w=' + b.getWest().toFixed(5) + '&s=' + b.getSouth().toFixed(5) + '&e=' + b.getEast().toFixed(5) + '&n=' + b.getNorth().toFixed(5) + '&z=' + z); }
        catch (e) { if (seq === R.seq) say(e.message); return; }
        if (seq !== R.seq || !R.on) return;
        clear(); R.box = b; R.z = z;
        const grp = L.layerGroup();
        L.geoJSON(g.lines || g, { interactive: false, style: { color: '#FFFFFF', weight: z >= 14 ? 4 : 3, opacity: 1, dashArray: '12 8', lineCap: 'butt', fill: false } }).addTo(grp);
        const fs = z >= 16 ? 22 : z >= 14 ? 18 : z >= 13 ? 15 : 13;  // 확대할수록 조금 크게 (위성 지도를 가리지 않게)
        g.features.forEach((f) => {
          const [x, y] = f.properties.label;
          L.marker([y, x], { interactive: false, keyboard: false, icon: L.divIcon({ className: 'rilabel', iconSize: [0, 0], html: '<span style="font-size:' + fs + 'px">' + esc(f.properties.name || '') + '</span>' }) }).addTo(grp);
        });
        R.line = grp.addTo(m); say('');
      }, 250);
    };
    m.on('moveend', draw);
    return { set(on) { R.on = !!on; draw(); } };
  }
  async function ensureMap() {
    if (!geo.settings) { try { geo.settings = await api('/api/settings'); } catch (e) { geo.settings = {}; } }
    const el = $('#map');
    if (geo.map) return geo.map;
    // 구글어스처럼: 휠 한 칸에 반 단계씩 부드럽게, 마우스 위치를 중심으로, 끌고 놓으면 미끄러지듯
    const m = L.map(el, { zoomControl: true, zoomSnap: 0.25, zoomDelta: 0.5, wheelPxPerZoomLevel: 90, wheelDebounceTime: 20,
      inertia: true, inertiaDeceleration: 2600, easeLinearity: 0.2, maxZoom: 21, minZoom: 6, worldCopyJump: false, preferCanvas: true, fadeAnimation: true, zoomAnimationThreshold: 4 });
    m.attributionControl.setPrefix(false);
    L.control.scale({ imperial: false, position: 'bottomleft' }).addTo(m);
    Object.assign(geo, await mapLayers(geo.settings));
    geo.bnd = L.layerGroup().addTo(m); geo.marks = L.layerGroup().addTo(m);
    const sel = $('#baseSel');
    sel.innerHTML = Object.keys(geo.bases).map((n) => '<option>' + esc(n) + '</option>').join('');
    let pick = null; try { pick = localStorage.getItem('fx.base'); } catch (e) { /* 무시 */ }
    const first = (Object.keys(geo.bases).find((n) => /구글 위성 \(XYZ\)/.test(n)) || Object.keys(geo.bases).find((n) => /구글 위성/.test(n)) || Object.keys(geo.bases)[0]);
    sel.value = geo.bases[pick] ? pick : first;
    sel.addEventListener('change', () => { setBase(sel.value); try { localStorage.setItem('fx.base', sel.value); } catch (e) { /* 무시 */ } });
    geo.map = m; setBase(sel.value);
    // 지도 칸 크기가 바뀌면(처음 보일 때, 창 크기, 패널) 다시 맞춘다 — 크기가 0일 때 맞추면 최대 확대 + 모서리만 그려짐
    if (window.ResizeObserver) new ResizeObserver(() => { if (el.clientWidth && el.clientHeight) { m.invalidateSize({ pan: false }); fitPending(); } }).observe(el);
    m.on('zoomend', () => { updateMapNote(); });
    m.on('moveend', googleAttribution);
    return m;
  }
  function setBase(name) {
    const m = geo.map;
    if (geo.base) m.removeLayer(geo.base);
    geo.base = geo.bases[name]; geo.base.addTo(m); geo.base.bringToBack();
    if (geo.hyb) { if (/위성/.test(name) && !/지명/.test(name)) geo.hyb.addTo(m); else m.removeLayer(geo.hyb); }
    googleAttribution();
  }
  let gAttrT;
  function googleAttribution() {
    clearTimeout(gAttrT);
    const m = geo.map; if (!m || geo.base !== geo.bases['구글 위성 (API)']) { if (geo.gAttr) { m.attributionControl.removeAttribution(geo.gAttr); geo.gAttr = ''; } return; }
    gAttrT = setTimeout(async () => {
      const b = m.getBounds();
      try {
        const r = await api('/api/tiles/google-attribution?z=' + Math.round(m.getZoom()) + '&north=' + b.getNorth() + '&south=' + b.getSouth() + '&east=' + b.getEast() + '&west=' + b.getWest());
        if (geo.gAttr) m.attributionControl.removeAttribution(geo.gAttr);
        geo.gAttr = 'Google' + (r.copyright ? ' · ' + esc(r.copyright) : ''); m.attributionControl.addAttribution(geo.gAttr);
      } catch (e) { /* 무시 */ }
    }, 400);
  }
  function syncGeoLayers() {
    const m = geo.map; if (!m) return;
    const tog = (layer, on) => { if (!layer) return; if (on) layer.addTo(m); else m.removeLayer(layer); };
    tog(geo.cad, layerOn('cadastre') && !layerOn('labels'));
    tog(geo.cadLbl, layerOn('labels'));
    tog(geo.bnd, layerOn('boundary'));
    updateMapNote();
  }
  function updateMapNote() {
    const m = geo.map; if (!m) return;
    let t = '';
    if (!geo.settings.has_key) t = '브이월드 키 없음';
    else if ((layerOn('cadastre') || layerOn('labels')) && m.getZoom() < (layerOn('labels') ? 16 : 15)) t = '확대하면 지적' + (layerOn('labels') ? '·지번' : '') + ' 표시';
    let n = $('#mapNote');
    if (!n) { n = document.createElement('div'); n.id = 'mapNote'; n.className = 'map-note'; $('#map').appendChild(n); }
    n.textContent = t; n.hidden = !t;
  }
  async function showGeo() {
    const el = $('#map'); show(el, true);
    try { await ensureMap(); } catch (e) { toast(e.message); return; }
    let pv = state.preview; const ep = mapEpsg();
    if (!pv.geo || pv.geo.epsg !== ep) {
      try {
        pv = await api('/api/jobs/' + state.id + '/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ boundary: state.sel.boundary, cadastre: [], jibun_text: [], epsg: ep }) });
        state.preview.geo = pv.geo;
      } catch (e) { toast(e.message); return; }
    }
    const G = state.preview.geo;
    geo.bnd.clearLayers(); geo.marks.clearLayers();
    const all = [];
    G.rings.forEach((r, i) => {
      const poly = L.polygon([r.pts].concat(r.holes || []), { color: '#E4572E', weight: 3, opacity: 1, fillColor: '#E4572E', fillOpacity: 0.08, lineJoin: 'round', smoothFactor: 1.5 });
      poly.bindTooltip('구역 ' + (i + 1) + ': ' + r.ha + 'ha', { sticky: true, direction: 'top' });
      poly.addTo(geo.bnd); all.push(...r.pts);
    });
    (G.lines || []).forEach((r) => {  // 열린 선 (운재로 등): 같은 색 점선
      L.polyline(r.pts, { color: '#E4572E', weight: 4, opacity: 1, dashArray: '8 6', lineJoin: 'round' })
        .bindTooltip('선 (' + r.layer + ')', { sticky: true, direction: 'top' }).addTo(geo.bnd);
      all.push(...r.pts);
    });
    syncGeoLayers();
    if (all.length && state.geoFitFor !== state.id) geo.pendingFit = { pts: all, id: state.id };
    geo.map.invalidateSize({ pan: false });
    fitPending(); requestAnimationFrame(fitPending); setTimeout(fitPending, 300);
    if (!state.epsg || ep !== state.epsg) {
      let n = $('#mapCrsNote');
      if (!n) { n = document.createElement('div'); n.id = 'mapCrsNote'; n.className = 'map-note map-note-b'; $('#map').appendChild(n); }
      n.hidden = false; n.textContent = 'EPSG:' + ep + (state.epsg ? ' (점검 결과 ' + state.epsg + ')' : ' (미점검)');
    } else { const n = $('#mapCrsNote'); if (n) n.hidden = true; }
  }
  // 경계에 맞춰 보기: 지도 칸이 실제 크기를 가진 뒤에만 (크기 0에서 맞추면 최대 확대로 가 버림)
  function fitPending() {
    const f = geo.pendingFit; const el = $('#map');
    if (!f || !geo.map || el.hidden || el.clientWidth < 80 || el.clientHeight < 80) return;
    geo.map.invalidateSize({ pan: false });
    geo.map.fitBounds(f.pts, { padding: [40, 40], maxZoom: 17, animate: false });
    state.geoFitFor = f.id; geo.pendingFit = null;
  }
  // 좌표계 후보 두 곳을 지도에 찍고 고르게 한다
  async function showMap(cands, chosen) {
    state.view = 'map';
    const el = $('#map'); show(el, true); show(svg, false); show($('#coord'), false); $('#baseWrap').hidden = false;
    try { await ensureMap(); } catch (e) { toast(e.message); return; }
    geo.marks.clearLayers();
    const pts = cands.map((c) => {
      const mk = L.marker([c.lat, c.lon], { title: 'EPSG:' + c.epsg }).addTo(geo.marks);
      mk.bindPopup('<b>EPSG:' + c.epsg + '</b><br>' + esc(c['이름']) + '<br><button type="button" data-pick="' + c.epsg + '">이 위치가 사업지입니다</button>');
      mk.on('popupopen', (ev) => { const bt = ev.popup.getElement().querySelector('button[data-pick]'); if (bt) bt.addEventListener('click', () => { geo.map.closePopup(); runCheck(c.epsg); }); });
      if (chosen === c.epsg) mk.openPopup();
      return [c.lat, c.lon];
    });
    setTimeout(() => { geo.map.invalidateSize(); geo.map.fitBounds(pts, { padding: [60, 60], maxZoom: 9 }); }, 50);
    toast('표시된 두 위치 중 실제 사업지를 눌러 고르세요.');
  }

  // ---------- 설정 ----------
  const dlg = $('#settings');
  $('#settingsBtn').addEventListener('click', async () => {
    $('#settingsMsg').textContent = '';
    if (!dlg.open) dlg.showModal();  // 창은 바로 띄우고 내용은 뒤이어 채움 (서버가 바쁠 때 눌러도 반응 없던 것)
    try { const s = await api('/api/settings'); $('#vdomain').value = s.domain || ''; $('#vkey').placeholder = s.has_key ? '저장됨 (끝자리 ' + s.key_tail + ')' : '브이월드에서 발급받은 키'; $('#kkey').placeholder = s.has_koneps ? '저장됨 (끝자리 ' + s.koneps_tail + ')' : '공공데이터포털에서 받은 일반 인증키'; } catch (e) { /* 서버가 없어도 창은 연다 */ }
    showConn();
  });
  // 연결된 서버 주소 (각 화면에서는 숨기고 여기서만 보여 줌)
  async function showConn() {
    const row = (k, c) => '<div><dt>' + k + '</dt><dd>' + (c && c.logged_in
      ? '<span class="set-on"><i class="st-dot" aria-hidden="true"></i>' + esc((c.url || '').replace(/^https?:\/\//, '')) + '</span>' +
        '<small>' + esc(((c.user || {}).display_name || (c.user || {}).username || '')) + (c.server_version ? ' · v' + esc(c.server_version) : '') + '</small>'
      : '<span class="set-off">연결 안 됨</span>') + '</dd></div>';
    const get = (u) => api(u).catch(() => null);
    const [b, p] = await Promise.all([get('/api/biz/status'), get('/api/photo/status')]);
    $('#setConn').innerHTML = row('산림사업 서버', b) + row('준공사진 서버', p);
  }
  // 배경지도 추가 (XYZ)
  let xyzDefaults = [];
  function xyzRow(b) {
    return '<div class="xyz-row"><input class="xn" aria-label="이름" placeholder="이름" value="' + esc(b.name || '') + '"><input class="xu" aria-label="주소" placeholder="https://.../{z}/{x}/{y}" spellcheck="false" value="' + esc(b.url || '') + '">' +
      '<input class="xz" aria-label="최대 확대" inputmode="numeric" title="최대 확대 단계" value="' + (b.maxzoom || 19) + '"><button class="mini" type="button" data-del>지우기</button></div>';
  }
  function renderXyz(items) {
    $('#xyzList').innerHTML = items.map(xyzRow).join('');
    $('#xyzList').querySelectorAll('button[data-del]').forEach((bt) => bt.addEventListener('click', () => bt.closest('.xyz-row').remove()));
  }
  function readXyz() { return [...document.querySelectorAll('#xyzList .xyz-row')].map((r) => ({ name: r.querySelector('.xn').value, url: r.querySelector('.xu').value, maxzoom: Number(r.querySelector('.xz').value) || 19 })).filter((b) => b.name.trim() || b.url.trim()); }
  $('#xyzAdd').addEventListener('click', () => { const items = readXyz(); items.push({}); renderXyz(items); });
  $('#xyzReset').addEventListener('click', () => renderXyz(xyzDefaults));
  $('#settingsBtn').addEventListener('click', async () => { try { const r = await api('/api/basemaps'); xyzDefaults = r.defaults; renderXyz(r.items); } catch (e) { /* 무시 */ } });
  function resetMap() {
    if (geo.map) { geo.map.remove(); Object.assign(geo, { map: null, base: null, bases: {}, cad: null, cadLbl: null, hyb: null, settings: null, gAttr: '' }); state.geoFitFor = null; if (state.view === 'map') applyView(); }
  }
  $('#saveKey').addEventListener('click', async () => {
    try { await api('/api/basemaps', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items: readXyz() }) }); }
    catch (e) { $('#settingsMsg').textContent = e.message; return; }
    const key = $('#vkey').value.trim(); const kk = $('#kkey').value.trim();
    if (!key && !kk) { $('#settingsMsg').textContent = '저장했습니다.'; resetMap(); return; }
    await api('/api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ vworld_key: key, vworld_domain: $('#vdomain').value, koneps_key: kk }) });
    $('#vkey').value = ''; $('#kkey').value = '';
    resetMap(); $('#settingsMsg').textContent = '저장했습니다. 연결 시험을 눌러 확인하세요.';
  });
  $('#testKey').addEventListener('click', async () => {
    $('#settingsMsg').textContent = '브이월드에 연결하는 중';
    const r = await api('/api/settings/test', { method: 'POST' });
    $('#settingsMsg').textContent = r.message;
  });
  // 어느 화면에서든 파일을 끌어다 놓으면: 엑셀 → 사업분석, 도면 → 경계추출 (창이 파일을 열어 버리지 않게)
  const isXls = (f) => /\.(xlsx|xlsm|xls)$/i.test(f.name);
  const isDwg = (f) => /\.(dwg|dxf)$/i.test(f.name);
  window.addEventListener('dragover', (e) => { if (!e.defaultPrevented) e.preventDefault(); });
  window.addEventListener('drop', (e) => {
    if (e.defaultPrevented) return;   // 화면 안 놓는 곳이 이미 처리함
    e.preventDefault();
    const fs = [...((e.dataTransfer && e.dataTransfer.files) || [])];
    if (!fs.length) return;
    const xs = fs.filter(isXls), ds = fs.filter(isDwg);
    if (xs.length) { location.hash = '#/analysis'; uploadDesign(xs); }
    else if (ds.length) { location.hash = '#/boundary'; openFiles(ds); }
    else toast('설계서(엑셀)나 도면(DWG·DXF)만 넣을 수 있습니다: ' + fs.map((f) => f.name).join(', '));
  });
  route();
})();

// 윈도우 프로그램 창 안에서: GPX·DXF·zip 저장 링크는 프로그램 저장 창으로 (확장자를 꼭 붙임 — 창 기본 내려받기는
// 이름을 바꾸면 확장자 없이 저장되던 것)
document.addEventListener('click', async (e) => {
  const a = e.target.closest && e.target.closest('a[download][href]');
  const api = window.pywebview && window.pywebview.api;
  if (!a || !api || !api.save_url || a.getAttribute('href') === '#') return;
  const u = new URL(a.href, location.href);
  if (u.origin !== location.origin) return;
  const m = decodeURIComponent(u.pathname).match(/\.(gpx|dxf|zip)$/i);
  const ext = m ? m[1].toLowerCase() : (/\/zip$/.test(u.pathname) ? 'zip' : '');
  if (!ext) return;
  e.preventDefault();
  const name = m ? decodeURIComponent(u.pathname.split('/').pop()) : (a.getAttribute('download') || '결과') ;
  const label = { gpx: 'GPX 파일', dxf: 'DXF 도면', zip: '압축 파일' }[ext];
  try {
    const r = await api.save_url(u.pathname + u.search, name.replace(/\.(gpx|dxf|zip)$/i, '') + '.' + ext, ext, label);
    if (r && r.ok && window.forestToast) window.forestToast('저장했습니다: ' + r.name);
    else if (r && r.error) alert('저장하지 못했습니다: ' + r.error);
  } catch (err) { alert('저장하지 못했습니다: ' + err); }
}, true);

// 윈도우 프로그램 창 안에서: 바깥 인터넷 주소는 크롬으로, '새 창' 링크(보고서·사진)는 프로그램 창으로 연다
document.addEventListener('click', (e) => {
  const a = e.target.closest && e.target.closest('a[href]');
  if (!a || !(window.pywebview && window.pywebview.api) || a.hasAttribute('download')) return;
  const outside = /^https?:/i.test(a.href) && new URL(a.href).origin !== location.origin;
  if (!outside && a.target !== '_blank') return;
  e.preventDefault();
  window.pywebview.api.open_window(a.href, (a.textContent || '').trim());
});
