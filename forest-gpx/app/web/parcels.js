// 필지정보통합조회: 지도에서 필지를 누르거나 지번 주소로 찾아 주소·우편번호·면적·소유구분을 본다
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const fx = () => window.FX;
  const esc = (s) => fx().esc(s);
  const num = (n) => Number(n).toLocaleString('ko-KR');
  const RADII = [0, 10, 30, 50, 100, 300, 500];  // 0 = 선택 필지만
  let savedR = 50; try { const v = localStorage.getItem('fx.pcRadius'); if (v != null) savedR = +v; } catch (e) { /* 무시 */ }
  let savedFold = false; try { savedFold = !!localStorage.getItem('fx.pcFold'); } catch (e) { /* 무시 */ }
  const ST = { fold: savedFold, radius: RADII.includes(savedR) ? savedR : 50, map: null, bases: {}, base: null, hyb: null, sel: new Map(), cur: null, rows: [{ q: '', st: '' }], shape: null };
  const SEL_STYLE = { color: '#F2C230', weight: 3.5, fillColor: '#F2C230', fillOpacity: 0.22 };
  const CUR_STYLE = { color: '#FFFFFF', weight: 1.4, dashArray: '6 5', fill: false };

  async function open() {
    if (!ST.map) await build();
    else setTimeout(() => ST.map.invalidateSize(), 0);
  }

  async function build() {
    let S = {}; try { S = await fx().api('/api/settings'); } catch (e) { /* 무시 */ }
    $('#pcStatus').textContent = S.has_key ? '' : '브이월드 키가 없습니다. 오른쪽 위 설정에서 넣어 주세요.';
    const el = $('#pcMap');
    const m = L.map(el, { zoomControl: false, zoomSnap: 0.25, zoomDelta: 0.5, wheelPxPerZoomLevel: 90, wheelDebounceTime: 20,
      inertia: true, inertiaDeceleration: 2600, easeLinearity: 0.2, maxZoom: 21, minZoom: 6, preferCanvas: true });
    m.attributionControl.setPrefix(false);
    L.control.zoom({ position: 'topright' }).addTo(m);
    L.control.scale({ imperial: false, position: 'bottomleft' }).addTo(m);
    const ly = await fx().mapLayers(S);
    ST.bases = ly.bases; ST.hyb = ly.hyb;
    if (ly.cad) L.tileLayer('/api/tiles/cadastral/{z}/{x}/{y}?labels=1&v=3', { updateWhenIdle: true, updateWhenZooming: false, keepBuffer: 2,
      minZoom: 15, maxNativeZoom: 19, maxZoom: 21, zIndex: 6 }).addTo(m);  // 클릭 조회가 되는 15단계부터 지번 붙은 지적도
    const sel = $('#pcBase');
    sel.innerHTML = Object.keys(ST.bases).map((n) => '<option>' + esc(n) + '</option>').join('');
    let pick = null; try { pick = localStorage.getItem('fx.base'); } catch (e) { /* 무시 */ }
    sel.value = ST.bases[pick] ? pick : (Object.keys(ST.bases).find((n) => /구글 위성/.test(n)) || Object.keys(ST.bases)[0]);
    sel.addEventListener('change', () => setBase(sel.value));
    ST.map = m; setBase(sel.value);
    ST.layer = L.featureGroup().addTo(m);
    let view = null; try { view = JSON.parse(localStorage.getItem('fx.pcView')); } catch (e) { /* 무시 */ }
    if (view && view.c) m.setView(view.c, view.z); else m.setView([37.9, 127.6], 9);
    m.on('moveend', () => { try { localStorage.setItem('fx.pcView', JSON.stringify({ c: m.getCenter(), z: m.getZoom() })); } catch (e) { /* 무시 */ } });
    m.on('click', (ev) => clickAt(ev));
    if (window.ResizeObserver) new ResizeObserver(() => m.invalidateSize({ pan: false })).observe(el);
    renderSearch();
  }
  function setBase(name) {
    const m = ST.map; if (ST.base) m.removeLayer(ST.base);
    ST.base = ST.bases[name]; if (!ST.base) return; ST.base.addTo(m); ST.base.bringToBack();
    if (ST.hyb) { if (/위성/.test(name)) ST.hyb.addTo(m); else m.removeLayer(ST.hyb); }
    try { localStorage.setItem('fx.base', name); } catch (e) { /* 무시 */ }
  }

  // ---------- 선택 ----------
  function addSel(p) {
    if (ST.sel.has(p.pnu)) { ST.sel.get(p.pnu).info = p; return; }
    const shape = L.geoJSON(p.geometry, { style: SEL_STYLE, interactive: false });
    shape.addTo(ST.layer);
    ST.sel.set(p.pnu, { info: p, shape });
  }
  function removeSel(pnu) {
    const s = ST.sel.get(pnu); if (!s) return;
    ST.layer.removeLayer(s.shape); ST.sel.delete(pnu);
    if (ST.cur === pnu) { ST.cur = null; ST.map.closePopup(); }
  }
  function setCur(pnu) {
    ST.cur = pnu;
    if (ST.shape) { ST.map.removeLayer(ST.shape); ST.shape = null; }
    const s = ST.sel.get(pnu); if (!s) { renderList(); return; }
    ST.shape = L.geoJSON(s.info.geometry, { style: CUR_STYLE, interactive: false }).addTo(ST.map);
    showPopup(s.info);
    renderList();
  }

  async function clickAt(ev) {
    const m = ST.map;
    if (m.getZoom() < 15) { fx().toast('지적도가 보이게 더 확대하세요.'); return; }
    const multi = ev.originalEvent && (ev.originalEvent.ctrlKey || ev.originalEvent.metaKey);
    let p;
    try { p = await fx().api('/api/parcel/at?lon=' + ev.latlng.lng + '&lat=' + ev.latlng.lat); }
    catch (e) { fx().toast(e.message); return; }
    if (ST.sel.has(p.pnu) && ST.sel.size === 1 && !multi && ST.cur === p.pnu) { removeSel(p.pnu); renderList(); return; }  // 다시 누르면 해제
    if (ST.sel.has(p.pnu) && multi) { removeSel(p.pnu); renderList(); return; }
    if (!multi) [...ST.sel.keys()].forEach(removeSel);
    addSel(p); setCur(p.pnu); loadDetail(p.pnu);
  }
  // 상세(면적·소유·우편번호 등)는 뒤이어 받아 채운다 — 경계·선택은 먼저 보여 줌
  async function loadDetail(pnu) {
    const s = ST.sel.get(pnu); if (!s || s.info.loaded || s.loading) return;
    s.loading = true;
    const p = s.info;
    try {
      const d = await fx().api('/api/parcel/detail', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pnu, lon: p.point[0], lat: p.point[1], geometry: p.geometry }) });
      const keep = { geometry: p.geometry, point: p.point, query: p.query };
      if (!d.addr) keep.addr = p.addr; if (!d.zipcode && p.zipcode) keep.zipcode = p.zipcode;
      s.info = Object.assign({}, p, d, keep, { jibun: p.jibun || d.jibun, loaded: true });
    } catch (e) { s.info = Object.assign({}, p, { loaded: true, failed: ['토지특성', '토지소유', '주소'], err: e.message }); }
    s.loading = false;
    if (!ST.sel.has(pnu)) return;
    if (ST.cur === pnu) showPopup(s.info, true);
    renderList();
  }

  // ---------- 팝업 ----------
  function popupHtml(p) {
    const a = p.area; const o = p.owner;
    const row = (k, v) => (v ? '<dt>' + k + '</dt><dd>' + v + '</dd>' : '');
    const fail = (k) => (p.failed || []).includes(k);
    const area = a ? '<b>' + a.ha + '</b> ha<br><small class="mono">' + num(a.m2) + ' ㎡ · ' + num(a.pyeong) + ' 평' + (a.src !== '공부' ? ' (' + esc(a.src) + ')' : '') + '</small>' : '';
    const own = o && o.kind ? '<span class="pchip ' + (/국유/.test(o.kind) ? 'nat' : /공유/.test(o.kind) ? 'pub' : 'pri') + '">' + esc(o.kind) + '</span>' + (o.agency ? ' ' + esc(o.agency) : '') : (fail('토지소유') ? '<span class="bad">조회 실패</span>' : '');
    const forest = (p.forest || []).map((n) => '<span class="pchip fn">' + esc(n) + '</span>').join(' ');
    const wait = '<span class="wait">불러오는 중</span>';
    if (!p.loaded) {
      return '<div class="pp"><div class="pp-hd"><b>' + esc(shortName(p)) + '</b></div><dl>' + row('주소', esc(p.addr)) +
        row('우편번호', p.zipcode ? '<span class="mono">' + esc(p.zipcode) + '</span>' : wait) + row('면적', wait) + row('소유', wait) +
        '</dl><div class="pp-ft"><span class="mono">PNU ' + esc(p.pnu) + '</span></div></div>';
    }
    return '<div class="pp"><div class="pp-hd"><b>' + esc(shortName(p)) + '</b><span>' + esc(p.jimok || '') + '</span></div><dl>' +
      row('주소', esc(p.addr)) +
      row('우편번호', p.zipcode ? '<span class="mono">' + esc(p.zipcode) + '</span>' : (fail('주소') ? '<span class="bad">조회 실패</span>' : '')) +
      row('면적', area || (fail('토지특성') ? '<span class="bad">조회 실패</span>' : '')) +
      row('산지 구분', forest) +
      row('소유', own) +
      '</dl><div class="pp-ft"><span class="mono">PNU ' + esc(p.pnu) + '</span><button type="button" class="linkbtn" data-raw>원자료 보기</button></div>' +
      '<pre class="pp-raw" hidden></pre></div>';
  }
  function shortName(p) {
    const m = (p.addr || '').match(/(\S+[동리가])\s+(산\s*)?([\d-]+)\s*$/);
    return m ? m[1] + ' ' + (m[2] ? '산' : '') + m[3] : (p.jibun || p.pnu);
  }
  function showPopup(p, refresh) {
    const box = document.createElement('div');
    box.innerHTML = popupHtml(p);
    const bt = box.querySelector('[data-raw]');
    if (bt) bt.addEventListener('click', () => {
      const pre = box.querySelector('.pp-raw'); pre.hidden = !pre.hidden;
      if (!pre.hidden && !pre.textContent) pre.textContent = JSON.stringify(p.raw || {}, null, 1);
      bt.textContent = pre.hidden ? '원자료 보기' : '원자료 닫기';
      if (ST.pop) ST.pop.update();  // 내용이 DOM 이라 다시 그려도 펼친 상태가 그대로
    });
    if (refresh && ST.pop && ST.map.hasLayer(ST.pop)) { ST.pop.setContent(box); return; }
    const c = L.geoJSON(p.geometry).getBounds().getCenter();
    ST.pop = L.popup({ maxWidth: 360, minWidth: 320, className: 'pcpop', autoPanPaddingTopLeft: [420, 20] }).setLatLng(c).setContent(box).openOn(ST.map);
  }

  // ---------- 검색 패널 ----------
  function setFold(v) { ST.fold = v; try { localStorage.setItem('fx.pcFold', v ? '1' : ''); } catch (e) { /* 무시 */ } renderSearch(); }
  function renderSearch() {
    const box = $('#pcSearch');
    box.classList.toggle('folded', !!ST.fold);
    if (ST.fold) {  // 접힘: 얇은 검색줄 하나 (첫 칸), 나머지 칸·선택 목록은 숨김
      const r = ST.rows[0]; const more = ST.rows.filter((x, i) => i && x.q.trim()).length;
      box.innerHTML = '<form id="pcForm" class="pc-thin" autocomplete="off"><label class="pc-field' + (r.st === 'ok' ? ' found' : r.st === 'no' ? ' miss' : '') + '">' +
        '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>' +
        '<input data-i="0" value="' + esc(r.q) + '" placeholder="주소 검색 (예: 문혜리 산12)" spellcheck="false">' +
        (more ? '<span class="tag">외 ' + more + '칸</span>' : '') + (ST.sel.size ? '<span class="tag ok">선택 ' + ST.sel.size + '</span>' : '') +
        '</label><button class="primary narrow" type="submit">찾기</button>' +
        '<button class="pc-fold" type="button" id="pcFold" aria-expanded="false" title="펼치기">▾</button></form>';
      box.querySelector('input').addEventListener('input', (e) => { r.q = e.target.value; });
      $('#pcFold').addEventListener('click', () => setFold(false));
      $('#pcForm').addEventListener('submit', (e) => { e.preventDefault(); runSearch(); });
      return;
    }
    box.innerHTML = '<form id="pcForm" autocomplete="off">' + ST.rows.map((r, i) =>
      '<div class="pc-row"><label class="pc-field' + (r.st === 'ok' ? ' found' : r.st === 'no' ? ' miss' : '') + '"><span class="n">' + (i + 1) + '</span>' +
      '<input data-i="' + i + '" value="' + esc(r.q) + '" placeholder="예: 철원군 갈말읍 문혜리 산12" spellcheck="false">' +
      (r.st === 'ok' ? '<span class="tag ok">찾음</span>' : r.st === 'no' ? '<span class="tag no">못 찾음</span>' : r.st === 'busy' ? '<span class="tag">찾는 중</span>' : '') +
      '</label>' + (ST.rows.length > 1 ? '<button class="x" type="button" data-del="' + i + '" aria-label="칸 지우기">×</button>' : '') + '</div>').join('') +
      '<div class="pc-acts"><button class="pc-add" type="button" id="pcAdd">＋ 필지 추가</button><button class="primary narrow" type="submit">찾기</button>' +
      '<button class="pc-fold" type="button" id="pcFold" aria-expanded="true" title="접기">▴</button></div></form>' +
      '<div id="pcList"></div>';
    box.querySelectorAll('input[data-i]').forEach((inp) => inp.addEventListener('input', () => { const r = ST.rows[+inp.dataset.i]; r.q = inp.value; }));
    box.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', () => { ST.rows.splice(+b.dataset.del, 1); renderSearch(); }));
    $('#pcAdd').addEventListener('click', () => { ST.rows.push({ q: '', st: '' }); renderSearch(); const ins = box.querySelectorAll('input[data-i]'); ins[ins.length - 1].focus(); });
    $('#pcForm').addEventListener('submit', (e) => { e.preventDefault(); runSearch(); });
    $('#pcFold').addEventListener('click', () => setFold(true));
    renderList();
  }
  async function runSearch() {
    const todo = ST.rows.filter((r) => r.q.trim());
    if (!todo.length) return;
    todo.forEach((r) => { r.st = 'busy'; }); renderSearch();
    [...ST.sel.keys()].forEach(removeSel);
    const res = await Promise.all(todo.map((r) => fx().api('/api/parcel/search?q=' + encodeURIComponent(r.q.trim())).then((p) => { r.st = 'ok'; return p; }).catch((e) => { r.st = 'no'; r.err = e.message; return null; })));
    const found = res.filter(Boolean);
    found.forEach(addSel);
    renderSearch();
    if (found.length) {
      ST.map.fitBounds(ST.layer.getBounds(), { paddingTopLeft: [420, 40], paddingBottomRight: [40, 40], maxZoom: 18 });
      setCur(found[0].pnu);
      found.forEach((p) => loadDetail(p.pnu));
    } else if (todo.some((r) => r.err && !/못 찾음/.test(r.err))) fx().toast(todo.find((r) => r.err).err);
  }
  function renderList() {
    const box = $('#pcList'); if (!box) return;
    if (!ST.sel.size) { box.innerHTML = ''; drawRadius(); return; }
    let sum = 0; let all = true;
    const rows = [...ST.sel.values()].map(({ info: p }) => {
      if (p.area) sum += p.area.m2; else all = false;
      return '<tr' + (p.pnu === ST.cur ? ' class="cur"' : '') + ' data-pnu="' + esc(p.pnu) + '"><td><span class="dot"></span>' + esc(shortName(p)) + '</td><td>' + esc(p.jimok || '') + '</td><td class="num">' + (p.area ? p.area.ha + ' ha' : '-') + '</td></tr>';
    }).join('');
    box.innerHTML = '<div class="pc-sel"><h4><span>선택한 필지 ' + ST.sel.size + '</span><span>Ctrl+클릭으로 추가</span></h4><table>' + rows +
      '<tfoot><tr><td>합계' + (all ? '' : ' (일부)') + '</td><td></td><td class="num">' + (sum / 10000).toFixed(4) + ' ha · ' + num(Math.round(sum * 0.3025)) + '평</td></tr></tfoot></table>' +
      '<div class="pc-dxf"><label>범위<select id="pcRadius">' + RADII.map((r) => '<option value="' + r + '"' + (r === ST.radius ? ' selected' : '') + '>' + (r ? '반경 ' + r + 'm' : '선택 필지만') + '</option>').join('') + '</select></label>' +
      '<button class="primary narrow" type="button" id="pcDxf">DXF 내보내기</button></div>' +
      '<button class="ghost pc-xlsx" type="button" id="pcXlsx">필지정보 엑셀 내려받기</button></div>';
    $('#pcRadius').addEventListener('change', (e) => { ST.radius = +e.target.value; try { localStorage.setItem('fx.pcRadius', ST.radius); } catch (er) { /* 무시 */ } drawRadius(); });
    $('#pcDxf').addEventListener('click', exportDxf);
    $('#pcXlsx').addEventListener('click', exportXlsx);
    drawRadius();
    box.querySelectorAll('tr[data-pnu]').forEach((tr) => tr.addEventListener('click', () => {
      const s = ST.sel.get(tr.dataset.pnu); ST.map.fitBounds(s.shape.getBounds(), { paddingTopLeft: [420, 40], maxZoom: 18 }); setCur(tr.dataset.pnu);
    }));
  }

  // ---------- 선택 필지 + 반경 DXF ----------
  function drawRadius() {
    if (ST.ring) { ST.map.removeLayer(ST.ring); ST.ring = null; }
    if (!ST.sel.size || !ST.radius) return;
    // 반경 미리보기: 선택 필지 꼭짓점마다 원 대신, 묶은 범위를 반경만큼 넓힌 점선 사각형 (대략)
    const b = ST.layer.getBounds(); const lat = b.getCenter().lat;
    const dy = ST.radius / 111320; const dx = ST.radius / (111320 * Math.cos(lat * Math.PI / 180));
    ST.ring = L.rectangle([[b.getSouth() - dy, b.getWest() - dx], [b.getNorth() + dy, b.getEast() + dx]],
      { color: '#C7362C', weight: 1.5, dashArray: '5 5', fill: false, interactive: false }).addTo(ST.map);
  }
  async function exportDxf() {
    const bt = $('#pcDxf'); bt.disabled = true; bt.textContent = '만드는 중';
    try {
      const body = { radius: ST.radius, parcels: [...ST.sel.values()].map(({ info: p }) => ({ pnu: p.pnu, name: shortName(p), jibun: shortName(p).split(' ').pop(), geometry: p.geometry })) };
      const r = await download('/api/parcel/dxf', body, '필지.dxf');
      fx().toast('DXF 저장: 선택 ' + ST.sel.size + '필지' + (ST.radius ? ' + 주변 ' + (r.headers.get('x-near-count') || '?') + '필지' : ''));
    } catch (e) { fx().toast(e.message); }
    bt.disabled = false; bt.textContent = 'DXF 내보내기';
  }

  async function download(url, body, fallback) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error((await r.json()).detail || '파일을 만들지 못했습니다.');
    const blob = await r.blob(); const a = document.createElement('a');
    const cd = r.headers.get('content-disposition') || ''; const m = cd.match(/filename\*=utf-8''([^;]+)/i);
    a.href = URL.createObjectURL(blob); a.download = m ? decodeURIComponent(m[1]) : fallback; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    return r;
  }
  async function exportXlsx() {
    const bt = $('#pcXlsx'); bt.disabled = true;
    try {
      await Promise.all([...ST.sel.keys()].map(loadDetail));
      await new Promise((res) => { const t = setInterval(() => { if (![...ST.sel.values()].some((x) => x.loading)) { clearInterval(t); res(); } }, 100); });
      const parcels = [...ST.sel.values()].map(({ info: p }) => ({ name: shortName(p), pnu: p.pnu, addr: p.addr, zipcode: p.zipcode, jimok: p.jimok,
        area: p.area, forest: p.forest, owner: p.owner, failed: p.failed }));
      await download('/api/parcel/xlsx', { parcels }, '필지정보.xlsx');
    } catch (e) { fx().toast(e.message); }
    bt.disabled = false;
  }

  window.FXParcels = { open };
})();
