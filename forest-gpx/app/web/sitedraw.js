// 현장관리 › 도면: 경계추출이 사업에 저장한 도면을 골라 근로자 폰 지도에 겹쳐 보이게 (그림 조각 / 선·글자)
(function () {
  'use strict';
  const PALETTE = ['#FFD60A', '#FF3B30', '#0A84FF', '#30D158', '#C6FF00', '#FF9F0A', '#BF5AF2', '#FF2D95', '#64D2FF', '#FFFFFF', '#111111', '#8E8E93'];
  const WIDTHS = [['thin', '가늘게'], ['normal', '보통'], ['bold', '굵게']];
  const EPSG = [[5186, '중부원점 (EPSG:5186)'], [5185, '서부원점 (EPSG:5185)'], [5187, '동부원점 (EPSG:5187)'], [5188, '동해원점 (EPSG:5188)'],
    [5174, '옛 중부원점 Bessel (EPSG:5174)'], [5173, '옛 서부원점 Bessel (EPSG:5173)'], [5176, '옛 동부원점 Bessel (EPSG:5176)'], [5179, 'UTM-K (EPSG:5179)']];
  const W = { pid: '', list: [], cur: null, ed: null, map: null, prev: null, runs: {} };
  let A;  // site.js 가 넘겨 준 도구 {call, esc, onErr, toast, projects, mapLayers}
  const $ = (s, el) => (el || document).querySelector(s);
  const json = (method, data) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data || {}) });
  const enc = encodeURIComponent;

  function render(el, api) {
    A = api;
    if (!W.pid || !A.projects.some((p) => p.id === W.pid)) W.pid = api.pid || (A.projects[0] || {}).id || '';
    el.innerHTML = '<div class="st-split"><div><div class="st-plist" id="sdP"></div><div class="st-plist sd-dl" id="sdL"></div></div><div class="st-pmain" id="sdM"></div></div>';
    $('#sdP').innerHTML = '<div class="st-ph"><b>사업 ' + A.projects.length + '개</b></div>' +
      (A.projects.length ? A.projects.map((p) => '<button type="button" class="st-pitem" data-p="' + A.esc(p.id) + '" aria-current="' + (p.id === W.pid) + '"><b>' + A.esc(p.name) + '</b></button>').join('')
        : '<p class="st-empty">사업이 없습니다.</p>');
    $('#sdP').querySelectorAll('[data-p]').forEach((b) => b.addEventListener('click', () => { W.pid = b.dataset.p; W.ed = null; render(el, api); }));
    loadList();
  }

  async function loadList() {
    const L1 = $('#sdL');
    if (!W.pid) { L1.innerHTML = ''; return; }
    try { W.list = (await A.call('/api/site/projects/' + enc(W.pid) + '/drawings')).drawings || []; } catch (e) {
      L1.innerHTML = '<p class="st-empty">' + A.esc(e.status === 404 ? 'NAS 서버를 0.5.0 으로 바꿔야 폰 도면을 쓸 수 있습니다' : e.message) + '</p>'; return;
    }
    const run = (d) => Object.values(W.runs).find((r) => r.drawing_id === d.id && r.state === 'running');
    L1.innerHTML = '<div class="st-ph"><b>폰 도면 ' + W.list.length + '개</b><button type="button" class="btn line sm" id="sdAdd">+ 저장된 도면에서 고르기</button></div>' +
      W.list.map((d) => {
        const r = run(d);
        return '<button type="button" class="st-pitem" data-d="' + d.id + '" aria-current="' + (!!W.ed && W.ed.id === d.id) + '"><b>' + A.esc(d.name) + '</b>' +
          '<span class="facts">' + (d.mode === 'vector' ? '선·글자' : '그림 조각') + ' · 레이어 ' + d.layers.filter((l) => l.on).length + '개 · 허용 ' + d.workers.length + '명' +
          (d.version ? ' · 폰에 보임' : ' · 아직 안 올림') + '</span>' + (r ? '<span class="sd-prog"><i style="width:' + r.pct + '%"></i></span><span class="facts">' + A.esc(r.msg) + ' ' + r.pct + '%</span>' : '') + '</button>';
      }).join('') + (W.list.length ? '' : '<p class="st-empty">아직 폰 도면이 없습니다</p>');
    $('#sdAdd').addEventListener('click', pickSaved);
    L1.querySelectorAll('[data-d]').forEach((b) => b.addEventListener('click', () => editExisting(+b.dataset.d)));
    if (!W.ed) $('#sdM').innerHTML = '<p class="st-empty">왼쪽에서 폰 도면을 고르거나, <b>저장된 도면에서 고르기</b>로 새로 만드세요.<br>도면은 <a href="#/boundary">경계추출</a>에서 열고 <b>사업에 저장</b>하면 여기에 나옵니다.</p>';
  }

  async function pickSaved() {
    const M = $('#sdM');
    M.innerHTML = '<p class="st-empty">이 사업에 저장된 도면을 찾는 중…</p>';
    let got;
    try { got = (await A.call('/api/drawing/saved?pid=' + enc(W.pid))).drawings; } catch (e) { M.innerHTML = ''; return A.onErr(e); }
    if (!got.length) {
      M.innerHTML = '<p class="st-empty">이 사업에 저장된 도면이 없습니다.<br><a class="btn pri" href="#/boundary">경계추출에서 도면 열기</a><br><span class="facts">경계추출에서 도면을 열고 점검한 뒤 <b>사업에 저장</b>하면 원본 도면도 함께 저장됩니다.</span></p>';
      return;
    }
    M.innerHTML = '<h2 class="st-h">저장된 도면</h2><p class="facts">경계추출에서 사업에 저장한 도면입니다. 고르면 도면을 받아 엽니다 (큰 도면은 몇 분).</p>' +
      got.map((d) => '<button type="button" class="st-pitem sd-saved" data-f="' + d.fid + '"><b>' + A.esc(d.name) + '</b><span class="facts">' +
        (d.epsg ? '좌표계 EPSG:' + d.epsg : '좌표계 판정 보류 — 열고 나서 고르세요') + '</span></button>').join('');
    M.querySelectorAll('[data-f]').forEach((b) => b.addEventListener('click', () => openSaved(+b.dataset.f, b.querySelector('b').textContent)));
  }

  async function openSaved(fid, name, keep) {
    const M = $('#sdM');
    M.innerHTML = '<p class="st-empty">도면을 받아 여는 중… (DWG 는 DXF 로 바꾸는 데 시간이 걸립니다)</p>';
    let r;
    try { r = await A.call('/api/drawing/open', json('POST', { pid: W.pid, fid })); } catch (e) { M.innerHTML = ''; return A.onErr(e); }
    const old = keep ? Object.fromEntries(keep.layers.map((l) => [l.key, l])) : {};
    W.ed = keep ? Object.assign(keep, { job: r.job, epsg: keep.epsg || r.epsg }) : {
      id: null, job: r.job, name: name.replace(/\.(dwg|dxf)$/i, ''), mode: 'tiles', epsg: r.epsg, workers: [], source: r.source,
    };
    W.ed.layers = r.layers.map((l) => {
      const o = old[l.key];
      return { key: l.key, name: o ? o.name : l.name, color: o && o.color !== l.color ? o.color : '', orig: l.color, width: o ? o.width : 'normal', on: o ? o.on : l.on, count: l.count };
    });
    W.ed.fonts = r.fonts || [];
    W.ed.crs = r.crs_summary || '';
    W.prev = r.preview;
    editor();
  }

  function editExisting(id) {
    const d = W.list.find((x) => x.id === id);
    if (!d) return;
    W.ed = { id: d.id, job: null, name: d.name, mode: d.mode, epsg: null, workers: d.workers.slice(), source: d.source, fonts: [], crs: '',
      layers: d.layers.map((l) => ({ key: l.key, name: l.name, color: l.color, orig: l.color, width: l.width || 'normal', on: l.on, count: null })) };
    W.prev = null;
    loadList();
    editor();
  }

  async function editor() {
    const e = W.ed, M = $('#sdM');
    let asg = [];
    try { asg = await A.call('/api/site/projects/' + enc(W.pid) + '/assignments'); } catch (er) { A.onErr(er); }
    const mode = (k, t, s) => '<button type="button" data-mode="' + k + '" aria-pressed="' + (e.mode === k) + '">' + t + '<small>' + s + '</small></button>';
    M.innerHTML = '<div class="sd-hd"><div><h2 class="st-h"><input class="sd-name" id="sdName" maxlength="80" value="' + A.esc(e.name) + '" aria-label="도면 이름"></h2>' +
      '<p class="facts">허용한 근로자의 폰 지도에 \'도면\' 버튼이 생기고, 켜면 위성 위에 이 도면이 겹쳐 보입니다.</p></div>' +
      '<div><div class="sd-seglbl">폰에 보내는 방식</div><div class="sd-seg">' + mode('tiles', '그림 조각', '굴림체·해치 그대로') + mode('vector', '선·글자', '확대해도 또렷·가벼움') + '</div></div></div>' +
      '<div class="sd-grid"><div class="sd-map" id="sdMap"><div class="sd-badge" id="sdBadge"></div></div><div class="sd-panel">' +
      '<div class="sd-sec"><h3>폰에 보낼 레이어 <small>색 네모 = 색 바꾸기 · 이름 고치기</small></h3><div id="sdLay"></div></div>' +
      (e.fonts.length ? '<div class="sd-warn">글꼴 ' + e.fonts.length + '개를 굴림체로 바꿔 그립니다: ' + A.esc(e.fonts.join(', ')) + ' (이 PC 에 없음)</div>' : '') +
      '<div class="sd-sec"><h3>볼 수 있는 근로자 <small>이 사업 배정 ' + asg.length + '명</small></h3>' +
      (asg.length ? asg.map((a) => '<label class="sd-row"><input type="checkbox" data-w="' + a.worker_id + '"' + (e.workers.includes(a.worker_id) ? ' checked' : '') + '>' + A.esc(a.name) + '<span class="sd-n">' + A.esc(a.phone || '') + '</span></label>').join('')
        : '<p class="facts">이 사업에 배정된 근로자가 없습니다. 배정 탭에서 먼저 배정하세요.</p>') + '</div>' +
      '<div class="sd-acts">' + (e.id ? '<button type="button" class="btn line" id="sdDel">도면 지우기</button>' : '') +
      (e.id && !e.job ? '<button type="button" class="btn line" id="sdOpen">원본 열어 미리보기</button>' : '') +
      '<button type="button" class="btn pri" id="sdSave">저장 (폰에 반영)</button></div></div></div>';
    layers();
    M.querySelectorAll('[data-mode]').forEach((b) => b.addEventListener('click', () => { e.mode = b.dataset.mode; M.querySelectorAll('[data-mode]').forEach((x) => x.setAttribute('aria-pressed', x === b)); }));
    $('#sdName').addEventListener('input', (ev) => { e.name = ev.target.value; });
    M.querySelectorAll('[data-w]').forEach((c) => c.addEventListener('change', () => {
      const id = +c.dataset.w; e.workers = c.checked ? e.workers.concat(id) : e.workers.filter((x) => x !== id);
    }));
    $('#sdSave').addEventListener('click', save);
    if ($('#sdDel')) $('#sdDel').addEventListener('click', del);
    if ($('#sdOpen')) $('#sdOpen').addEventListener('click', () => openSaved(e.source.fid, e.name, e));
    await map();
  }

  function layers() {
    const e = W.ed;
    $('#sdLay').innerHTML = e.layers.map((l, i) => '<div class="sd-row' + (l.on ? '' : ' off') + '"><input type="checkbox" data-on="' + i + '"' + (l.on ? ' checked' : '') + ' aria-label="' + A.esc(l.key) + ' 보내기">' +
      '<button type="button" class="sd-sw" data-c="' + i + '" style="background:' + A.esc(l.color || l.orig || '#FFFFFF') + '" aria-label="색 바꾸기"></button>' +
      '<input class="sd-ln" data-n="' + i + '" maxlength="40" value="' + A.esc(l.name) + '" title="도면 레이어: ' + A.esc(l.key) + '">' +
      '<span class="sd-n">' + (l.count == null ? '' : l.count.toLocaleString()) + '</span></div>').join('');
    const box = $('#sdLay');
    box.querySelectorAll('[data-on]').forEach((c) => c.addEventListener('change', () => { e.layers[+c.dataset.on].on = c.checked; layers(); drawPreview(); }));
    box.querySelectorAll('[data-n]').forEach((c) => c.addEventListener('input', () => { e.layers[+c.dataset.n].name = c.value; }));
    box.querySelectorAll('[data-c]').forEach((b) => b.addEventListener('click', (ev) => { ev.stopPropagation(); palette(+b.dataset.c, b); }));
  }

  function palette(i, anchor) {
    document.querySelectorAll('.sd-pop').forEach((p) => p.remove());
    const l = W.ed.layers[i];
    const cur = l.color || l.orig;
    const pop = document.createElement('div');
    pop.className = 'sd-pop';
    pop.innerHTML = '<b>' + A.esc(l.name) + '</b> 색<div class="sd-sws">' + PALETTE.map((c) => '<button type="button" data-col="' + c + '" style="background:' + c + '" aria-pressed="' + (c === cur) + '" aria-label="' + c + '"></button>').join('') + '</div>' +
      '<div class="sd-w">선 굵기 ' + WIDTHS.map(([k, t]) => '<button type="button" data-wd="' + k + '" aria-pressed="' + (l.width === k) + '">' + t + '</button>').join('') + '</div>' +
      '<button type="button" class="sd-orig" data-col="">원래 도면 색으로 되돌리기</button>';
    anchor.closest('.sd-panel').appendChild(pop);
    pop.style.top = (anchor.getBoundingClientRect().bottom - anchor.closest('.sd-panel').getBoundingClientRect().top + 6) + 'px';
    pop.querySelectorAll('[data-col]').forEach((b) => b.addEventListener('click', () => { l.color = b.dataset.col; pop.remove(); layers(); drawPreview(); }));
    pop.querySelectorAll('[data-wd]').forEach((b) => b.addEventListener('click', () => { l.width = b.dataset.wd; pop.querySelectorAll('[data-wd]').forEach((x) => x.setAttribute('aria-pressed', x === b)); drawPreview(); }));
    setTimeout(() => document.addEventListener('click', function off(ev) { if (!pop.contains(ev.target)) { pop.remove(); document.removeEventListener('click', off); } }), 0);
  }

  async function map() {
    const el = $('#sdMap');
    const m = L.map(el, { zoomControl: false, zoomSnap: 0.25, maxZoom: 21, minZoom: 6, keyboard: false });
    m.attributionControl.setPrefix(false);
    L.control.zoom({ position: 'bottomright' }).addTo(m);
    let S = {}; try { S = await A.fx().api('/api/settings'); } catch (er) { /* 무시 */ }
    const ly = await A.fx().mapLayers(S);
    const bn = Object.keys(ly.bases).find((n) => /구글 위성 \(XYZ\)/.test(n)) || Object.keys(ly.bases)[0];  // 위성은 구글 XYZ (사용자 지시)
    if (ly.bases[bn]) ly.bases[bn].addTo(m);
    m.setView([37.9, 127.6], 9);
    W.map = m;
    badge();
    drawPreview(true);
  }

  function badge() {
    const e = W.ed;
    const opts = EPSG.map(([k, t]) => '<option value="' + k + '"' + (k === e.epsg ? ' selected' : '') + '>' + t + '</option>').join('');
    $('#sdBadge').innerHTML = e.job
      ? '좌표계 <select id="sdEpsg">' + (e.epsg ? '' : '<option value="">고르세요 (경계추출 판정 보류)</option>') + opts + '</select>' +
        '<br><span class="facts">' + (e.crs ? '경계추출 판정: ' + A.esc(e.crs) + ' · ' : '') + '위성 위치에 맞는지 확인하세요</span>'
      : '미리보기는 <b>원본 열어 미리보기</b>를 누르면 보입니다';
    const s = $('#sdEpsg');
    if (s) s.addEventListener('change', async () => {
      e.epsg = +s.value || null;
      if (!e.epsg) return;
      try { W.prev = (await A.call('/api/drawing/' + enc(e.job) + '/preview', json('POST', { epsg: e.epsg }))).preview; } catch (er) { return A.onErr(er); }
      drawPreview(true);
    });
  }

  function drawPreview(fit) {
    if (!W.map) return;
    if (W.prevLayer) W.map.removeLayer(W.prevLayer);
    W.prevLayer = null;
    if (!W.prev) return;
    const st = Object.fromEntries(W.ed.layers.map((l) => [l.key, l]));
    const wpx = { thin: 1, normal: 2, bold: 3.5 };
    W.prevLayer = L.geoJSON(W.prev, {
      filter: (f) => (st[f.properties.layer] || {}).on,
      style: (f) => { const l = st[f.properties.layer]; const c = l.color || l.orig || '#FFFFFF'; return { color: c, weight: wpx[l.width] || 2, fillColor: c, fillOpacity: f.properties.kind === 'area' ? 0.2 : 0 }; },
      pointToLayer: (f, ll) => { const l = st[f.properties.layer]; return L.marker(ll, { interactive: false, icon: L.divIcon({ className: 'sd-tx', html: '<span style="color:' + A.esc(l.color || l.orig || '#fff') + '">' + A.esc(f.properties.text).replace(/\n/g, '<br>') + '</span>', iconSize: null }) }); },
    }).addTo(W.map);
    if (fit && W.prevLayer.getBounds().isValid()) W.map.fitBounds(W.prevLayer.getBounds(), { padding: [20, 20] });
  }

  async function save() {
    const e = W.ed;
    if (e.job && !e.epsg) return A.toast('좌표계를 먼저 고르세요');
    const body = { job: e.job, pid: W.pid, drawing_id: e.id, name: (e.name || '').trim() || '도면', mode: e.mode, epsg: e.epsg || null,
      styles: e.layers.map((l) => ({ key: l.key, name: (l.name || '').trim() || l.key, color: l.color && l.color === l.orig && !PALETTE.includes(l.color) ? '' : l.color, width: l.width, on: l.on })),
      worker_ids: e.workers };
    let run;
    try { run = (await A.call('/api/drawing/publish', json('POST', body))).run; } catch (er) { return A.onErr(er); }
    W.runs[run] = { drawing_id: e.id, state: 'running', pct: 0, msg: '준비 중' };
    A.toast('만들어 올리는 중입니다. 다른 일을 해도 됩니다');
    poll(run);
  }

  async function poll(run) {
    let p;
    try { p = await A.call('/api/drawing/progress/' + enc(run)); } catch (er) { p = { state: 'error', msg: er.message, pct: 0 }; }
    W.runs[run] = p;
    if (p.state === 'running') { if ($('#sdL')) loadList(); return setTimeout(() => poll(run), 1000); }
    delete W.runs[run];
    if (p.state === 'done') { A.toast('폰에 반영했습니다'); if (W.ed && !W.ed.id) W.ed.id = p.drawing_id; } else A.toast(p.msg || '만들지 못했습니다');
    if ($('#sdL')) loadList();
  }

  async function del() {
    const e = W.ed;
    if (!confirm('"' + e.name + '" 폰 도면을 지울까요? 근로자 폰에서도 사라집니다. (사업 자료의 원본 도면은 그대로)')) return;
    try { await A.call('/api/site/drawings/' + e.id, { method: 'DELETE' }); } catch (er) { return A.onErr(er); }
    W.ed = null;
    loadList();
  }

  window.FXSiteDraw = { render };
})();
