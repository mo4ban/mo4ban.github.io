// 필지정보통합조회: 지도에서 필지를 누르거나 지번 주소로 찾아 주소·우편번호·면적·소유구분을 본다
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const fx = () => window.FX;
  const esc = (s) => fx().esc(s);
  const num = (n) => Number(n).toLocaleString('ko-KR');
  const RADII = [0, 100, 500, 1000, 2000, 3000, 4000, 5000];  // 0 = 선택 필지만
  let savedR = 100; try { const v = localStorage.getItem('fx.pcRadius'); if (v != null) savedR = +v; } catch (e) { /* 무시 */ }
  const CONTOURS = [0, 5, 10, 20, 50];  // DXF 등고선 간격 (0 = 넣지 않음)
  let savedC = 5; try { const v = localStorage.getItem('fx.pcContour2'); if (v != null) savedC = +v; } catch (e) { /* 무시 */ }
  let savedCm = false; try { savedCm = !!localStorage.getItem('fx.pcContourMap'); } catch (e) { /* 무시 */ }
  let savedRi = false; try { savedRi = !!localStorage.getItem('fx.pcRi'); } catch (e) { /* 무시 */ }
  const savedOv = { fn: false, stand: false }; try { savedOv.fn = !!localStorage.getItem('fx.pcFn'); savedOv.stand = !!localStorage.getItem('fx.pcSt'); } catch (e) { /* 무시 */ }
  let savedFold = false; try { savedFold = !!localStorage.getItem('fx.pcFold'); } catch (e) { /* 무시 */ }
  const ST = { fold: savedFold, radius: RADII.includes(savedR) ? savedR : 100, map: null, bases: {}, base: null, hyb: null, sel: new Map(), cur: null, contour: CONTOURS.includes(savedC) ? savedC : 5, cmap: savedCm, cline: null, cseq: 0, rows: [{ q: '', st: '' }], shape: null, ri: savedRi };
  const SEL_STYLE = { color: '#F2C230', weight: 3.5, fillColor: '#F2C230', fillOpacity: 0.22 };
  const CUR_STYLE = { color: '#FFFFFF', weight: 1.4, dashArray: '6 5', fill: false };

  async function open() {
    ffBind(); topoBind();
    ffRefresh().then((st) => {
      let last = ''; try { last = localStorage.getItem('fx.ffChecked') || ''; } catch (e) { /* 무시 */ }
      if (st && st.ready && last !== new Date().toISOString().slice(0, 10)) ffCheck(true);  // 하루 한 번, 새 버전일 때만 알림
    });
    if (!ST.map) await build();
    else setTimeout(() => ST.map.invalidateSize(), 0);
  }

  async function build() {
    let S = {}; try { S = await fx().api('/api/settings'); } catch (e) { /* 무시 */ }
    $('#pcStatus').textContent = S.has_key ? '' : '브이월드 키가 없습니다. 오른쪽 위 설정에서 넣어 주세요.';
    const el = $('#pcMap');
    // 휠은 반 단계씩 (0.25 단계로 잘게 나누면 휠 한 칸마다 확대·타일 요청이 새로 시작돼 버벅임)
    const m = L.map(el, { zoomControl: false, zoomSnap: 0.5, zoomDelta: 0.5, wheelPxPerZoomLevel: 110, wheelDebounceTime: 40,
      inertia: true, inertiaDeceleration: 2600, easeLinearity: 0.2, maxZoom: 21, minZoom: 6, preferCanvas: true });
    m.attributionControl.setPrefix(false);
    L.control.zoom({ position: 'topright' }).addTo(m);
    L.control.scale({ imperial: false, position: 'bottomleft' }).addTo(m);
    const ly = await fx().mapLayers(S);
    ST.bases = ly.bases; ST.hyb = ly.hyb;
    // 클릭 조회가 되는 15단계부터 지적도. 그림은 선만 받고 지번은 필지마다 하나씩 따로 크게 (jibunlayer.js)
    // (그림에 박힌 지번은 그림 칸마다 되풀이되고 확대할수록 작아졌음)
    if (ly.cad) L.tileLayer('/api/tiles/cadastral/{z}/{x}/{y}?labels=0&v=4', { updateWhenIdle: true, updateWhenZooming: false, keepBuffer: 2,
      minZoom: 15, maxNativeZoom: 19, maxZoom: 21, zIndex: 6 }).addTo(m);
    if (ly.cad && window.FXJibun) ST.jibun = window.FXJibun.attach(m);
    const sel = $('#pcBase');
    sel.innerHTML = Object.keys(ST.bases).map((n) => '<option>' + esc(n) + '</option>').join('');
    let pick = null; try { pick = localStorage.getItem('fx.base'); } catch (e) { /* 무시 */ }
    sel.value = ST.bases[pick] ? pick : (Object.keys(ST.bases).find((n) => /구글 위성 \(XYZ\)/.test(n)) || Object.keys(ST.bases).find((n) => /구글 위성/.test(n)) || Object.keys(ST.bases)[0]);
    sel.addEventListener('change', () => setBase(sel.value));
    ST.map = m; setBase(sel.value);
    ST.layer = L.featureGroup().addTo(m);
    let view = null; try { view = JSON.parse(localStorage.getItem('fx.pcView')); } catch (e) { /* 무시 */ }
    if (view && view.c) m.setView(view.c, view.z); else m.setView([37.9, 127.6], 9);
    $('#pcCont').classList.toggle('on', ST.cmap);
    $('#pcCont').addEventListener('click', () => { ST.cmap = !ST.cmap; try { localStorage.setItem('fx.pcContourMap', ST.cmap ? '1' : ''); } catch (e) { /* 무시 */ } $('#pcCont').classList.toggle('on', ST.cmap); drawContours(); });
    m.on('moveend', drawContours);
    // 산림청 지도(산림기능구분도·나무지도) 겹쳐 보기 — 11단계부터, 반투명
    const ov = {};
    // 오른쪽 범례 상자 (켠 산림청 지도마다)
    const LEG = {}; const legBox = L.control({ position: 'topright' });
    legBox.onAdd = () => { const d = L.DomUtil.create('div', 'pclegbox'); L.DomEvent.disableClickPropagation(d); L.DomEvent.disableScrollPropagation(d); return d; };
    legBox.addTo(m);
    const TITLE = { fn: '산림기능', stand: '나무지도' };
    const drawLeg = () => {
      const box = legBox.getContainer(); const out = [];
      ['fn', 'stand'].forEach((k) => {
        if (!savedOv[k]) return;
        const lg = LEG[k];
        out.push('<div class="pclg"><b>' + TITLE[k] + '</b>' + (!lg ? '<p>범례 불러오는 중</p>'
          : lg.items.length ? lg.items.map(([t, c]) => '<span><i style="background:' + esc(c) + '"></i>' + esc(t) + '</span>').join('')
            : '<p>범례를 받지 못했습니다' + (lg.src ? '<br><small>' + esc(lg.src) + '</small>' : '') + '</p>') +
          (lg && lg.fill ? fillLeg(lg.fill) : '') + '</div>');
      });
      if ((savedOv.fn || savedOv.stand) && m.getZoom() < 11) out.push('<p class="pclgz">지도를 더 확대하면 보입니다</p>');
      box.innerHTML = out.join('');
      box.style.display = out.length ? '' : 'none';
    };
    // 나무지도: 대축척 자료가 없는 곳(북쪽 끝)은 소축척 임상도로 채우고 빗금 → 그 범례는 접어 둠
    let fillOpen = false;
    legBox.getContainer().addEventListener('toggle', (e) => { if (e.target.classList.contains('pclgfill')) fillOpen = e.target.open; }, true);
    const fillLeg = (f) => '<details class="pclgfill"' + (fillOpen ? ' open' : '') + '><summary><i class="hatch"></i>빗금: 소축척 임상도</summary>' +
      '<small>' + esc(f.note || '') + '<br>' + esc(f.src || '') + '</small>' +
      f.items.map(([t, c]) => '<span><i style="background:' + esc(c) + '"></i>' + esc(t) + '</span>').join('') + '</details>';
    const loadLeg = (k) => {
      if (LEG[k] || LEG[k + '_ing']) return;
      LEG[k + '_ing'] = true;
      fx().api('/api/fgis/legend/' + k).then((r) => { LEG[k] = r; }).catch((e) => { LEG[k] = { items: [], src: e.message }; })
        .finally(() => { LEG[k + '_ing'] = false; if (!LEG[k].items.length) setTimeout(() => { delete LEG[k]; }, 60000); drawLeg(); });
    };
    const ovNote = () => { $('#pcFNote').innerHTML = ''; drawLeg(); };
    // 산림청 지도 겹쳐 보기 층. 브라우저는 한 주소에 동시 6개씩만 요청 → t1~t4.localhost 로 나눠 4배로 (모두 이 PC 프로그램).
    // 그 주소가 안 되는 PC 면 처음 몇 장이 실패할 때 원래 주소로 돌아감. 실패한 칸은 3초 뒤 두 번까지 다시 받음
    const fgisLayer = (kind) => {
      const local = /^(127\.0\.0\.1|localhost)$/.test(location.hostname) && location.port;
      const path = '/api/fgis/tile/' + kind + '/{z}/{x}/{y}?v=' + (kind === 'stand' ? 5 : 3);  // 나무지도 5: 옅게 하기는 서버가 (이름 글자만 진하게)
      const lay = L.tileLayer(local ? 'http://{s}.localhost:' + location.port + path : path, { subdomains: ['t1', 't2', 't3', 't4'],
        minZoom: 11, maxNativeZoom: 18, maxZoom: 21, opacity: kind === 'fn' ? 0.5 : 1, zIndex: 4, updateWhenIdle: true, updateWhenZooming: false, keepBuffer: 4, attribution: '산림청' });
      let ok = 0, bad = 0, multi = !!local;
      lay.on('tileload', () => { ok++; });
      lay.on('tileerror', (e) => {
        bad++;
        if (multi && !ok && bad >= 3) { multi = false; lay.setUrl(path); return; }  // *.localhost 가 안 되는 PC
        const t = e.tile; t._r = (t._r || 0) + 1;
        // 산림청이 늦으면 3·6·12·24·30초… 기다려 여덟 번까지 다시 (지도를 옮겨 이 칸이 없어졌으면 그만)
        if (t._r <= 8) setTimeout(() => { if (lay._map && t.isConnected) t.src = lay.getTileUrl(e.coords) + '&r=' + t._r; }, Math.min(3000 * 2 ** (t._r - 1), 30000));
      });
      return lay;
    };
    const setOv = (kind, on) => {
      if (on && !ov[kind]) ov[kind] = fgisLayer(kind);
      if (ov[kind]) { if (on) ov[kind].addTo(m); else m.removeLayer(ov[kind]); }
      if (on) loadLeg(kind);
      ovNote();
    };
    [['fn', '#pcFn', 'fx.pcFn'], ['stand', '#pcSt', 'fx.pcSt']].forEach(([kind, id, key]) => {
      $(id).classList.toggle('on', savedOv[kind]);
      $(id).addEventListener('click', () => { savedOv[kind] = !savedOv[kind]; try { localStorage.setItem(key, savedOv[kind] ? '1' : ''); } catch (e) { /* 무시 */ } $(id).classList.toggle('on', savedOv[kind]); setOv(kind, savedOv[kind]); });
      setOv(kind, savedOv[kind]);
    });
    m.on('zoomend', ovNote);
    $('#pcRi').classList.toggle('on', ST.ri);
    const riO = fx().riOverlay(m, $('#pcRNote'));
    $('#pcRi').addEventListener('click', () => { ST.ri = !ST.ri; try { localStorage.setItem('fx.pcRi', ST.ri ? '1' : ''); } catch (e) { /* 무시 */ } $('#pcRi').classList.toggle('on', ST.ri); riO.set(ST.ri); });
    m.on('moveend', () => { try { localStorage.setItem('fx.pcView', JSON.stringify({ c: m.getCenter(), z: m.getZoom() })); } catch (e) { /* 무시 */ } });
    m.on('click', (ev) => clickAt(ev));
    if (window.ResizeObserver) new ResizeObserver(() => m.invalidateSize({ pan: false })).observe(el);
    renderSearch();
    drawContours(); riO.set(ST.ri);
    // 그리기·측정·글자·마커 + 인쇄·PDF
    ST.draw = window.FXDraw.attach(m, $('#view-parcels'), { onPrint: () => openPrint(el, savedOv, LEG),
      fileName: () => { const f = [...ST.sel.values()][0]; return f ? shortName(f.info).replace(/\s+/g, '_') : ''; },
      onPhone: (gj) => phoneDialog(gj) });
    // Esc: 클릭으로 고른 필지 모두 취소 (그리기 도구가 먼저 Esc 를 썼으면 건너뜀)
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape' || e.defaultPrevented || !ST.sel.size) return;
      if (!el.isConnected || el.offsetParent === null || document.querySelector('.pl-root')) return;
      if (e.target.closest && e.target.closest('input, textarea, select, [contenteditable]')) return;
      [...ST.sel.keys()].forEach(removeSel);
      if (ST.shape) { ST.map.removeLayer(ST.shape); ST.shape = null; }
      ST.map.closePopup(); renderList();
    });
  }

  // ---------- 인쇄·PDF ----------
  function openPrint(el, ov, LEG) {
    const sel = [...ST.sel.values()].map((s) => s.info);
    const title = sel.length ? shortName(sel[0]) + (sel.length > 1 ? ' 외 ' + (sel.length - 1) + '필지' : '') : '필지정보통합조회';
    const sub = sel.length ? (sel[0].addr || '').replace(/\s*\S+[동리가]\s+(산\s*)?[\d-]+\s*$/, '') : '';
    ST.map.closePopup();  // 필지 정보 풍선이 인쇄 용지를 가리지 않게
    document.body.classList.add('pl-hide-draw');
    window.FXPrint.open({
      map: ST.map, mapEl: el, title, subtitle: sub, baseLayer: () => ST.base,
      parcels: () => [...ST.sel.values()].map((s) => s.info).filter(Boolean),
      busy: () => /불러오는/.test(($('#pcCNote') || {}).textContent || ''),
      onClose: () => document.body.classList.remove('pl-hide-draw'),
      legend: async (b, z) => {
        const g = [];
        const base = [];
        if (ST.sel.size) base.push(['선택 필지', '#F2C230', 'area']);
        if (ST.cmap && ST.cline) base.push(['등고선 (' + (($('#pcCNote') || {}).textContent || '').replace(/ ·.*$/, '') + ')', '#B4561E', 'line']);
        if (ST.ri) base.push(['법정리 경계', '#FFFFFF', 'dash']);
        if (base.length) g.push({ title: '지도', items: base });
        const q = '?w=' + b.getWest() + '&s=' + b.getSouth() + '&e=' + b.getEast() + '&n=' + b.getNorth() + '&z=' + z;
        for (const [k, t] of [['stand', '나무지도 (산림청 대축척 임상도)'], ['fn', '산림기능구분도 (산림청)']]) {
          if (!ov[k]) continue;
          let r = null; try { r = await fx().api('/api/fgis/legend-view/' + k + q); } catch (e) { r = null; }
          const items = r ? r.items : ((LEG[k] && LEG[k].items) || []);
          if (items.length) g.push({ title: t, items: items.map(([n, c]) => [n, c, k === 'fn' ? 'area' : 'box']) });
          if (r && r.fill && r.fill.length) g.push({ title: '빗금: 소축척 임상도 (대축척 자료 없는 곳)', items: r.fill.map(([n, c]) => [n, c, 'hatch']) });
        }
        return g;
      },
    });
  }

  // ---------- 등고선 (지도) : 보이는 범위만, 확대 단계에 따라 간격 50·20·10·5m ----------
  let contTimer = null;
  function drawContours() {
    clearTimeout(contTimer);
    contTimer = setTimeout(async () => {
      const m = ST.map; const seq = ++ST.cseq; const note = $('#pcCNote');
      if (!ST.cmap) { ST.cbox = null; if (ST.cline) { m.removeLayer(ST.cline); ST.cline = null; } note.textContent = ''; if (ST.cattr) { m.attributionControl.removeAttribution(ST.cattr); ST.cattr = ''; } return; }
      const z = Math.round(m.getZoom());
      if (z < 12) { if (ST.cline) { m.removeLayer(ST.cline); ST.cline = null; } note.textContent = '더 확대하면 보입니다'; return; }
      const view = m.getBounds();
      if (ST.cline && ST.cz === z && ST.cbox && ST.cbox.contains(view)) return;  // 이미 받아 둔 범위 안에서 움직이면 다시 안 받음
      const b = view.pad(0.3); note.textContent = '불러오는 중';  // 둘레를 넉넉히 받아 조금씩 끌 때는 서버에 안 묻게
      if (ST.cabort) ST.cabort.abort();  // 앞에 보낸 요청은 끊음 → 서버가 안 보이게 된 범위를 계산하느라 늦어지지 않게
      const ab = ST.cabort = new AbortController();
      let g; try { g = await fx().api('/api/contour?w=' + b.getWest().toFixed(6) + '&s=' + b.getSouth().toFixed(6) + '&e=' + b.getEast().toFixed(6) + '&n=' + b.getNorth().toFixed(6) + '&z=' + z, { signal: ab.signal }); }
      catch (e) { if (seq === ST.cseq && !ab.signal.aborted) note.textContent = e.message; return; }
      if (seq !== ST.cseq || !ST.cmap) return;  // 그 사이 지도를 또 움직였으면 버린다
      if (ST.cline) m.removeLayer(ST.cline);
      ST.cbox = b; ST.cz = z;
      const est = (f) => f.properties.src === 'dem';  // 추정 선만 점선
      ST.cline = L.geoJSON(g, { interactive: true, style: (f) => ({ color: est(f) ? '#C8803A' : '#B4561E', weight: f.properties.index ? 1.8 : 0.9, opacity: f.properties.index ? 0.95 : 0.8, dashArray: est(f) ? '6 4' : null }),
        onEachFeature: (f, l) => { if (!f.properties.index) { l.options.interactive = false; return; } l.bindTooltip(f.properties.elev + ' m' + (est(f) ? ' (추정)' : f.properties.src === 'topo' ? ' (수치지형도)' : ''), { sticky: true, className: 'pctip' }); } }).addTo(m);
      const hasTopo = /topo/.test(g.source);
      note.textContent = g.approx ? (hasTopo ? '수치지형도 + 일부 추정 ' : '추정 ') + g.interval + 'm · 추정은 정확하지 않을 수 있음'
        : (hasTopo ? '수치지형도 ' : '브이월드 ') + g.interval + 'm 간격';
      note.classList.toggle('approx', !!g.approx); note.title = g.note || '';
      const ac = m.attributionControl; if (ST.cattr) ac.removeAttribution(ST.cattr); ST.cattr = g.attribution || ''; if (ST.cattr) ac.addAttribution(ST.cattr);
    }, 250);
  }
  function setBase(name) {
    const m = ST.map; if (ST.base) m.removeLayer(ST.base);
    ST.base = ST.bases[name]; if (!ST.base) return; ST.base.addTo(m); ST.base.bringToBack();
    if (ST.hyb) { if (/위성/.test(name) && !/지명/.test(name)) ST.hyb.addTo(m); else m.removeLayer(ST.hyb); }  // 지명이 이미 있는 바탕엔 겹치지 않음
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
    if (m.fxTool) return;  // 그리기·측정 중에는 필지 조회 쉼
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
    if (s.info.forest_pending) loadForest(pnu);
  }
  // 산림기능·나무지도(산림청 지도 정보조회, 1~2초)는 면적·소유를 먼저 보여 준 뒤 채운다
  async function loadForest(pnu) {
    const s = ST.sel.get(pnu); if (!s || s.forestLoading) return;
    s.forestLoading = true;
    const p = s.info;
    let f;
    try {
      f = await fx().api('/api/parcel/forest', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pnu, geometry: p.geometry, jimok: p.jimok || '' }) });
    } catch (e) { f = { forest_pending: false, errors: { '산림청 정보조회': e.message } }; }
    s.forestLoading = false;
    const raw = Object.assign({}, p.raw || {}); Object.entries(f.errors || {}).forEach(([k, v]) => { raw[k] = { error: v }; });
    delete f.errors;
    s.info = Object.assign({}, s.info, f, { raw });
    if (!ST.sel.has(pnu)) return;
    if (ST.cur === pnu) showPopup(s.info, true);
    renderList();
  }

  // ---------- 산림기능구분도 (PC 에 넣어 둔 자료) ----------
  const PENDING = '<span class="wait pcload">산림청에서 받는 중</span>';
  function ffHtml(p) {
    if (p.forest_pending && (p.forest_fn == null || p.forest_fn_nodata)) return PENDING;
    if (p.forest_fn === null || p.forest_fn === undefined) return ST.ff && !ST.ff.ready ? '<button type="button" class="linkbtn" data-ffopen>자료 넣기</button>' : '';
    if (p.forest_fn_nodata) return '<span class="wait" title="산림기능구분도 파일에 이 지역 도형이 없습니다. 접경지역 등 공개 자료에서 빠진 곳일 수 있습니다.">구분도 자료 없는 지역</span>';
    if (!p.forest_fn.length) return '<span class="wait" title="둘레에는 구분도 도형이 있지만 이 필지와 겹치는 도형은 없습니다.">해당 없음</span>';
    return p.forest_fn.map((f) => '<span class="pchip ff">' + esc(f.main) + (f.pct < 100 ? ' ' + f.pct + '%' : '') + '</span>' + (f.sub ? '<small> 부: ' + esc(f.sub) + '</small>' : '')).join('<br>') +
      (p.forest_fn_src ? '<br><small class="wait">출처: ' + esc(p.forest_fn_src) + '</small>' : '');
  }
  function standHtml(p) {  // 나무지도(대축척 임상도): 산림청 지도 정보조회
    if (p.forest_pending && /임/.test(p.jimok || '')) return PENDING;
    if (!p.stand || !p.stand.length) return (p.raw && p.raw['나무지도(산림청 지도)']) ? '<span class="wait" title="' + esc(p.raw['나무지도(산림청 지도)'].error || '') + '">조회 안 됨</span>' : '';
    return p.stand.map((x) => '<span class="pchip ff">' + esc(x['수종'] || '?') + (x.pct < 100 ? ' ' + x.pct + '%' : '') + '</span>' +
      '<small> ' + esc([x['임상'], x['영급'], x['경급'], x['밀도']].filter(Boolean).join(' · ')) + '</small>').join('<br>') +
      '<br><small class="wait">출처: 산림청 나무지도' + (p.stand[0]['갱신'] ? ' (' + esc(p.stand[0]['갱신']) + ')' : '') + '</small>';
  }
  async function ffRefresh() {
    try { ST.ff = await fx().api('/api/forestfn/status'); } catch (e) { return null; }
    const st = ST.ff; const el = $('#ffStatus'); const bar = $('#ffBar');
    if (el) {
      el.className = 'also' + (st.error ? ' bad' : '');
      el.textContent = st.error ? st.error : st.building ? (st.message || '넣는 중') + ' ' + Math.round(st.progress * 100) + '%'
        : st.ready ? '넣음 · ' + st.file_date + ' 자료'
          : '아직 넣지 않았습니다';
      bar.hidden = !st.building; bar.firstElementChild.style.width = Math.round(st.progress * 100) + '%';
    }
    if (st.building) setTimeout(ffRefresh, 700);
    return st;
  }
  async function ffCheck(quiet) {
    let r; try { r = await fx().api('/api/forestfn/check-update'); } catch (e) { if (!quiet) fx().toast(e.message); return; }
    try { localStorage.setItem('fx.ffChecked', new Date().toISOString().slice(0, 10)); } catch (e) { /* 무시 */ }
    if (!r.ok) { if (!quiet) fx().toast(r.error); return; }
    if (r.missing) { if (!quiet) fx().toast('브이월드 산림기능구분도 최신 날짜 ' + r.latest + ' (아직 넣지 않음)'); return; }
    if (r.newer) fx().toast('산림기능구분도 새 버전이 있습니다 (브이월드 ' + r.latest + ', 넣은 파일 ' + r.file_date + '). 설정에서 다시 넣어 주세요.');
    else if (!quiet) fx().toast('최신입니다 (브이월드 ' + r.latest + ', 넣은 파일 ' + r.file_date + ').');
  }
  // ---------- 수치지형도 등고선 (PC 에 넣어 둔 자료) ----------
  function upload(url, files, stEl, bar) {
    const fd = new FormData(); for (const f of files) fd.append(files.length > 1 || url.includes('topo') ? 'files' : 'file', f);
    stEl.className = 'also'; stEl.textContent = '파일 보내는 중'; bar.hidden = false; bar.firstElementChild.style.width = '0%';
    return new Promise((ok, no) => {
      const x = new XMLHttpRequest(); x.open('POST', url);
      x.upload.onprogress = (ev) => { if (ev.lengthComputable) { const pc = Math.round(ev.loaded / ev.total * 100); stEl.textContent = '파일 보내는 중 ' + pc + '%'; bar.firstElementChild.style.width = pc + '%'; } };
      x.onload = () => { if (x.status < 300) ok(); else { let m = '넣기 실패 (' + x.status + ')'; try { m = JSON.parse(x.responseText).detail || m; } catch (e) { /* 무시 */ } no(new Error(m)); } };
      x.onerror = () => no(new Error('파일을 보내지 못했습니다.'));
      x.send(fd);
    });
  }
  async function topoRefresh() {
    let st; try { st = await fx().api('/api/topo/status'); } catch (e) { return null; }
    const el = $('#topoStatus'); const bar = $('#topoBar'); if (!el) return st;
    el.className = 'also' + (st.error ? ' bad' : '');
    const sc = (st.scales || []).map((x) => '1:' + num(x.scale) + ' ' + num(x.sheets) + '도엽 (' + (x.date_from === x.date_to ? x.date_to : x.date_from + '~' + x.date_to) + ')').join(' · ');
    el.textContent = st.building ? (st.message || '넣는 중') + ' ' + Math.round(st.progress * 100) + '%'
      : (st.error ? st.error + (sc ? ' — 넣어 둔 것: ' + sc : '') : sc ? '넣음 · ' + sc : '아직 넣지 않았습니다');
    bar.hidden = !st.building; bar.firstElementChild.style.width = Math.round(st.progress * 100) + '%';
    if (st.building) setTimeout(topoRefresh, 700);
    return st;
  }
  function topoBind() {
    const pick = $('#topoPick'); if (!pick || pick.dataset.bound) return; pick.dataset.bound = '1';
    pick.addEventListener('click', () => $('#topoFile').click());
    $('#topoFile').addEventListener('change', async (e) => {
      const files = [...e.target.files]; e.target.value = ''; if (!files.length) return;
      try { await upload('/api/topo/import', files, $('#topoStatus'), $('#topoBar')); } catch (er) { fx().toast(er.message); }
      await topoRefresh();
      const wait = setInterval(async () => {
        const st = await topoRefresh(); if (st && !st.building) { clearInterval(wait); fx().toast(st.error ? st.error : '수치지형도를 넣었습니다 (' + (st.message || '') + ').'); if (ST.map) drawContours(); }
      }, 1000);
    });
    $('#topoClear').addEventListener('click', async () => {
      if (!confirm('넣어 둔 수치지형도 등고선을 모두 지울까요?')) return;
      try { await fx().api('/api/topo/clear', { method: 'POST' }); fx().toast('지웠습니다.'); } catch (er) { fx().toast(er.message); }
      topoRefresh(); if (ST.map) drawContours();
    });
    $('#settingsBtn').addEventListener('click', topoRefresh);
  }
  function ffBind() {
    const pick = $('#ffPick'); if (!pick || pick.dataset.bound) return; pick.dataset.bound = '1';
    pick.addEventListener('click', () => $('#ffFile').click());
    $('#ffFile').addEventListener('change', async (e) => {
      const f = e.target.files[0]; e.target.value = ''; if (!f) return;
      const fd = new FormData(); fd.append('file', f);
      const stEl = $('#ffStatus'); const bar = $('#ffBar');
      stEl.className = 'also'; stEl.textContent = '파일 보내는 중'; bar.hidden = false; bar.firstElementChild.style.width = '0%';
      try {  // 전국 파일은 1.2GB 라 보내는 진행률을 보여 준다
        await new Promise((ok, no) => {
          const x = new XMLHttpRequest(); x.open('POST', '/api/forestfn/import');
          x.upload.onprogress = (ev) => { if (ev.lengthComputable) { const pc = Math.round(ev.loaded / ev.total * 100); stEl.textContent = '파일 보내는 중 ' + pc + '%'; bar.firstElementChild.style.width = pc + '%'; } };
          x.onload = () => { if (x.status < 300) ok(); else { let m = '넣기 실패 (' + x.status + ')'; try { m = JSON.parse(x.responseText).detail || m; } catch (e) { /* 무시 */ } no(new Error(m)); } };
          x.onerror = () => no(new Error('파일을 보내지 못했습니다.'));
          x.send(fd);
        });
      } catch (er) { fx().toast(er.message); }
      await ffRefresh();
      const wait = setInterval(async () => { if (ST.ff && !ST.ff.building) { clearInterval(wait); if (ST.ff.ready && !ST.ff.error) fx().toast('산림기능구분도를 넣었습니다.'); } }, 800);
    });
    $('#settingsBtn').addEventListener('click', ffRefresh);
  }

  // ---------- 팝업 ----------
  function popupHtml(p) {
    const a = p.area; const o = p.owner;
    const row = (k, v) => (v ? '<dt>' + k + '</dt><dd>' + v + '</dd>' : '');
    const fail = (k) => (p.failed || []).includes(k);
    const area = a ? '<b>' + a.ha + '</b> ha<br><small class="mono">' + num(a.m2) + ' ㎡ · ' + num(a.pyeong) + ' 평' + (a.src !== '공부' ? ' (' + esc(a.src) + ')' : '') + '</small>' : '';
    const own = o && o.kind ? '<span class="pchip ' + (/국유/.test(o.kind) ? 'nat' : /공유/.test(o.kind) ? 'pub' : 'pri') + '">' + esc(o.kind) + '</span>' + (o.agency ? ' ' + esc(o.agency) : '') : (fail('토지소유') ? '<span class="bad">조회 실패</span>' : '');
    const forest = (p.forest || []).map((n) => (n === '준보전산지' && p.forest_guess
      ? '<span class="pchip fn" title="토지이용계획에 보전산지(임업용·공익용) 기록이 없어 준보전산지로 봅니다. 이 필지는 용도지역까지 빠진 자료라 토지이음에서 한 번 확인하세요.">준보전산지 (추정)</span>'
      : '<span class="pchip fn"' + (n === '준보전산지' ? ' title="토지이용계획에 보전산지(임업용·공익용) 지정이 없는 산지"' : '') + '>' + esc(n) + '</span>')).join(' ') ||
      (fail('토지이용계획') ? '<span class="bad">조회 실패</span>' : '');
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
      row('산림기능', ffHtml(p)) +
      row('용도지역', esc(p.zone || '')) +
      row('산지 구분', forest) +
      row('나무지도', standHtml(p)) +
      row('소유', own) +
      '</dl><div class="pp-ft"><span class="mono">PNU ' + esc(p.pnu) + '</span><button type="button" class="linkbtn" data-raw>원자료 보기</button></div>' +
      '<pre class="pp-raw" hidden></pre></div>';
  }
  // 「폰으로」: 이름 붙여 회사 서버(NAS)에 올림(같은 이름이면 바꿔 씀) + 올린 것 목록·지우기 (폰 웹 「필지」 → 지도 고르기 → PC 에서 그린 것)
  function phoneDialog(gj) {
    let d = document.getElementById('pcPhone');
    if (!d) { d = document.createElement('dialog'); d.id = 'pcPhone'; d.className = 'pc-phone'; d.setAttribute('aria-label', '폰으로 올리기'); document.body.appendChild(d); }
    const f = [...ST.sel.values()][0];
    const def = f ? shortName(f.info) + ' 그림' : '지도 그림';
    const when = (t) => { const x = new Date(t * 1000), z = (n) => String(n).padStart(2, '0'); return (x.getMonth() + 1) + '/' + x.getDate() + ' ' + z(x.getHours()) + ':' + z(x.getMinutes()); };
    d.innerHTML = '<form method="dialog" id="pcPhForm"><h2>폰으로 올리기</h2>' +
      '<p class="also">폰 웹 「필지」 → 지도 고르기 → \'PC 에서 그린 것\' 에서 보입니다. 같은 이름이 있으면 바꿔 씁니다.</p>' +
      '<label class="field">이름<input id="pcPhName" maxlength="80" required value="' + esc(def) + '"></label>' +
      '<div class="dialog-actions"><button class="btn line" type="button" id="pcPhClose">닫기</button><button class="btn pri" type="submit">올리기 (' + gj.features.length + '개)</button></div>' +
      '<h3>올린 것</h3><ul class="pc-phl" id="pcPhList"><li class="also">불러오는 중</li></ul></form>';
    d.showModal();
    const inp = d.querySelector('#pcPhName'); inp.select();
    d.querySelector('#pcPhClose').onclick = () => d.close();
    const list = async () => {
      const ul = d.querySelector('#pcPhList'); if (!ul) return;
      let ls;
      try { ls = (await fx().api('/api/biz/sketches')).sketches || []; } catch (e) { ul.innerHTML = '<li class="also">' + esc(e.message) + '</li>'; return; }
      ul.innerHTML = ls.length ? ls.map((x) => '<li><button type="button" class="pc-phn" data-name="' + esc(x.name) + '" title="이 이름으로 바꿔 올리기">' + esc(x.name) + '</button>' +
        '<small>' + x.features + '개 · ' + when(x.at) + (x.by ? ' · ' + esc(x.by) : '') + '</small>' +
        '<button type="button" class="btn sm line" data-del="' + esc(x.id) + '" data-n="' + esc(x.name) + '">지우기</button></li>').join('')
        : '<li class="also">올린 것이 없습니다</li>';
      ul.querySelectorAll('[data-name]').forEach((b) => { b.onclick = () => { inp.value = b.dataset.name; inp.focus(); }; });
      ul.querySelectorAll('[data-del]').forEach((b) => { b.onclick = async () => {
        if (!confirm('\'' + b.dataset.n + '\' 을 폰에서 지울까요? (되살릴 수 없음, PC 에 그린 것은 그대로)')) return;
        b.disabled = true;
        try { await fx().api('/api/biz/sketch/' + encodeURIComponent(b.dataset.del), { method: 'DELETE' }); fx().toast('지웠습니다: ' + b.dataset.n); } catch (e) { fx().toast(e.message, 8000); }
        list();
      }; });
    };
    list();
    d.querySelector('#pcPhForm').onsubmit = async (e) => {
      e.preventDefault();
      const name = inp.value.trim(); if (!name) return;
      try { await fx().api('/api/biz/sketch', { method: 'POST', body: JSON.stringify({ name, geojson: gj }), headers: { 'Content-Type': 'application/json' } }); fx().toast('올렸습니다: ' + name); list(); }
      catch (err) { fx().toast(err.message, 8000); }
    };
  }

  function shortName(p) {
    const m = (p.addr || '').match(/(\S+[동리가])\s+(산\s*)?([\d-]+)\s*$/);
    return m ? m[1] + ' ' + (m[2] ? '산' : '') + m[3] : (p.jibun || p.pnu);
  }
  function showPopup(p, refresh) {
    const box = document.createElement('div');
    box.innerHTML = popupHtml(p);
    const ffo = box.querySelector('[data-ffopen]'); if (ffo) ffo.addEventListener('click', () => $('#settingsBtn').click());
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
      '<div class="pc-dxf"><label>범위<select id="pcRadius">' + RADII.map((r) => '<option value="' + r + '"' + (r === ST.radius ? ' selected' : '') + '>' + (r ? '반경 ' + (r >= 1000 ? r / 1000 + 'km' : r + 'm') : '선택 필지만') + '</option>').join('') + '</select></label>' +
      '<label>등고선<select id="pcContour">' + CONTOURS.map((c) => '<option value="' + c + '"' + (c === ST.contour ? ' selected' : '') + '>' + (c ? c + 'm 간격' : '넣지 않음') + '</option>').join('') + '</select></label></div>' +
      '<button class="primary pc-dxfbtn" type="button" id="pcDxf">DXF 내보내기</button>' +
      '<button class="ghost pc-xlsx" type="button" id="pcXlsx">필지정보 엑셀 내려받기</button>' +
      '<button class="ghost pc-xlsx" type="button" id="pcBiz">이 사업에 저장 (회사 NAS)</button></div>';
    $('#pcRadius').addEventListener('change', (e) => { ST.radius = +e.target.value; try { localStorage.setItem('fx.pcRadius', ST.radius); } catch (er) { /* 무시 */ } drawRadius(); });
    $('#pcContour').addEventListener('change', (e) => { ST.contour = +e.target.value; try { localStorage.setItem('fx.pcContour2', ST.contour); } catch (er) { /* 무시 */ } });
    $('#pcDxf').addEventListener('click', exportDxf);
    $('#pcXlsx').addEventListener('click', exportXlsx);
    $('#pcBiz').addEventListener('click', saveBiz);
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
      const body = { radius: ST.radius, contour: ST.contour, parcels: [...ST.sel.values()].map(({ info: p }) => ({ pnu: p.pnu, name: shortName(p), jibun: shortName(p).split(' ').pop(), geometry: p.geometry })) };
      const r = await download('/api/parcel/dxf', body, '필지.dxf');
      fx().toast('DXF 저장: 선택 ' + ST.sel.size + '필지' + (ST.radius ? ' + 주변 ' + (r.headers.get('x-near-count') || '?') + '필지' : '') + (ST.contour ? ' + 등고선 ' + ST.contour + 'm' + contSrcText(r.headers.get('x-contour-source') || '') : ''), /dem/.test(r.headers.get('x-contour-source') || '') ? 8000 : undefined);
    } catch (e) { fx().toast(e.message); }
    bt.disabled = false; bt.textContent = 'DXF 내보내기';
  }

  function contSrcText(src) {
    const t = /dem/.test(src);
    if (/topo/.test(src)) return t ? ' (수치지형도 + 넣지 않은 곳은 추정 등고선 — 추정은 정확하지 않을 수 있음, \'_추정\' 레이어)' : ' (수치지형도)';
    if (t) return ' (수치지형도를 넣지 않은 곳이라 추정 등고선 — 정확하지 않을 수 있음. 출처: SRTM 30m / Terrain Tiles)';
    return /vworld/.test(src) ? ' (브이월드)' : '';
  }
  async function download(url, body, fallback) {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error((await r.json()).detail || '파일을 만들지 못했습니다.');
    const blob = await r.blob(); const a = document.createElement('a');
    const cd = r.headers.get('content-disposition') || ''; const m = cd.match(/filename\*=utf-8''([^;]+)/i);
    a.href = URL.createObjectURL(blob); a.download = m ? decodeURIComponent(m[1]) : fallback; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    return r;
  }
  async function selParcels(geom) {  // 고른 필지 정보 (자세한 정보가 다 올 때까지 기다림)
    await Promise.all([...ST.sel.keys()].map(loadDetail));
    await new Promise((res) => { const t = setInterval(() => { if (![...ST.sel.values()].some((x) => x.loading || x.forestLoading || x.info.forest_pending)) { clearInterval(t); res(); } }, 100); });
    return [...ST.sel.values()].map(({ info: p }) => Object.assign({ name: shortName(p), pnu: p.pnu, addr: p.addr, zipcode: p.zipcode, jimok: p.jimok,
      area: p.area, forest: p.forest, forest_guess: p.forest_guess, zone: p.zone, stand: p.stand, forest_fn: p.forest_fn, forest_fn_nodata: p.forest_fn_nodata, forest_fn_src: p.forest_fn_src, owner: p.owner, failed: p.failed },
    geom ? { geometry: p.geometry } : {}));
  }
  async function saveBiz() {
    const bt = $('#pcBiz'); bt.disabled = true;
    try {
      const parcels = await selParcels(true);
      const s = fx().state; const name = (s.design && s.design.book && s.design.book.project) || '';
      if (window.FXBiz) window.FXBiz.saveTo({ name, source: 'parcels', id: '-', what: '선택한 ' + parcels.length + '필지 정보 엑셀과 필지 경계', extra: { parcels } });
    } catch (e) { fx().toast(e.message); }
    bt.disabled = false;
  }
  async function exportXlsx() {
    const bt = $('#pcXlsx'); bt.disabled = true;
    try {
      const parcels = await selParcels(false);
      await download('/api/parcel/xlsx', { parcels }, '필지정보.xlsx');
    } catch (e) { fx().toast(e.message); }
    bt.disabled = false;
  }

  ffBind(); topoBind();  // 설정 창의 산림기능구분도·등고선 칸 (어느 화면에서 설정을 열어도)
  window.FXParcels = { open };
})();
