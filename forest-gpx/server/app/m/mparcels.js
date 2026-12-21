// 폰 웹 「필지」 — 필지정보통합조회 보기만 (찾기 · 지도 눌러 고르기 · 합계 · 필지 정보 · 길 찾기 · 겹쳐 보기 · 내 위치)
(function () {
  'use strict';
  const F = window.FM;
  const { $, esc, api, toast, sheet } = F;
  const P = { map: null, sel: new Map(), cur: '', key: null, keyAt: 0, lay: {}, base: null, open: false, me: null, watch: null, sk: null };
  const OV0 = { cad: true, fn: false, stand: false, contour: false, sketch: true };
  let OV = Object.assign({}, OV0), BASE = 'sat';
  try { OV = Object.assign(OV, JSON.parse(localStorage.getItem('fm.pov') || '{}')); BASE = localStorage.getItem('fm.pbase') || 'sat'; } catch (e) { /* 무시 */ }
  const keepOv = () => F.save('fm.pov', JSON.stringify(OV));
  const BASES = {
    sat: ['구글 위성', () => L.tileLayer('https://mt{s}.google.com/vt/lyrs=s&x={x}&y={y}&z={z}', { subdomains: '0123', maxNativeZoom: 21, maxZoom: 21, attribution: 'Google' })],
    map: ['일반 지도', () => L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxNativeZoom: 19, maxZoom: 21, attribution: '&copy; OpenStreetMap' })],
    ter: ['지형', () => L.tileLayer('https://mt{s}.google.com/vt/lyrs=p&x={x}&y={y}&z={z}', { subdomains: '0123', maxNativeZoom: 20, maxZoom: 21, attribution: 'Google' })],
  };
  const num = (n) => n == null ? '-' : Math.round(n).toLocaleString('ko-KR');
  const shortName = (p) => { const m = (p.addr || '').match(/(\S+[동리가])\s+(산\s*)?([\d-]+)\s*$/); return m ? m[1] + ' ' + (m[2] ? '산' : '') + m[3] : (p.jibun || p.pnu); };

  async function key() {
    if (P.key && Date.now() - P.keyAt < 11 * 3600e3) return P.key;
    const r = await api('/api/m/tilekey');
    P.key = r.k; P.keyAt = Date.now();
    return P.key;
  }

  // 산림청 지도: 일부만 받으면 서버가 503 → 조금씩 더 기다리며 다시 (r = 몇 번째)
  const RetryLayer = L.TileLayer.extend({
    createTile(c, done) {
      const img = document.createElement('img'); img.alt = ''; let r = 0;
      const load = () => { img.src = this.getTileUrl(c) + '&r=' + r; };
      img.onload = () => done(null, img);
      img.onerror = () => { if (r < 8 && this._map) { r += 1; setTimeout(load, 900 * r); } else done(new Error('tile'), img); };
      load();
      return img;
    },
  });

  // ---------------- 화면 ----------------
  async function render() {
    F.main().innerHTML = '<div class="mapwrap pmap"><div id="map"></div>' +
      '<form class="psearch" id="pf" role="search"><input id="pq" type="search" placeholder="지번 찾기 (예: 신철원리 산24-3, 산24-6)" enterkeyhint="search" autocomplete="off"><button class="btn primary" aria-label="찾기">찾기</button></form>' +
      '<div class="pfabs"><button type="button" id="plyr" aria-label="지도 고르기"><svg viewBox="0 0 24 24"><path d="M12 3 3 8l9 5 9-5-9-5z"/><path d="m3 13 9 5 9-5"/></svg></button>' +
      '<button type="button" id="ploc" aria-label="내 위치"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></svg></button></div>' +
      '<span class="mapnote" id="pn"></span><div class="psheet" id="ps" hidden></div></div>';
    const m = P.map = F.S.map = L.map('map', { zoomControl: false, attributionControl: true, maxZoom: 21, minZoom: 6, preferCanvas: true });
    m.attributionControl.setPrefix(false);
    const v = JSON.parse(localStorage.getItem('fm.pview') || 'null');
    if (v) m.setView([v[0], v[1]], v[2]); else m.setView([38.2, 127.3], 11);
    m.on('moveend', () => { const c = m.getCenter(); F.save('fm.pview', JSON.stringify([c.lat, c.lng, m.getZoom()])); contour(); note(); });
    P.selLay = L.featureGroup().addTo(m);
    try { await key(); } catch (e) { toast(e.message); }
    setBase(BASE); applyOv();
    m.on('click', (e) => pickAt(e.latlng, false));
    m.on('contextmenu', (e) => pickAt(e.latlng, true));  // 길게 누르기 = 더하기
    $('#pf').addEventListener('submit', (e) => { e.preventDefault(); search($('#pq').value); });
    $('#plyr').addEventListener('click', layers);
    $('#ploc').addEventListener('click', locate);
    drawSel(false); panel();
    if (P.watch != null) { navigator.geolocation.clearWatch(P.watch); P.watch = null; P.me = null; }
  }
  function note(t) {
    const el = $('#pn'); if (!el || !P.map) return;
    const z = P.map.getZoom();
    el.textContent = t || ((OV.fn || OV.stand) && z < 11 ? '산림청 지도는 더 확대하면 보입니다' : OV.cad && z < 15 ? '지적도는 더 확대하면 보입니다' : '');
  }

  function setBase(k) {
    if (!BASES[k]) k = 'sat';
    BASE = k; F.save('fm.pbase', k);
    if (P.base) P.map.removeLayer(P.base);
    P.base = BASES[k][1]().addTo(P.map); P.base.bringToBack();
  }
  function applyOv() {
    const m = P.map; if (!m) return;
    Object.values(P.lay).forEach((l) => m.removeLayer(l)); P.lay = {};
    const k = encodeURIComponent(P.key || '');
    if (OV.cad) P.lay.cad = L.tileLayer('/api/m/tiles/cadastral/{z}/{x}/{y}?labels=1&k=' + k, { minZoom: 15, maxNativeZoom: 19, maxZoom: 21, opacity: 0.9 }).addTo(m);
    if (OV.fn) P.lay.fn = new RetryLayer('/api/m/tiles/fgis/fn/{z}/{x}/{y}?k=' + k, { minZoom: 11, maxNativeZoom: 18, maxZoom: 21, opacity: 0.55 }).addTo(m);
    if (OV.stand) P.lay.stand = new RetryLayer('/api/m/tiles/fgis/stand/{z}/{x}/{y}?k=' + k, { minZoom: 11, maxNativeZoom: 18, maxZoom: 21, opacity: 0.7 }).addTo(m);
    if (OV.contour) { P.lay.contour = L.featureGroup().addTo(m); P.ckey = ''; contour(); }
    if (OV.sketch) { P.lay.sketch = L.featureGroup().addTo(m); sketches(); }
    P.selLay.bringToFront();
    note();
  }

  // 등고선: 보이는 범위만 (14단계 이상)
  async function contour() {
    const g = P.lay.contour; if (!g || !P.map) return;
    const m = P.map, z = m.getZoom();
    if (z < 14) { g.clearLayers(); P.ckey = ''; return; }
    const b = m.getBounds(); const ck = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((x) => x.toFixed(4)).join(',') + ',' + z;
    if (ck === P.ckey) return; P.ckey = ck;
    try {
      const q = new URLSearchParams({ w: b.getWest(), s: b.getSouth(), e: b.getEast(), n: b.getNorth(), z: Math.min(z, 17), k: P.key || '' });
      const r = await fetch('/api/m/contour?' + q).then((x) => x.ok ? x.json() : Promise.reject(new Error('등고선을 못 받았습니다')));
      if (P.ckey !== ck || P.lay.contour !== g) return;
      g.clearLayers();
      L.geoJSON(r, { interactive: false, style: (f) => ({ color: '#B5652B', weight: f.properties && (f.properties.index || f.properties.major) ? 1.6 : 0.8, opacity: 0.85 }) }).addTo(g);
    } catch (e) { note(e.message); }
  }

  // PC 에서 그려 올린 것 (보기만)
  async function sketches() {
    const g = P.lay.sketch; if (!g) return;
    P.skFc = [];
    if (!P.skZoom) {  // 확대·축소하면 다시 그림 (마커·글자 크기를 지도에 맞춤)
      P.skZoom = true;
      P.map.on('zoomend', () => { const gg = P.lay.sketch; if (!gg || !P.skFc) return; gg.clearLayers(); P.skFc.forEach((fc) => drawSketch(fc, gg)); });
    }
    try {
      const ls = (await api('/api/m/sketches')).sketches;
      P.sk = ls;
      for (const s of ls) {
        const fc = await api('/api/m/sketches/' + s.id);
        if (P.lay.sketch !== g) return;
        P.skFc.push(fc); drawSketch(fc, g);
      }
    } catch (e) { /* 그린 것이 없거나 못 받음 */ }
  }
  // PC 통합조회와 같은 모양 (drawshapes.js 를 PC 와 같이 씀). 마커·기호·글자는 지도에 붙은 크기:
  // PC 에서 크기를 정한 확대 단계(z)에서 몇 단계 확대·축소했는지만큼 같이 커지고 작아짐 (z 없는 예전 그림은 그대로)
  const SH = window.FXShapes;
  const STAMP = new Set(SH.STAMPS.map(([k]) => k));
  const isLight = (c) => { const m = /^#([0-9a-f]{6})$/i.exec(c || ''); if (!m) return false; const n = parseInt(m[1], 16); return (0.299 * (n >> 16) + 0.587 * (n >> 8 & 255) + 0.114 * (n & 255)) > 186; };
  const okC = (c, d) => /^#[0-9a-fA-F]{6}$/.test(c || '') ? c : d;
  const fixed = (ll, html) => L.marker(ll, { interactive: false, keyboard: false, pane: 'skLbl', icon: L.divIcon({ className: 'skmk', iconSize: [0, 0], html }) });
  const skK = (p) => SH.zoomK(p.z, P.map ? P.map.getZoom() : NaN);
  const cap = (v) => Math.min(4000, Math.max(2, v));
  function skMarker(p, ll) {
    const c = okC(p.color, '#E5484D'), rot = +p.rot || 0, k = skK(p);
    if (STAMP.has(p.icon)) {  // 화살표·진입로 표지: PC 에서 정한 폭·높이(px)·각도 그대로
      const w = cap((+p.w || 120) * k), h = cap((+p.h || (p.icon === 'sign-entry' ? 44 : 40)) * k);
      return fixed(ll, '<span class="skst" style="width:' + w + 'px;height:' + h + 'px;transform:translate(-50%,-50%) rotate(' + rot + 'deg)">' + SH.stampSvg(p.icon, w, h, c, p.text) + '</span>');
    }
    const w = cap((+p.w || 32 * ((+p.size || 17) / 17)) * k);  // 핀 등 기호 (기준 폭 32px)
    const ring = isLight(c) ? 'rgba(0,0,0,.55)' : '#fff';
    const lab = p.text ? '<b class="sklab" style="top:' + (w * 0.15) + 'px">' + esc(p.text) + '</b>' : '';
    const sym = String(p.icon || '').startsWith('s:') || (p.frame && p.frame !== 'pin')
      ? '<svg class="sksym" style="width:' + w + 'px;height:' + w + 'px;transform:translate(-50%,-50%) rotate(' + rot + 'deg)" viewBox="0 0 32 32"><circle cx="16" cy="16" r="13" fill="' + c + '" stroke="' + ring + '" stroke-width="2"/></svg>'
      : '<svg class="sksym" style="width:' + (w * 36 / 32) + 'px;height:' + (w * 46 / 32) + 'px;transform:translate(-50%,-100%)" viewBox="0 0 36 46"><path d="M18 44.5c-1-1.6-15.5-16-15.5-26A15.5 15.5 0 0 1 33.5 18.5c0 10-14.5 24.4-15.5 26z" fill="' + c + '" stroke="' + ring + '" stroke-width="1.6"/><circle cx="18" cy="18" r="5.5" fill="' + ring + '"/></svg>';
    return fixed(ll, sym + lab);
  }
  function drawSketch(fc, g) {
    const m = g._map || P.map;
    if (m && !m.getPane('skLbl')) m.createPane('skLbl').style.zIndex = 645;
    L.geoJSON(fc, {
      interactive: false,
      style: (f) => { const p = f.properties || {}, w = Math.max(1.5, +p.width || 3.5); return { color: okC(p.color, '#FFD60A'), weight: w, dashArray: SH.dashArray(p.dash || 'solid', w), lineCap: p.dash === 'dot' ? 'round' : 'butt', fill: /Polygon/.test(f.geometry.type), fillOpacity: p.fx_type === 'area' ? 0.16 : 0.12 }; },
      pointToLayer: (f, ll) => {
        const p = f.properties || {}, c = okC(p.color, '#FFD60A');
        if (p.fx_type === 'circle' && +p.r > 0) {
          const w = +p.width || 3.5;
          return L.featureGroup([
            L.circle(ll, { radius: +p.r, color: c, weight: w, dashArray: SH.dashArray(p.dash || 'solid', w), fill: p.fill !== false, fillColor: c, fillOpacity: 0.12, interactive: false }),
            L.circleMarker(ll, { radius: 3, color: '#fff', weight: 1.5, fillColor: c, fillOpacity: 1, interactive: false })]);
        }
        if (p.fx_type === 'text') {
          const pt = +p.pt || (+p.size ? Math.round(SH.pxToPt(+p.size)) : 12);
          return fixed(ll, '<span class="sktx' + (isLight(c) ? ' dk' : '') + '" style="color:' + c + ';font-size:' + (Math.min(72, Math.max(6, pt)) * skK(p)).toFixed(2) + 'pt">' + esc(p.text || '') + '</span>');
        }
        return skMarker(p, ll);
      },
    }).addTo(g);
  }

  // ---------------- 고르기 ----------------
  async function pickAt(ll, add) {
    note('찾는 중');
    let p;
    try { p = await api('/api/m/parcel/at?lon=' + ll.lng + '&lat=' + ll.lat); } catch (e) { note(''); toast(e.message); return; }
    note('');
    if (!add && P.sel.size === 1 && P.sel.has(p.pnu)) { P.sel.clear(); P.cur = ''; drawSel(false); panel(); return; }
    if (!add) P.sel.clear();
    if (add && P.sel.has(p.pnu)) { P.sel.delete(p.pnu); if (P.cur === p.pnu) P.cur = [...P.sel.keys()][0] || ''; drawSel(false); panel(); return; }
    put(p);
  }
  async function search(text) {
    const qs = String(text || '').split(/[,，]/).map((s) => s.trim()).filter(Boolean);
    if (!qs.length) return;
    $('#pq').blur();
    // '신철원리 산24-3, 산24-6' → 두 번째부터는 앞의 동·리 이름을 붙여 찾음
    const head = (qs[0].match(/^(.*\S)\s+(산\s*)?\d[\d-]*$/) || [])[1] || '';
    const miss = [];
    note('찾는 중');
    let first = true;
    for (const q of qs) {
      const full = /^(산\s*)?\d[\d-]*$/.test(q) && head ? head + ' ' + q : q;
      try { const p = await api('/api/m/parcel/search?q=' + encodeURIComponent(full)); if (first) { P.sel.clear(); first = false; } put(p, true); } catch (e) { miss.push(q); }
    }
    note('');
    if (miss.length) toast('못 찾음: ' + miss.join(', '));
    drawSel(true);
  }
  function put(p, quiet) {
    P.sel.set(p.pnu, p); P.cur = p.pnu;
    if (!quiet) drawSel(false);
    panel();
    loadDetail(p.pnu);
  }
  async function loadDetail(pnu) {
    const p = P.sel.get(pnu); if (!p || p.loaded) return;
    try {
      const d = await api('/api/m/parcel/detail', { method: 'POST', json: { pnu, lon: p.point[0], lat: p.point[1], geometry: p.geometry } });
      if (!P.sel.has(pnu)) return;
      Object.assign(p, d); panel();
      if (d.forest_pending) {
        const f = await api('/api/m/parcel/forest', { method: 'POST', json: { pnu, geometry: p.geometry, jimok: p.jimok || '' } });
        if (!P.sel.has(pnu)) return;
        Object.assign(p, f, { forest_pending: false }); panel();
      }
    } catch (e) { p.err = e.message; panel(); }
  }
  function drawSel(fit) {
    const g = P.selLay; if (!g) return;
    g.clearLayers();
    P.sel.forEach((p) => {
      if (!p.geometry) return;
      L.geoJSON(p.geometry, { style: { color: p.pnu === P.cur ? '#FFE14D' : '#F2C230', weight: p.pnu === P.cur ? 3.5 : 2.5, fillColor: '#F2C230', fillOpacity: 0.25 } })
        .on('click', (e) => { L.DomEvent.stop(e); P.cur = p.pnu; drawSel(false); panel(); P.open = true; panel(); })
        .addTo(g);
    });
    const b = g.getBounds();
    if (fit && b.isValid()) P.map.fitBounds(b, { padding: [40, 40], maxZoom: 18 });
  }

  // ---------------- 아래 카드 ----------------
  function totals() {
    let m2 = 0, all = true;
    P.sel.forEach((p) => { if (p.area) m2 += p.area.m2; else all = false; });
    return { m2, all };
  }
  function title() {
    const ps = [...P.sel.values()]; const c = P.sel.get(P.cur) || ps[0];
    return shortName(c) + (ps.length > 1 ? ' 외 ' + (ps.length - 1) + '필지' : '');
  }
  function panel() {
    const el = $('#ps'); if (!el) return;
    if (!P.sel.size) { el.hidden = true; return; }
    el.hidden = false;
    const t = totals(); const wait = '<span class="muted">불러오는 중</span>';
    const ha = (t.m2 / 10000).toLocaleString('ko-KR', { minimumFractionDigits: 4, maximumFractionDigits: 4 });
    let h = '<button type="button" class="grab" id="pg" aria-label="' + (P.open ? '접기' : '펼치기') + '"></button>' +
      '<div class="ps-t"><b>' + esc(title()) + '</b><small>' + (P.open ? '' : '위로 밀면 자세히') + '</small></div>' +
      '<div class="sum3"><div><span>면적 합계</span><b>' + (t.m2 ? ha + ' ha' : '…') + '</b></div><div><span>평</span><b>' + (t.m2 ? num(t.m2 / 3.305785) : '…') + '</b></div><div><span>필지</span><b>' + P.sel.size + '</b></div></div>' +
      (t.all ? '' : '<p class="muted" style="margin:4px 0 0">면적을 받는 중인 필지가 있습니다</p>');
    if (P.open) {
      h += '<div class="plist">' + [...P.sel.values()].map((p) => '<button type="button" data-p="' + esc(p.pnu) + '" aria-current="' + (p.pnu === P.cur) + '"><i></i><span>' + esc(shortName(p)) + '</span>' +
        (p.jimok ? '<em class="chip ok">' + esc(p.jimok) + '</em>' : '') + '<b class="num">' + (p.area ? num(p.area.m2) + ' ㎡' : '…') + '</b></button>').join('') + '</div>';
      const p = P.sel.get(P.cur);
      if (p) {
        const a = p.area, o = p.owner;
        const row = (k, v) => '<dt>' + k + '</dt><dd>' + (v || '<span class="muted">-</span>') + '</dd>';
        const fail = (k) => (p.failed || []).includes(k) ? '<span class="err">조회 실패</span>' : '';
        const fn = p.forest_pending && !(p.forest_fn && p.forest_fn.length) ? wait : p.forest_fn_nodata ? '구분도 자료 없는 지역' : (p.forest_fn || []).map((f) => esc(f.main) + (f.pct < 100 ? ' ' + f.pct + '%' : '') + (f.sub ? ' <small>(부: ' + esc(f.sub) + ')</small>' : '')).join('<br>');
        const stand = p.forest_pending && !(p.stand && p.stand.length) ? wait : (p.stand || []).map((x) => esc(x['수종'] || '?') + (x.pct < 100 ? ' ' + x.pct + '%' : '')).join(' · ');
        h += p.loaded ? '<dl class="kv">' + row('주소', esc(p.addr)) +
          row('면적', a ? '<b>' + a.ha + ' ha</b> · ' + num(a.m2) + ' ㎡ · ' + num(a.pyeong) + ' 평' : fail('토지특성')) +
          row('소유', o && o.kind ? '<span class="chip ' + (/국유/.test(o.kind) ? 'wait' : /공유/.test(o.kind) ? 'ok' : 'none') + '">' + esc(o.kind) + '</span> ' + esc(o.agency || '') : fail('토지소유')) +
          row('산림기능', fn) + row('산지구분', esc((p.forest || []).join(', ')) + (p.forest_guess ? ' <small>(추정)</small>' : '') || fail('토지이용계획')) +
          row('용도지역', esc(p.zone || '')) + row('임상', stand) + '</dl>'
          : (p.err ? '<p class="err">' + esc(p.err) + '</p>' : '<p class="muted">' + esc(p.addr || '') + ' · 자세한 정보 받는 중</p>');
        h += '<div class="btn2"><button class="btn" type="button" id="pcopy">지번 복사</button><button class="btn primary" type="button" id="pway">길 찾기 (폰 지도 앱)</button></div>';
      }
    }
    el.innerHTML = h;
    el.classList.toggle('open', P.open);
    $('#pg').addEventListener('click', () => { P.open = !P.open; panel(); });
    let y0 = null;
    el.addEventListener('touchstart', (e) => { if (e.target.closest('.grab,.ps-t')) y0 = e.touches[0].clientY; }, { passive: true });
    el.addEventListener('touchend', (e) => { if (y0 == null) return; const dy = e.changedTouches[0].clientY - y0; y0 = null; if (Math.abs(dy) > 30) { P.open = dy < 0; panel(); } });
    el.querySelectorAll('[data-p]').forEach((b) => b.addEventListener('click', () => { P.cur = b.dataset.p; drawSel(false); panel(); loadDetail(P.cur); }));
    const cp = $('#pcopy'); if (cp) cp.addEventListener('click', copyJibun);
    const wy = $('#pway'); if (wy) wy.addEventListener('click', way);
  }
  async function copyJibun() {
    const text = [...P.sel.values()].map((p) => p.addr || shortName(p)).join('\n');
    try { await navigator.clipboard.writeText(text); toast('복사했습니다'); } catch (e) { prompt('아래 글을 복사하세요', text); }
  }
  function center(p) {
    try { const c = L.geoJSON(p.geometry).getBounds().getCenter(); return [c.lat, c.lng]; } catch (e) { return [p.point[1], p.point[0]]; }
  }
  function way() {
    const p = P.sel.get(P.cur); if (!p) return;
    const [lat, lng] = center(p); const name = shortName(p);
    sheet('<h2>' + esc(name) + ' 길 찾기</h2><p class="muted">필지 가운데로 안내합니다. 산 안쪽은 가까운 길까지만 안내될 수 있습니다.</p><div class="stack">' +
      '<a class="btn primary wide" href="https://map.kakao.com/link/to/' + encodeURIComponent(name) + ',' + lat + ',' + lng + '" target="_blank" rel="noopener">카카오맵</a>' +
      '<a class="btn wide" href="https://map.naver.com/p/directions/-/' + lng + ',' + lat + ',' + encodeURIComponent(name) + ',,/-/car" target="_blank" rel="noopener">네이버 지도</a>' +
      '<a class="btn wide" href="https://www.google.com/maps/dir/?api=1&destination=' + lat + ',' + lng + '" target="_blank" rel="noopener">구글 지도</a>' +
      '<button class="btn wide" type="button" data-close>닫기</button></div>');
  }

  // ---------------- 지도 고르기 ----------------
  function layers() {
    const sw = (k, t, sub) => '<label class="tg"><span>' + t + (sub ? '<small>' + sub + '</small>' : '') + '</span><input type="checkbox" class="swi" data-ov="' + k + '"' + (OV[k] ? ' checked' : '') + '></label>';
    sheet('<h2>지도 고르기</h2><p class="lh">바탕 지도</p><div class="bases">' +
      Object.entries(BASES).map(([k, [t]]) => '<button type="button" data-b="' + k + '" aria-pressed="' + (BASE === k) + '"><i class="b-' + k + '"></i>' + t + '</button>').join('') + '</div>' +
      '<p class="lh">겹쳐 보기</p>' + sw('cad', '지적도 · 지번', '15단계 이상 확대') + sw('fn', '산림기능', '목재생산림·산지재해방지림 등') + sw('stand', '임상도 (나무지도)') +
      sw('contour', '등고선', '14단계 이상 확대') + sw('sketch', 'PC 에서 그린 것', '필지정보통합조회에서 「폰으로」 올린 것') +
      '<ul class="skl" id="skl"><li class="muted">올린 것 불러오는 중</li></ul>' +
      '<div class="stack"><button class="btn wide" type="button" data-close>닫기</button></div>');
    document.querySelectorAll('[data-b]').forEach((b) => b.addEventListener('click', () => { setBase(b.dataset.b); document.querySelectorAll('[data-b]').forEach((x) => x.setAttribute('aria-pressed', x === b)); }));
    document.querySelectorAll('[data-ov]').forEach((c) => c.addEventListener('change', () => { OV[c.dataset.ov] = c.checked; keepOv(); applyOv(); }));
    skList();
  }
  // 지도 고르기 안: PC 에서 올린 그림 목록과 지우기 (지우면 모든 폰에서 사라짐, PC 에 그린 것은 그대로)
  async function skList() {
    const ul = $('#skl'); if (!ul) return;
    let ls;
    try { ls = (await api('/api/m/sketches')).sketches || []; } catch (e) { ul.innerHTML = '<li class="muted">' + esc(e.message) + '</li>'; return; }
    if (!$('#skl')) return;
    const when = (t) => { const x = new Date(t * 1000); return (x.getMonth() + 1) + '/' + x.getDate() + ' ' + String(x.getHours()).padStart(2, '0') + ':' + String(x.getMinutes()).padStart(2, '0'); };
    ul.innerHTML = ls.length ? ls.map((x) => '<li><span><b>' + esc(x.name) + '</b><small>' + x.features + '개 · ' + when(x.at) + (x.by ? ' · ' + esc(x.by) : '') + '</small></span>' +
      '<button class="btn" type="button" data-skdel="' + esc(x.id) + '" data-n="' + esc(x.name) + '">지우기</button></li>').join('') : '<li class="muted">올린 것이 없습니다</li>';
    ul.querySelectorAll('[data-skdel]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('\'' + b.dataset.n + '\' 을 지울까요?\n모든 폰에서 사라지고 되살릴 수 없습니다 (PC 에 그린 것은 그대로).')) return;
      b.disabled = true;
      try { await api('/api/m/sketches/' + encodeURIComponent(b.dataset.skdel), { method: 'DELETE' }); toast('지웠습니다: ' + b.dataset.n); }
      catch (e) { toast(e.message); }
      if (P.lay.sketch) { P.lay.sketch.clearLayers(); sketches(); }
      skList();
    }));
  }

  // ---------------- 내 위치 ----------------
  function locate() {
    if (!navigator.geolocation) { toast('이 폰에서는 위치를 쓸 수 없습니다'); return; }
    if (P.me && P.me.ll) { P.map.setView(P.me.ll, Math.max(P.map.getZoom(), 17)); return; }
    note('내 위치 찾는 중');
    let first = true;
    P.watch = navigator.geolocation.watchPosition((pos) => {
      if (!P.map) return;
      const ll = [pos.coords.latitude, pos.coords.longitude];
      if (!P.me) P.me = { dot: L.circleMarker(ll, { radius: 7, color: '#fff', weight: 3, fillColor: '#1E7BFF', fillOpacity: 1, interactive: false }).addTo(P.map), acc: L.circle(ll, { radius: pos.coords.accuracy, color: '#1E7BFF', weight: 0, fillOpacity: 0.12, interactive: false }).addTo(P.map) };
      P.me.ll = ll; P.me.dot.setLatLng(ll); P.me.acc.setLatLng(ll).setRadius(pos.coords.accuracy);
      if (first) { first = false; note(''); P.map.setView(ll, Math.max(P.map.getZoom(), 17)); }
    }, (err) => { note(''); toast(err.code === 1 ? '위치 권한을 허용해 주세요 (브라우저 설정)' : '내 위치를 찾지 못했습니다'); P.watch = null; }, { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 });
  }

  F.VIEWS.parcels = () => render().catch((e) => F.fail(e));
  window.FMP = {
    // 사업 상세 미니 지도의 도면 겹쳐 보기 (그림 조각 / 선·글자)
    async drawingLayer(dr) {
      if (dr.mode === 'tiles') {
        const k = encodeURIComponent(await key());
        const b = dr.bounds;
        return L.tileLayer('/api/m/drawings/' + dr.id + '/t/{z}/{x}/{y}.png?v=' + dr.version + '&k=' + k, { maxZoom: 21, maxNativeZoom: 19, opacity: 0.9, bounds: b && b.length === 4 ? [[b[1], b[0]], [b[3], b[2]]] : undefined });
      }
      const fc = await api('/api/m/drawings/' + dr.id + '/vector');
      const st = fc.styles || {};
      return L.geoJSON(fc, { interactive: false, filter: (f) => !f.properties || !f.properties.layer || st[f.properties.layer],
        style: (f) => { const s = st[(f.properties || {}).layer] || {}; return { color: s.color || '#38E1FF', weight: s.width === 'bold' ? 3 : 1.6 }; },
        pointToLayer: (f, ll) => L.marker(ll, { interactive: false, icon: L.divIcon({ className: 'sktxt', iconSize: [0, 0], html: '<span>' + esc((f.properties || {}).text || '') + '</span>' }) }) });
    },
  };
})();
