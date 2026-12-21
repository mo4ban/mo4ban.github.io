// 지도 인쇄·PDF (QGIS 조판처럼): 용지·방향·축척·제목·범례·축척막대·방위표를 고르고 미리 본 대로 인쇄하거나 PDF 로 저장
// 지도는 새로 만들지 않고 지금 지도(그린 것·필지·등고선·겹친 지도 그대로)를 용지 틀 안으로 옮겨 씀
(function () {
  'use strict';
  const PAPER = { A4: [210, 297], A3: [297, 420] };
  const SCALES = [0, 500, 1000, 2500, 5000, 10000, 25000, 50000];  // 0 = 화면에 맞춤
  const ARROWS = ['NorthArrow_02', 'NorthArrow_01', 'NorthArrow_04', 'NorthArrow_05', 'NorthArrow_06', 'NorthArrow_07', 'NorthArrow_09', 'NorthArrow_11'];
  const MM = 96 / 25.4;   // 인쇄 때 1mm = 3.78 CSS px
  const M = 10;           // 바깥 여백 (mm)
  const HEAD = 17, FOOT = 7;
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = (n) => Number(n).toLocaleString('ko-KR');
  const KEY = 'fx.print';
  const today = () => { const d = new Date(); return d.getFullYear() + '. ' + (d.getMonth() + 1) + '. ' + d.getDate() + '.'; };
  const ARW = {};
  const arrowSvg = (name) => ARW[name] || (ARW[name] = fetch('vendor/qgis-svg/arrows/' + name + '.svg').then((r) => r.text()).then((t) =>
    t.replace(/<\?xml[^>]*>/, '').replace(/param\(fill\)(\s*#[0-9a-fA-F]{3,8}|\s*[a-z]+)?/g, '#1F2A24').replace(/param\(outline\)(\s*#[0-9a-fA-F]{3,8}|\s*[a-z]+)?/g, '#1F2A24')
      .replace(/param\(outline-width\)(\s*[\d.]+)?/g, '1').replace(/param\((fill|outline)-opacity\)(\s*[\d.]+)?/g, '1')
      .replace(/<svg\b/, '<svg preserveAspectRatio="xMidYMid meet"').replace(/\s(width|height)="[^"]*"/, '').replace(/\s(width|height)="[^"]*"/, '')).catch(() => ''));

  // 좋은 축척막대 길이 (1·2·5 × 10ⁿ m)
  function niceLen(maxM) {
    const p = 10 ** Math.floor(Math.log10(maxM)); const f = maxM / p;
    return (f >= 5 ? 5 : f >= 2 ? 2 : 1) * p;
  }
  const fmtM = (m) => m >= 1000 ? (m / 1000) + ' km' : m + ' m';

  let ui = null;
  function open(o) {
    // o: { map, mapEl, title, subtitle, legend: async (bounds, zoom) => [{title, items:[[name, color, kind]]}], onClose }
    if (ui) return;
    let S = { paper: 'A4', land: true, hq: '4', hqv: 2, scale: 0, title: o.title || '필지정보통합조회', sub: o.subtitle || '', legend: true, bar: true, north: true, info: true, arrow: 'NorthArrow_02',
      sum: true, sumMode: 'rows', sumUnit: 'm2', sumPt: 9, sumCols: ['지번', '지목', '면적', '소유', '산림기능'], sumBox: null };
    // hqv: 위성 화질 기본값을 '최고'로 올린 판(2). 예전에 저장된 화질은 한 번만 '최고'로 바꿔 줌
    try { const v = JSON.parse(localStorage.getItem(KEY)); if (v && !v.hqv) { v.hq = '4'; v.hqv = 2; } if (v) S = { ...S, ...v, title: o.title || v.title || S.title, sub: o.subtitle != null ? o.subtitle : '' }; } catch (e) { /* 무시 */ }
    const map = o.map, el = o.mapEl;
    const home = { parent: el.parentNode, next: el.nextSibling, bounds: map.getBounds(), snap: map.options.zoomSnap, delta: map.options.zoomDelta };

    const root = document.createElement('div');
    root.className = 'pl-root';
    root.innerHTML =
      '<header class="pl-top"><div class="pl-tt"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 9V3h10v6"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M7 14h10v7H7z"/></svg><b>인쇄 · PDF</b><span>지도를 끌어 자리를 맞추세요</span></div>' +
      '<div class="pl-acts"><button type="button" class="btn line" data-a="close">닫기</button><button type="button" class="btn line" data-a="pdf">PDF 저장</button><button type="button" class="btn pri" data-a="print">인쇄</button></div></header>' +
      '<aside class="pl-side">' +
      '<section><h4>용지</h4><div class="pl-seg" data-k="paper"><button data-v="A4">A4</button><button data-v="A3">A3</button></div>' +
      '<div class="pl-seg" data-k="land"><button data-v="1"><i class="pl-pg land"></i>가로</button><button data-v=""><i class="pl-pg"></i>세로</button></div>' +
      '<h4 class="pl-h2">바탕지도 인쇄 화질</h4><div class="pl-seg" data-k="hq"><button data-v="1">보통</button><button data-v="2">고화질</button><button data-v="4">최고</button></div><p class="pl-now">고화질은 위성 사진을 더 촘촘한 타일로 받아 인쇄 (QGIS 조판처럼). 글자 크기는 그대로</p></section>' +
      '<section><h4>제목</h4><input class="pl-in" data-k="title" maxlength="60" placeholder="제목"><textarea class="pl-in" data-k="sub" rows="2" maxlength="160" placeholder="부제·메모 (없어도 됨)"></textarea></section>' +
      '<section><h4>축척</h4><select class="pl-in" data-k="scale">' + SCALES.map((n) => '<option value="' + n + '">' + (n ? '1:' + num(n) : '화면에 맞춤 (확대·축소 자유)') + '</option>').join('') + '</select><p class="pl-now"></p></section>' +
      '<section><h4>꾸미기</h4>' +
      [['legend', '범례'], ['bar', '축척 막대'], ['north', '방위표'], ['info', '좌표계·출처']].map(([k, t]) => '<label class="pl-ck"><input type="checkbox" data-k="' + k + '"><span>' + t + '</span></label>').join('') +
      '<div class="pl-arrows">' + ARROWS.map((a) => '<button type="button" data-arrow="' + a + '" title="방위표"></button>').join('') + '</div>' +
      '<p class="pl-src">방위표는 QGIS 기호</p></section>' +
      '<section class="pl-sumset"><h4>필지 요약표</h4><label class="pl-ck"><input type="checkbox" data-k="sum"><span>표 넣기 <small class="pl-sumn"></small></span></label>' +
      '<div class="pl-sumopt"><div class="pl-seg" data-k="sumMode"><button data-v="rows">필지마다 + 합계</button><button data-v="brief">요약만</button></div>' +
      '<div class="pl-seg" data-k="sumUnit"><button data-v="m2">㎡</button><button data-v="ha">ha</button><button data-v="py">평</button></div>' +
      '<div class="pl-seg pl-sumpt"><button data-pt="-">−</button><b></b><button data-pt="+">+</button></div>' +
      '<div class="pl-sumcols">' + window.FXShapes.SUM_COLS.map(([k, t]) => '<label><input type="checkbox" data-col="' + k + '">' + t + '</label>').join('') + '</div>' +
      '<p class="pl-now">표는 끌어서 옮기고, 오른쪽 아래 모서리를 끌어 폭을 바꿉니다. 글자 크기는 pt (종이 위 크기)</p></div></section>' +
      '</aside>' +
      '<main class="pl-stage"><div class="pl-wrap"><div class="pl-page"><div class="pl-head"><div class="pl-ht"><h1></h1><p></p></div><div class="pl-hm"><span class="pl-date"></span><span>산림사업 통합</span></div></div>' +
      '<div class="pl-frame"><div class="pl-mapslot"></div><div class="pl-north"></div><div class="pl-bar"></div><div class="pl-leg"></div><div class="pl-sum" hidden></div></div>' +
      '<div class="pl-foot"><span class="pl-attr"></span><span class="pl-sc"></span></div></div></div></main>' +
      '<div class="pl-veil" hidden><div><b>인쇄 준비 중</b><span>지도 그림을 다 받으면 바로 이어집니다</span></div></div>';
    document.body.appendChild(root);
    document.body.classList.add('pl-open');
    ui = root;
    const $ = (s) => root.querySelector(s);
    const page = $('.pl-page'), slot = $('.pl-mapslot');

    // 지도를 용지 틀로
    slot.appendChild(el);
    map.options.zoomSnap = 0; map.options.zoomDelta = 0.25;

    // 용지는 늘 실제 크기(1mm = 3.78px)로 놓고 미리보기는 줄여 보여 줌(transform) → 보이는 그대로 인쇄 (글자 크기도 같음)
    let k = 1;
    const paperMM = () => { const [w, h] = PAPER[S.paper]; return S.land ? [h, w] : [w, h]; };
    const latC = () => map.getCenter().lat;
    const scaleAt = (zoom, pxPerMM = MM) => 156543.03392 * Math.cos(latC() * Math.PI / 180) / 2 ** zoom * pxPerMM * 1000;  // 1:N
    const zoomFor = (n, pxPerMM = MM) => Math.log2(156543.03392 * Math.cos(latC() * Math.PI / 180) * pxPerMM * 1000 / n);
    const save = () => { try { localStorage.setItem(KEY, JSON.stringify({ ...S, title: '', sub: '' })); } catch (e) { /* 무시 */ } };

    function layout(px) {  // px: 1mm 당 화면 px (미리보기) 또는 MM (인쇄)
      const [w, h] = paperMM();
      page.style.setProperty('--u', px + 'px');
      page.style.width = w * px + 'px'; page.style.height = h * px + 'px';
      const fr = $('.pl-frame');
      fr.style.left = M * px + 'px'; fr.style.top = (M + HEAD) * px + 'px';
      fr.style.width = (w - 2 * M) * px + 'px'; fr.style.height = (h - 2 * M - HEAD - FOOT) * px + 'px';
    }
    function fit() {
      const st = $('.pl-stage'); const [w, h] = paperMM();
      layout(MM);
      k = Math.min((st.clientWidth - 64) / (w * MM), (st.clientHeight - 64) / (h * MM), 1.5);
      const wrap = $('.pl-wrap'); wrap.style.width = w * MM * k + 'px'; wrap.style.height = h * MM * k + 'px';
      page.style.transform = 'scale(' + k + ')';
      map.invalidateSize({ pan: false });
      if (S.scale) map.setZoom(zoomFor(S.scale), { animate: false });
      deco();
    }
    let legSeq = 0;
    async function deco() {
      const [w] = paperMM();
      $('.pl-head h1').textContent = S.title || '';
      const sp = $('.pl-head p'); sp.textContent = S.sub || ''; sp.hidden = !S.sub;
      $('.pl-date').textContent = today();
      const n = scaleAt(map.getZoom());
      const nr = S.scale || (n >= 1000 ? Math.round(n / 50) * 50 : Math.round(n / 10) * 10);
      $('.pl-now').textContent = S.scale ? '지도 확대·축소는 잠김 (끌어서 자리만 맞춤)' : '지금 약 1:' + num(nr);
      $('.pl-sc').textContent = (S.scale ? '축척 1:' : '축척 약 1:') + num(nr) + ' (' + S.paper + ' ' + (S.land ? '가로' : '세로') + ')';
      // 축척 막대: 틀 너비의 1/4 안쪽 좋은 길이
      const bar = $('.pl-bar'); bar.hidden = !S.bar;
      if (S.bar) {
        const maxMM = (w - 2 * M) / 4, mPerMM = nr / 1000;
        const len = niceLen(maxMM * mPerMM), barMM = len / mPerMM;
        bar.innerHTML = '<div class="pl-bars" style="width:calc(var(--u) * ' + barMM.toFixed(2) + ')"><i></i><i></i><i></i><i></i></div>' +
          '<div class="pl-barl" style="width:calc(var(--u) * ' + barMM.toFixed(2) + ')"><span>0</span><span>' + esc(fmtM(len / 2)) + '</span><span>' + esc(fmtM(len)) + '</span></div>';
      }
      const no = $('.pl-north'); no.hidden = !S.north;
      if (S.north) no.innerHTML = await arrowSvg(S.arrow);
      root.querySelectorAll('[data-arrow]').forEach((b) => b.classList.toggle('on', b.dataset.arrow === S.arrow));
      $('.pl-arrows').hidden = !S.north;
      const at = Object.keys(map.attributionControl._attributions || {}).map((s) => s.replace(/<[^>]+>/g, '').replace(/&copy;/g, '©')).filter(Boolean);
      $('.pl-attr').textContent = S.info ? '출처: ' + (at.join(' · ') || '-') + ' · 좌표계 WGS84 (웹 메르카토르)' : '';
      $('.pl-foot').classList.toggle('noinfo', !S.info);
      drawSum();
      // 범례: 지도에 보이는 것만 (산림청 지도는 화면 안 색만 골라서)
      const lg = $('.pl-leg'); lg.hidden = !S.legend;
      if (S.legend && o.legend) {
        const my = ++legSeq;
        let groups = [];
        try { groups = await o.legend(map.getBounds(), Math.round(map.getZoom())); } catch (e) { groups = []; }
        if (my !== legSeq) return;
        lg.hidden = !groups.length;
        lg.innerHTML = '<b class="pl-lgt">범례</b>' + groups.map((g) => '<div class="pl-lgg"><em>' + esc(g.title) + '</em>' + g.items.map(([t, c, k]) => '<span><i class="' + (k || 'box') + '" style="--c:' + esc(c) + '"></i>' + esc(t) + '</span>').join('') + '</div>').join('');
      }
    }
    // ----- 필지 요약표 (흰 바탕·검은 글씨 표, 끌어 옮기고 모서리로 폭 조절) -----
    const parcels = () => (o.parcels ? o.parcels() : []) || [];
    function drawSum() {
      const box = $('.pl-sum'), list = parcels();
      const on = S.sum && list.length > 0;
      box.hidden = !on;
      $('.pl-sumn').textContent = list.length ? '(고른 필지 ' + list.length + '개)' : '(고른 필지 없음)';
      $('.pl-sumopt').hidden = !S.sum;
      $('.pl-sumpt b').textContent = S.sumPt + ' pt';
      root.querySelectorAll('[data-col]').forEach((c) => { c.checked = S.sumCols.includes(c.dataset.col); c.disabled = S.sumMode !== 'rows'; });
      if (!on) return;
      const R = window.FXShapes.summarize(list, { unit: S.sumUnit });
      const cols = window.FXShapes.SUM_COLS.filter(([k]) => S.sumCols.includes(k));
      let html = '<div class="pl-sumt">' + esc(R.title) + '</div>';
      if (S.sumMode === 'rows' && cols.length) {
        const ai = cols.findIndex(([k]) => k === '면적');
        html += '<table><thead><tr>' + cols.map(([, t]) => '<th>' + esc(t) + '</th>').join('') + '</tr></thead><tbody>' +
          R.rows.map((r) => '<tr>' + cols.map(([k]) => '<td' + (k === '면적' ? ' class="n"' : '') + '>' + esc(r[k] || '-') + '</td>').join('') + '</tr>').join('') + '</tbody>' +
          '<tfoot><tr>' + (ai < 0 ? '<td colspan="' + cols.length + '">합계 ' + R.count + '필지 · ' + esc(R.total) + '</td>'
            : (ai > 0 ? '<td colspan="' + ai + '">합계 (' + R.count + '필지)</td>' : '') + '<td class="n">' + esc(R.total) + '</td>' + (cols.length - ai - 1 > 0 ? '<td colspan="' + (cols.length - ai - 1) + '"></td>' : '')) + '</tr></tfoot></table>';
      } else {
        const kv = (k, v) => '<tr><th>' + esc(k) + '</th><td>' + v + '</td></tr>';
        html += '<table class="kv"><tbody>' + kv('필지 수', R.count + '필지') + kv('면적 합계', esc(R.total)) +
          kv('소유 구분', R.byOwner.map(([k, v]) => esc(k) + ' ' + esc(v)).join('<br>')) +
          kv('산림기능', R.byFn.map(([k, v]) => esc(k) + ' ' + esc(v)).join('<br>')) + '</tbody></table>';
      }
      box.innerHTML = html + '<i class="pl-sumrz" title="끌어 폭 바꾸기"></i>';
      const b = S.sumBox || { x: 4, y: 4, w: S.sumMode === 'rows' ? Math.min(150, 26 * cols.length + 10) : 80 };
      box.style.left = 'calc(var(--u) * ' + b.x + ')'; box.style.top = 'calc(var(--u) * ' + b.y + ')'; box.style.width = 'calc(var(--u) * ' + b.w + ')';
      box.style.fontSize = S.sumPt + 'pt';
    }
    // 미리보기 화면 1mm = MM·k 화소. 끌기 끝나면 mm 로 저장
    $('.pl-sum').addEventListener('pointerdown', (e) => {
      const box = $('.pl-sum'), fr = $('.pl-frame');
      e.preventDefault(); e.stopPropagation();
      const rz = e.target.classList.contains('pl-sumrz');
      const u = MM * k, [fw, fh] = [fr.clientWidth / MM, fr.clientHeight / MM];
      const b0 = { x: box.offsetLeft / MM, y: box.offsetTop / MM, w: box.offsetWidth / MM };
      const x0 = e.clientX, y0 = e.clientY;
      const mv = (ev) => {
        const dx = (ev.clientX - x0) / u, dy = (ev.clientY - y0) / u;
        const b = rz ? { ...b0, w: Math.max(30, Math.min(fw - b0.x, b0.w + dx)) }
          : { ...b0, x: Math.max(0, Math.min(fw - b0.w, b0.x + dx)), y: Math.max(0, Math.min(fh - box.offsetHeight / MM, b0.y + dy)) };
        S.sumBox = { x: +b.x.toFixed(1), y: +b.y.toFixed(1), w: +b.w.toFixed(1) };
        box.style.left = 'calc(var(--u) * ' + S.sumBox.x + ')'; box.style.top = 'calc(var(--u) * ' + S.sumBox.y + ')'; box.style.width = 'calc(var(--u) * ' + S.sumBox.w + ')';
      };
      const up = () => { document.removeEventListener('pointermove', mv); document.removeEventListener('pointerup', up); save(); };
      document.addEventListener('pointermove', mv); document.addEventListener('pointerup', up);
    });
    root.addEventListener('change', (e) => {
      const c = e.target.closest('[data-col]'); if (!c) return;
      S.sumCols = window.FXShapes.SUM_COLS.map(([k]) => k).filter((k) => (k === c.dataset.col ? c.checked : S.sumCols.includes(k)));
      if (!S.sumCols.length) S.sumCols = ['지번'];
      S.sumBox = S.sumBox && { ...S.sumBox };  // 자리는 그대로
      save(); drawSum();
    });
    // 고른 값 화면에 반영
    function syncForm() {
      root.querySelectorAll('.pl-seg').forEach((g) => g.querySelectorAll('button').forEach((b) => b.classList.toggle('on', String(g.dataset.k === 'land' ? (S.land ? '1' : '') : S[g.dataset.k]) === b.dataset.v)));
      $('[data-k="title"]').value = S.title; $('[data-k="sub"]').value = S.sub;
      $('[data-k="scale"]').value = String(S.scale);
      root.querySelectorAll('.pl-ck input').forEach((c) => { c.checked = !!S[c.dataset.k]; });
      if (S.scale) { map.scrollWheelZoom.disable(); map.doubleClickZoom.disable(); map.touchZoom.disable(); map.boxZoom.disable(); }
      else { map.scrollWheelZoom.enable(); map.doubleClickZoom.enable(); map.touchZoom.enable(); map.boxZoom.enable(); }
    }
    root.addEventListener('click', (e) => {
      const b = e.target.closest('button'); if (!b) return;
      const g = b.closest('.pl-seg');
      if (b.dataset.pt) { S.sumPt = Math.max(6, Math.min(16, S.sumPt + (b.dataset.pt === '+' ? 0.5 : -0.5))); save(); drawSum(); return; }
      if (g && g.dataset.k) { const k = g.dataset.k; S[k] = k === 'land' ? !!b.dataset.v : b.dataset.v; save(); syncForm(); if (k === 'sumMode' || k === 'sumUnit') { drawSum(); return; } if (k !== 'hq') fit(); return; }
      if (b.dataset.arrow) { S.arrow = b.dataset.arrow; save(); deco(); return; }
      if (b.dataset.a === 'close') close();
      if (b.dataset.a === 'print') go(false);
      if (b.dataset.a === 'pdf') go(true);
    });
    root.addEventListener('input', (e) => {
      const k = e.target.dataset.k; if (!k) return;
      if (e.target.type === 'checkbox') S[k] = e.target.checked;
      else if (k === 'scale') { S.scale = +e.target.value; syncForm(); fit(); }
      else S[k] = e.target.value;
      save(); deco();
    });
    root.querySelectorAll('[data-arrow]').forEach(async (b) => { b.innerHTML = await arrowSvg(b.dataset.arrow); });
    map.on('moveend zoomend', deco);
    const onResize = () => fit();
    window.addEventListener('resize', onResize);
    const onKey = (e) => { if (e.key === 'Escape' && root.querySelector('.pl-veil').hidden) close(); if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'p') { e.preventDefault(); e.stopPropagation(); go(false); } };
    document.addEventListener('keydown', onKey, true);
    syncForm();
    const first = () => { fit(); if (!S.scale) map.fitBounds(home.bounds, { animate: false }); else map.setView(home.bounds.getCenter(), zoomFor(S.scale), { animate: false }); deco(); };  // 보던 범위 그대로
    first(); requestAnimationFrame(fit);  // 화면 그리기를 기다리지 않고 바로 (창이 가려져 있어도 용지가 잡히게)

    // ----- 인쇄 / PDF -----
    const waitTiles = (ms) => new Promise((res) => {
      const t0 = Date.now();
      const tick = () => {
        let busy = false;
        map.eachLayer((l) => { if (l.isLoading && l.isLoading()) busy = true; });
        if (o.busy && o.busy()) busy = true;
        if (!busy || Date.now() - t0 > ms) res(!busy); else setTimeout(tick, 150);
      };
      setTimeout(tick, 300);
    });
    // 고화질: QGIS 처럼 인쇄 해상도에 맞춰 더 확대된 타일을 받음. 바탕지도(위성 등)만 — tileSize 를 줄이고 zoomOffset 을 올림
    // (지번·나무 이름처럼 그림 안에 글자가 있는 지도는 글자가 작아지므로 그대로)
    function hiRes(k) {
      const base = o.baseLayer && o.baseLayer();
      if (!base || k <= 1 || !base._url) return null;
      const nz = base.options.maxNativeZoom || base.options.maxZoom || 19;
      let off = Math.round(Math.log2(k));
      while (off > 0 && Math.round(map.getZoom()) + off > nz) off--;   // 그 지도에 있는 가장 촘촘한 단계까지만
      if (!off) return null;
      const hi = L.tileLayer(base._url, { ...base.options, tileSize: 256 / 2 ** off, zoomOffset: off, maxNativeZoom: nz - off, minNativeZoom: undefined,
        updateWhenIdle: false, updateWhenZooming: false, keepBuffer: 0, crossOrigin: base.options.crossOrigin });
      hi.addTo(map); hi.bringToBack(); map.removeLayer(base);
      return { layer: hi, undo: () => { base.addTo(map); base.bringToBack(); map.removeLayer(hi); } };
    }
    // 타일 지도를 층마다 한 장의 그림(canvas)으로 붙여 인쇄 — 타일을 따로 찍으면 PDF 에 칸 사이 가는 틈 줄이 생김.
    // 칸 경계를 정수 화소로 맞춰 겹침·틈 없이 (그림만 쓰고 읽지 않으므로 다른 사이트 타일도 됨)
    function flatten(skip) {
      const fr = $('.pl-frame').getBoundingClientRect();
      const made = [];
      map.eachLayer((l) => {
        if (!(l instanceof L.GridLayer) || !l._container) return;
        if (l === skip) {  // 바탕(불투명 사진)은 타일 그대로(JPEG 라 PDF 가 작음) — 칸을 4% 키워 겹쳐 틈만 없앰
          l._container.classList.add('pl-seamless');
          made.push(() => l._container.classList.remove('pl-seamless'));
          return;
        }
        const k = 2;
        const imgs = [...l._container.querySelectorAll('img.leaflet-tile')].filter((i) => i.complete && i.naturalWidth);
        if (!imgs.length) return;
        const cv = document.createElement('canvas');
        cv.width = Math.round(fr.width * k); cv.height = Math.round(fr.height * k);
        const g = cv.getContext('2d'); g.imageSmoothingQuality = 'high';
        imgs.forEach((i) => {
          const r = i.getBoundingClientRect();
          const x0 = Math.round((r.left - fr.left) * k), y0 = Math.round((r.top - fr.top) * k);
          const x1 = Math.round((r.right - fr.left) * k), y1 = Math.round((r.bottom - fr.top) * k);
          if (x1 <= 0 || y1 <= 0 || x0 >= cv.width || y0 >= cv.height) return;
          try { g.drawImage(i, x0, y0, x1 - x0, y1 - y0); } catch (e) { /* 못 그린 칸은 건너뜀 */ }
        });
        const pane = l._container.parentNode; const pr = pane.getBoundingClientRect();
        Object.assign(cv.style, { position: 'absolute', left: (fr.left - pr.left) + 'px', top: (fr.top - pr.top) + 'px', width: fr.width + 'px', height: fr.height + 'px',
          zIndex: l._container.style.zIndex || '', opacity: l._container.style.opacity || '', pointerEvents: 'none' });
        pane.insertBefore(cv, l._container.nextSibling);
        l._container.style.visibility = 'hidden';
        made.push(() => { cv.remove(); l._container.style.visibility = ''; });
      });
      return () => made.forEach((f) => f());
    }
    // 선·면(그린 것·등고선·선택 필지 등)은 화면에서는 빠르게 그리려고 캔버스(화면 해상도 96dpi 그림)에 그림 →
    // PDF 에서 확대하면 계단처럼 깨짐. 인쇄하는 동안만 SVG(벡터)로 옮겨 그리고, 끝나면 원래대로 (같은 층(pane) 안 순서 유지)
    function toVector() {
      const moved = [], rend = {};
      map.eachLayer((l) => { if (l instanceof L.Path && l._renderer instanceof L.Canvas) moved.push(l); });
      moved.forEach((l) => {
        const pane = l.options.pane || 'overlayPane';
        const old = l.options.renderer;
        rend[pane] = rend[pane] || L.svg({ pane, padding: 0.5 });
        map.removeLayer(l); l.options.renderer = rend[pane]; map.addLayer(l);
        l._printOld = old;
      });
      return () => {
        moved.forEach((l) => {
          if (!map.hasLayer(l)) { l.options.renderer = l._printOld; delete l._printOld; return; }
          map.removeLayer(l); l.options.renderer = l._printOld; delete l._printOld; map.addLayer(l);
        });
        Object.values(rend).forEach((r) => { if (map.hasLayer(r)) map.removeLayer(r); });
      };
    }
    let pageStyle = null;
    async function go(pdf) {
      const veil = $('.pl-veil'); veil.hidden = false;
      const [w, h] = paperMM();
      pageStyle = document.createElement('style');
      pageStyle.textContent = '@page { size: ' + w + 'mm ' + h + 'mm; margin: 0 }';
      document.head.appendChild(pageStyle);
      root.classList.add('pl-printing');
      layout(MM); map.invalidateSize({ pan: false });
      const hi = hiRes(+S.hq || 1);
      const unvec = toVector();
      await deco();
      await waitTiles(20000);
      await new Promise((r) => setTimeout(r, 250));
      const unflat = flatten(hi ? hi.layer : (o.baseLayer && o.baseLayer()));
      veil.hidden = true;
      const name = (S.title || '지도').replace(/[\\/:*?"<>|]+/g, ' ').trim() + '_' + new Date().toISOString().slice(0, 10) + '.pdf';
      let note = '';
      try {
        const api = window.pywebview && window.pywebview.api;
        if (pdf && api && api.save_pdf) {
          const r = await api.save_pdf(name, w, h);
          note = r && r.ok ? 'PDF 로 저장했습니다: ' + r.path : r && r.cancel ? '' : 'PDF 저장 실패: ' + ((r && r.error) || '알 수 없음');
        } else {
          window.print();
          if (pdf) note = '인쇄 창에서 대상(프린터)을 "PDF로 저장" 으로 고르면 PDF 파일이 됩니다.';
        }
      } catch (e) { note = (pdf ? 'PDF 저장 실패: ' : '인쇄 실패: ') + e.message; }
      unflat();
      unvec();
      if (hi) hi.undo();
      root.classList.remove('pl-printing');
      pageStyle.remove(); pageStyle = null;
      fit();
      if (note && window.FX && window.FX.toast) window.FX.toast(note);
    }

    function close() {
      map.off('moveend zoomend', deco);
      window.removeEventListener('resize', onResize);
      document.removeEventListener('keydown', onKey, true);
      const b = map.getBounds();
      home.parent.insertBefore(el, home.next);
      map.options.zoomSnap = home.snap; map.options.zoomDelta = home.delta;
      map.scrollWheelZoom.enable(); map.doubleClickZoom.enable(); map.touchZoom.enable(); map.boxZoom.enable();
      root.remove(); ui = null; document.body.classList.remove('pl-open');
      map.invalidateSize({ pan: false });
      map.fitBounds(b, { animate: false });  // 용지에서 맞춘 범위를 그대로 큰 화면에
      if (o.onClose) o.onClose();
    }
  }
  window.FXPrint = { open };
})();
