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
  function toast(msg) {
    const t = $('#toast'); t.textContent = msg; t.dataset.show = 'true';
    clearTimeout(toastT); toastT = setTimeout(() => { t.dataset.show = 'false'; }, 3200);
  }
  async function api(path, opts) {
    const r = await fetch(path, opts);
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
    state.report = null; state.preview = null;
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
      '<p class="also">인쇄 화면 안에 있는 레이어는 추천 순위를 높였습니다. 배치 그림과 비교해서 경계를 고르세요.</p></section>' : '';
    const items = ringLayers.map((l) => {
      const on = state.sel.boundary.includes(l.name);
      const hint = state.info.suggest.boundary.includes(l.name) ? '<span class="hint">추천</span> ' : '';
      return '<li><label><input type="checkbox" data-b="' + esc(l.name) + '"' + (on ? ' checked' : '') + '>' +
        '<span class="name">' + hint + esc(l.name) + (l.printed === '꺼짐' ? ' <span class="state">(인쇄 안 됨)</span>' : (l.printed && !l.printed.startsWith('0/') ? ' <span class="hint">인쇄 화면 안</span>' : '')) + '</span><span class="meta num">' + l.rings + '개 ' + l.ha + 'ha</span></label></li>';
    }).join('');
    panel.innerHTML =
      '<section class="sec"><div class="sec-head"><h3>사업대상지 경계</h3></div>' +
      '<p class="also">닫힌 도형이 있는 레이어입니다. 경계가 그려진 레이어를 모두 고르세요.</p>' +
      '<ul class="layers">' + items + '</ul><p class="also" id="pickNote"></p></section>' + layHtml +
      '<section class="sec"><div class="sec-head"><h3>지번 대조에 쓸 레이어</h3></div>' +
      '<label class="field">도면 속 지적선<select id="selCad">' + layerOptions(ringLayers.slice().sort((a, b) => b.rings - a.rings), state.sel.cadastre) + '</select></label>' +
      '<label class="field">지번 문자<select id="selJib">' + layerOptions(textLayers, state.sel.jibun_text) + '</select></label>' +
      '<label class="field">설계 대상지적 (지번 목록, 있으면)<select id="selDes">' + layerOptions(textLayers, state.sel.design) + '</select></label>' +
      '</section>' +
      '<section class="sec"><label class="check"><input type="checkbox" id="wpt"' + (state.waypoints ? ' checked' : '') + '>GPX 에 지번 위치(웨이포인트) 넣기</label>' +
      '<button class="primary" type="button" id="runBtn">점검 실행</button>' +
      '<p class="also">DXF 2007 저장, 원도면 대조, 좌표계 판정, 지번 위치 대조를 차례로 합니다.</p></section>';
    panel.querySelectorAll('input[data-b]').forEach((c) => c.addEventListener('change', () => {
      state.sel.boundary = [...panel.querySelectorAll('input[data-b]:checked')].map((x) => x.dataset.b);
      refreshPreview();
    }));
    const bindSel = (id, key) => $(id).addEventListener('change', (e) => { state.sel[key] = e.target.value ? [e.target.value] : []; refreshPreview(); });
    bindSel('#selCad', 'cadastre'); bindSel('#selJib', 'jibun_text'); bindSel('#selDes', 'design');
    $('#runBtn').addEventListener('click', () => runCheck());
    panel.querySelectorAll('button[data-lay]').forEach((b) => b.addEventListener('click', () => showSheet(+b.dataset.lay)));
    $('#wpt').addEventListener('change', (e) => { state.waypoints = e.target.checked; });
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
      if (note) note.textContent = pv.rings.length ? '구역 ' + pv.rings.length + '개, 사업면적 ' + pv.total_ha + 'ha' : '이 레이어에는 닫힌 경계가 없습니다.';
      setStep('pick', pv.rings.length ? 'done' : 'todo', pv.rings.length ? state.sel.boundary.join(', ') + ', ' + pv.rings.length + '개 구역' : '레이어 선택');
    } catch (e) { toast(e.message); }
  }

  function draw(pv) {
    show($('#map'), false); show($('#sheet'), false);
    svg.innerHTML = '';
    if (!pv.rings.length) { show(svg, false); return; }
    const [x0, y0, x1, y1] = pv.view;
    const w = x1 - x0, h = y1 - y0;
    svg.setAttribute('viewBox', x0 + ' ' + (-y1) + ' ' + w + ' ' + h);
    svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
    const pts = (a) => a.map((p) => p[0] + ',' + (-p[1])).join(' ');
    const g = (name) => { const e = document.createElementNS(NS, 'g'); e.setAttribute('class', 'layer'); e.dataset.name = name; svg.appendChild(e); return e; };
    const gc = g('cadastre');
    pv.parcels.forEach((p) => { const e = document.createElementNS(NS, 'polygon'); e.setAttribute('points', pts(p)); e.setAttribute('class', 'parcel'); gc.appendChild(e); });
    const gl = g('labels');
    const fs = Math.max(w, h) / 90;
    pv.labels.forEach((l) => { const t = document.createElementNS(NS, 'text'); t.setAttribute('x', l.x); t.setAttribute('y', -l.y); t.setAttribute('font-size', fs); t.setAttribute('class', 'label'); t.textContent = l.t; gl.appendChild(t); });
    const gb = g('boundary');
    pv.rings.forEach((r, i) => {
      const e = document.createElementNS(NS, 'polygon');
      e.setAttribute('points', pts(r.pts)); e.setAttribute('class', 'bnd drawing'); e.setAttribute('pathLength', '1');
      e.style.animationDelay = Math.min(i * 60, 600) + 'ms';
      e.style.strokeWidth = (Math.max(w, h) / 320).toFixed(3); // 도면 단위 굵기 (선 그리기 애니메이션과 함께 쓰려고)
      const t = document.createElementNS(NS, 'title'); t.textContent = '구역 ' + (i + 1) + ': ' + r.ha + 'ha (' + r.layer + ')'; e.appendChild(t);
      gb.appendChild(e);
    });
    document.querySelectorAll('.seg button').forEach((b) => { const L = svg.querySelector('.layer[data-name="' + b.dataset.layer + '"]'); if (L) L.dataset.hidden = String(b.getAttribute('aria-pressed') !== 'true'); });
    show(svg, true);
    const c = $('#coord');
    c.innerHTML = '<span>동 <span class="num">' + Math.round((x0 + x1) / 2).toLocaleString() + '</span></span><span>북 <span class="num">' + Math.round((y0 + y1) / 2).toLocaleString() + '</span></span><span>폭 <span class="num">' + Math.round(w).toLocaleString() + 'm</span></span>';
    show(c, true);
  }
  document.querySelectorAll('.seg button').forEach((b) => b.addEventListener('click', () => {
    const on = b.getAttribute('aria-pressed') !== 'true';
    b.setAttribute('aria-pressed', String(on));
    const L = svg.querySelector('.layer[data-name="' + b.dataset.layer + '"]');
    if (L) L.dataset.hidden = String(!on);
  }));

  // ---------- 3~6. 점검 ----------
  async function runCheck(epsg) {
    const name = $('#pname').value.trim();
    if (!name) { $('#pname').focus(); toast('사업명을 먼저 입력하세요. GPX 파일 이름이 됩니다.'); return; }
    if (!state.sel.boundary.length) { toast('경계 레이어를 고르세요.'); return; }
    const btn = $('#runBtn'); if (btn) { btn.disabled = true; btn.textContent = '점검 중'; }
    try {
      const rep = await api('/api/jobs/' + state.id + '/run', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project: name, boundary: state.sel.boundary, cadastre: state.sel.cadastre, jibun_text: state.sel.jibun_text, design: state.sel.design, epsg: epsg || null, waypoints: state.waypoints }) });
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
      '<p class="why">' + (crs['확정'] ? '다른 좌표계로 바꾸려면 위에서 고르세요.' : '근거가 부족합니다. 지도에서 사업지에 놓인 쪽을 골라 주세요.') + '</p>' +
      '<button class="ghost" type="button" id="showMap">지도에서 두 후보 위치 보기</button></section>';

    const tbl = (list) => '<table class="jibun"><thead><tr><th>지번</th><th>사업면적</th><th>판정</th></tr></thead><tbody>' +
      list.map((r) => { const bad = ['위치 불일치', '지번 외 침범', '지번 문자 없음', '걸침 확인 필요'].includes(r['판정']);
        return '<tr><td>' + esc(r['지번']) + '</td><td class="num" title="' + r['사업면적㎡'] + '㎡">' + esc(r['사업면적']) + '</td><td class="' + (bad ? 'chk">! ' : 'okc">✓ ') + esc(r['판정']) + '</td></tr>'; }).join('') + '</tbody></table>';
    const jt = rep['지번표'] || {};
    if (jt['브이월드'] || jt['도면']) {
      h += '<section class="sec"><div class="sec-head"><h3>지번 위치 대조</h3><span class="verdict ' + (nbad ? 'check">! ' + nbad + '곳 확인' : 'pass">✓ 일치') + '</span></div>';
      if (jt['브이월드']) h += '<p class="also">브이월드 실제 지적 기준</p>' + tbl(jt['브이월드']);
      if (jt['도면']) h += '<p class="also">도면 속 지적 기준' + (jt['생략'] ? ', 1㎡ 미만 접촉 ' + jt['생략'] + '곳 생략' : '') + '</p>' + tbl(jt['도면']);
      h += '<p class="also">필지 일부만 사업하는 것은 정상입니다. 설계 지번 위에 경계가 있는지만 봅니다.</p></section>';
    }

    if ((rep['경고'] || []).length) h += '<section class="sec"><div class="sec-head"><h3>확인 필요</h3></div><ul class="warns">' + rep['경고'].map((w) => '<li>' + esc(w) + '</li>').join('') + '</ul></section>';

    h += '<section class="sec"><div class="sec-head"><h3>GPX 받기</h3></div>';
    if (rep.GPX) {
      const base = '/api/jobs/' + state.id + '/file/';
      h += '<div class="file">파일명<span class="num">' + esc(rep.GPX) + '</span>트랙 ' + (rep['GPX 트랙'] || b['구역 수']) + '개, WGS84</div>' +
        '<a class="primary" href="' + base + encodeURIComponent(rep.GPX) + '" download>GPX 저장</a>' +
        '<div class="links"><a href="' + base + encodeURIComponent(rep.DXF) + '" download>경계 DXF 2007 저장</a>' +
        (rep['보고서'] ? '<a href="' + base + encodeURIComponent(rep['보고서']) + '" target="_blank" rel="noopener">점검 보고서 열기 (인쇄, PDF 저장)</a>' : '') +
        '<a href="/api/jobs/' + state.id + '/zip" download>GPX, DXF, 점검 보고서 한꺼번에 저장 (zip)</a></div>' +
        (rep['웨이포인트'] != null ? '<p class="also">지번 웨이포인트 ' + rep['웨이포인트'] + '개 포함</p>' : '') +
        '<p class="also">사업명을 바꿨다면 점검을 다시 실행하세요.</p><button class="ghost" type="button" id="rerun">다시 실행</button>';
    } else {
      h += '<p class="also">좌표계를 고르면 GPX 를 만듭니다.</p>';
    }
    h += '</section>';
    panel.innerHTML = h;
    panel.scrollTop = 0;
    addBackToBatch();
    $('#backPick').addEventListener('click', () => { renderPick(); refreshPreview(); current('pick'); });
    panel.querySelectorAll('.crs button').forEach((bt) => bt.addEventListener('click', () => runCheck(Number(bt.dataset.epsg))));
    $('#showMap').addEventListener('click', () => showMap(cands, crs.epsg));
    const rr = $('#rerun'); if (rr) rr.addEventListener('click', () => runCheck(crs.epsg));
    if (!crs['확정']) showMap(cands, null);
    else if (state.preview) draw(state.preview);
  }

  // ---------- 배치 그림 ----------
  function showSheet(i) {
    const box = $('#sheet');
    if (i < 0) { show(box, false); if (state.preview) draw(state.preview); return; }
    show(svg, false); show($('#map'), false); show($('#coord'), false); show(box, true);
    const img = $('#sheetImg');
    $('#sheetMsg').textContent = '배치 그림을 그리는 중 (큰 도면은 1분 정도 걸립니다)';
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
      '<p class="also">도면 ' + n + '개를 한 표에서 처리합니다. 경계 레이어와 사업명을 확인한 뒤 전체 점검을 누르세요. 좌표계를 정하지 못한 도면은 표에서 5174/5186 을 고르면 됩니다.</p>' +
      '<label class="check"><input type="checkbox" id="wptB"' + (state.waypoints ? ' checked' : '') + '>GPX 에 지번 위치(웨이포인트) 넣기</label>' +
      '<button class="primary" type="button" id="runAll">전체 점검</button>' +
      '<div class="links"><a id="batchZip" href="#" download hidden>전체 결과 한꺼번에 저장 (zip)</a></div>' +
      '<p class="also">자세히를 누르면 그 도면만 미리보기와 함께 확인하고 고칠 수 있습니다.</p></section>';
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
        body: JSON.stringify({ project: r.name.trim(), boundary: r.sel.boundary, cadastre: r.sel.cadastre, jibun_text: r.sel.jibun_text, design: r.sel.design, epsg: epsg || null, waypoints: state.waypoints }) });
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

  // ---------- 좌표계 후보 지도 (Leaflet, 필요할 때만 불러옴) ----------
  let leafletReady;
  function loadLeaflet() {
    if (leafletReady) return leafletReady;
    leafletReady = new Promise((res, rej) => {
      const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'; document.head.appendChild(css);
      const s = document.createElement('script'); s.src = 'https://unpkg.com/leaflet@1.9.4/dist/leaflet.js'; s.onload = res; s.onerror = () => rej(new Error('지도 라이브러리를 불러오지 못했습니다.')); document.head.appendChild(s);
    });
    return leafletReady;
  }
  let map;
  async function showMap(cands, chosen) {
    try { await loadLeaflet(); } catch (e) { toast(e.message); return; }
    const el = $('#map'); show(el, true); show(svg, false); show($('#coord'), false);
    if (!map) {
      map = L.map(el, { zoomControl: true });
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 18, attribution: '&copy; OpenStreetMap' }).addTo(map);
    }
    map.eachLayer((l) => { if (l instanceof L.Marker) map.removeLayer(l); });
    const pts = cands.map((c) => {
      const m = L.marker([c.lat, c.lon], { title: 'EPSG:' + c.epsg }).addTo(map);
      m.bindPopup('<b>EPSG:' + c.epsg + '</b><br>' + esc(c['이름']) + '<br><button type="button" data-pick="' + c.epsg + '">이 위치가 사업지입니다</button>');
      m.on('popupopen', (ev) => { const bt = ev.popup.getElement().querySelector('button[data-pick]'); if (bt) bt.addEventListener('click', () => { map.closePopup(); runCheck(c.epsg); }); });
      if (chosen === c.epsg) m.openPopup();
      return [c.lat, c.lon];
    });
    setTimeout(() => { map.invalidateSize(); map.fitBounds(pts, { padding: [60, 60], maxZoom: 9 }); }, 50);
    toast('표시된 두 위치 중 실제 사업지를 눌러 고르세요.');
  }

  // ---------- 설정 ----------
  const dlg = $('#settings');
  $('#settingsBtn').addEventListener('click', async () => {
    try { const s = await api('/api/settings'); $('#vdomain').value = s.domain || ''; $('#vkey').placeholder = s.has_key ? '저장됨 (끝자리 ' + s.key_tail + ')' : '브이월드에서 발급받은 키'; } catch (e) { /* 서버가 없어도 창은 연다 */ }
    $('#settingsMsg').textContent = '';
    dlg.showModal();
  });
  $('#saveKey').addEventListener('click', async () => {
    const key = $('#vkey').value.trim();
    if (!key) { $('#settingsMsg').textContent = '키를 입력하세요.'; return; }
    await api('/api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ vworld_key: key, vworld_domain: $('#vdomain').value }) });
    $('#vkey').value = ''; $('#settingsMsg').textContent = '저장했습니다. 연결 시험을 눌러 확인하세요.';
  });
  $('#testKey').addEventListener('click', async () => {
    $('#settingsMsg').textContent = '브이월드에 연결하는 중';
    const r = await api('/api/settings/test', { method: 'POST' });
    $('#settingsMsg').textContent = r.message;
  });
})();
