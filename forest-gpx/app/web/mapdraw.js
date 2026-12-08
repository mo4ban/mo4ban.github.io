// 지도 그리기·측정·글자·마커 (필지정보통합조회 지도에 붙임)
// - 한 개의 '그리기' 도구 상자: 접었다 폈다. 선·다각형 그리기, 거리·면적 재기, 글자(색상별), 마커(QGIS 기호, 색상별)
// - 그린 것은 이 PC 에 기억(localStorage), 고르면 색·굵기·크기 바꾸기·지우기, 점 끌어 고치기
// - 거리는 WGS84 타원체(Vincenty), 면적은 타원체 면적(등적 위도로 바꾼 구면 공식) — 지적 면적과 같은 방식
(function () {
  'use strict';
  const KEY = 'fx.pcDraw';
  const COLORS = [['#E5484D', '빨강'], ['#F76B15', '주황'], ['#FFD60A', '노랑'], ['#30A46C', '초록'], ['#0090FF', '파랑'],
    ['#8E4EC6', '보라'], ['#FFFFFF', '흰색'], ['#111111', '검정']];
  const WIDTHS = [[2, '가늘게'], [3.5, '보통'], [6, '굵게']];
  const SIZES = [[13, '작게'], [17, '보통'], [24, '크게']];
  // QGIS SVG 기호 (web/vendor/qgis-svg, 출처는 그 폴더 NOTICE.txt)
  // QGIS '단순 마커' 모양 (s: 로 시작) — 기호 없이 모양만 색으로
  const SHAPES = [['s:circle', '원'], ['s:square', '네모'], ['s:rsquare', '둥근 네모'], ['s:diamond', '마름모'], ['s:triangle', '삼각형'], ['s:pentagon', '오각형'], ['s:hexagon', '육각형'], ['s:octagon', '팔각형'],
    ['s:star', '별'], ['s:cross', '십자'], ['s:x', '엑스'], ['s:heart', '하트'], ['s:shield', '방패'], ['s:trapezoid', '사다리꼴'], ['s:semi', '반원'], ['s:arrow', '화살표']];
  const MARKERS = [
    ['단순 마커', SHAPES],
    ['기본', [['pin', '핀'], ['flag', '깃발'], ['star', '별'], ['cross', '십자'], ['point', '점'], ['waypoint', '경유점'], ['question', '물음표'], ['survey_point', '측량점'], ['danger', '위험'], ['boundary', '경계']]],
    ['산림', [['tree', '나무'], ['coniferous', '침엽수'], ['deciduous', '활엽수'], ['mixed_forest', '혼효림'], ['scrub', '관목'], ['grass', '풀밭'], ['swamp', '습지'], ['deer', '야생동물'], ['fish', '물고기']]],
    ['지형', [['peak', '산꼭대기'], ['hills', '언덕'], ['cave', '동굴'], ['mine', '광산'], ['quarry', '채석장'], ['spring', '샘·물'], ['ford', '여울'], ['view_point', '전망'], ['climbing', '바위'], ['ruin', '옛터'],
      ['memorial', '묘·기념물'], ['monument', '비석']]],
    ['시설', [['house', '건물'], ['hut', '산막'], ['shelter', '대피소'], ['camping', '야영'], ['temple', '절'], ['school', '학교'], ['gate', '문'], ['lift_gate', '차단기'],
      ['bollard', '말뚝'], ['stile', '계단'], ['parking', '주차'], ['car', '차'], ['bus', '버스'], ['fuel', '주유'], ['walker', '등산로'], ['helipad', '헬기장'],
      ['tower_power', '송전탑'], ['tower_comm', '통신탑'], ['water_tower', '물탱크'], ['bunker', '벙커'], ['firestation', '소방'], ['hospital', '병원'], ['information', '안내'], ['picnic', '쉼터'],
      ['bench', '의자'], ['toilets', '화장실'], ['waste_bin', '쓰레기'], ['recycling', '재활용'], ['anchor', '선착장'], ['camera', '사진']]],
  ];
  // 기호 바탕 (QGIS backgrounds 처럼)
  const FRAMES = [['pin', '풍선'], ['circle', '원'], ['square', '네모'], ['diamond', '마름모'], ['triangle', '삼각'], ['none', '기호만']];
  const MNAME = {}; MARKERS.forEach(([, l]) => l.forEach(([k, t]) => { MNAME[k] = t; }));
  const TOOLS = [
    ['line', '선 그리기', '1', '<path d="M4 18 10 9l4 5 6-9"/><circle cx="4" cy="18" r="1.6"/><circle cx="20" cy="5" r="1.6"/>'],
    ['poly', '다각형 그리기', '2', '<path d="M5 7l8-3 7 7-4 9H7z"/>'],
    ['dist', '거리 재기', '3', '<path d="M3 16 16 3l5 5L8 21z"/><path d="M7 12l2 2M10 9l1.5 1.5M13 6l2 2"/>'],
    ['area', '면적 재기', '4', '<path d="M4 5h16v14H4z" stroke-dasharray="3 2.4"/><path d="M8 15l3-6 3 4 2-2"/>'],
    ['text', '글자 넣기', '5', '<path d="M5 6V4h14v2M12 4v16M9 20h6"/>'],
    ['marker', '마커 놓기', '6', '<path d="M12 21s-6-6.2-6-11a6 6 0 0 1 12 0c0 4.8-6 11-6 11z"/><circle cx="12" cy="10" r="2.2"/>'],
  ];
  const ICON = (p, extra) => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"' + (extra || '') + '>' + p + '</svg>';
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const light = (c) => { const n = parseInt(c.slice(1), 16); return ((n >> 16) * 299 + ((n >> 8) & 255) * 587 + (n & 255) * 114) / 1000 > 150; };

  // ---------- 타원체 거리·면적 ----------
  const A = 6378137, F = 1 / 298.257223563, B = A * (1 - F), E2 = F * (2 - F), E = Math.sqrt(E2);
  const rad = (d) => d * Math.PI / 180;
  function vincenty(p, q) {
    const L0 = rad(q.lng - p.lng), U1 = Math.atan((1 - F) * Math.tan(rad(p.lat))), U2 = Math.atan((1 - F) * Math.tan(rad(q.lat)));
    const sU1 = Math.sin(U1), cU1 = Math.cos(U1), sU2 = Math.sin(U2), cU2 = Math.cos(U2);
    let l = L0, lp, it = 0, sS, cS, sig, sA, c2A, c2M;
    do {
      const sl = Math.sin(l), cl = Math.cos(l);
      sS = Math.sqrt((cU2 * sl) ** 2 + (cU1 * sU2 - sU1 * cU2 * cl) ** 2);
      if (sS === 0) return 0;
      cS = sU1 * sU2 + cU1 * cU2 * cl; sig = Math.atan2(sS, cS);
      sA = cU1 * cU2 * sl / sS; c2A = 1 - sA * sA;
      c2M = c2A ? cS - 2 * sU1 * sU2 / c2A : 0;
      const C = F / 16 * c2A * (4 + F * (4 - 3 * c2A));
      lp = l; l = L0 + (1 - C) * F * sA * (sig + C * sS * (c2M + C * cS * (-1 + 2 * c2M * c2M)));
    } while (Math.abs(l - lp) > 1e-12 && ++it < 200);
    if (it >= 200) return p.distanceTo(q);
    const u2 = c2A * (A * A - B * B) / (B * B);
    const AA = 1 + u2 / 16384 * (4096 + u2 * (-768 + u2 * (320 - 175 * u2))), BB = u2 / 1024 * (256 + u2 * (-128 + u2 * (74 - 47 * u2)));
    const dS = BB * sS * (c2M + BB / 4 * (cS * (-1 + 2 * c2M * c2M) - BB / 6 * c2M * (-3 + 4 * sS * sS) * (-3 + 4 * c2M * c2M)));
    return B * AA * (sig - dS);
  }
  const qf = (s) => (1 - E2) * (s / (1 - E2 * s * s) - 1 / (2 * E) * Math.log((1 - E * s) / (1 + E * s)));
  const QP = qf(1), RQ = A * Math.sqrt(QP / 2);
  function area(pts) {  // 타원체 면적 (m²): 등적 위도로 바꿔 등적 구(반지름 RQ)에서 구면 공식
    if (pts.length < 3) return 0;
    let s = 0;
    for (let i = 0; i < pts.length; i++) {
      const p = pts[i], q = pts[(i + 1) % pts.length];
      const b1 = Math.asin(qf(Math.sin(rad(p.lat))) / QP), b2 = Math.asin(qf(Math.sin(rad(q.lat))) / QP);
      s += rad(q.lng - p.lng) * (2 + Math.sin(b1) + Math.sin(b2));
    }
    return Math.abs(s * RQ * RQ / 2);
  }
  const length = (pts, closed) => { let d = 0; for (let i = 1; i < pts.length; i++) d += vincenty(pts[i - 1], pts[i]); if (closed && pts.length > 2) d += vincenty(pts[pts.length - 1], pts[0]); return d; };
  const fmtLen = (m) => m >= 1000 ? (m / 1000).toFixed(m >= 10000 ? 2 : 3) + ' km' : (m >= 100 ? Math.round(m) : m.toFixed(1)) + ' m';
  const fmtArea = (a) => {
    const ha = a / 10000, py = a / 3.305785;
    return { main: a >= 10000 ? ha.toFixed(ha >= 100 ? 1 : 3) + ' ha' : Math.round(a).toLocaleString('ko-KR') + ' m²',
      sub: (a >= 10000 ? Math.round(a).toLocaleString('ko-KR') + ' m² · ' : ha.toFixed(4) + ' ha · ') + Math.round(py).toLocaleString('ko-KR') + '평' };
  };

  // ---------- 마커 그림 (QGIS SVG 의 param(fill) 자리를 바꿔 색을 넣음) ----------
  const SVG = {};
  function glyph(name) {
    if (name === 'pin' || !Object.prototype.hasOwnProperty.call(MNAME, name)) return Promise.resolve('');  // 목록에 있는 기호만 (불러온 파일의 이상한 이름으로 다른 주소를 읽지 않게)
    if (!SVG[name]) {
      SVG[name] = fetch('vendor/qgis-svg/' + name + '.svg').then((r) => r.ok ? r.text() : '').then((t) => {
        t = t.replace(/<\?xml[^>]*>/, '').replace(/<!DOCTYPE[^>]*>/i, '').replace(/<script[\s\S]*?<\/script>/gi, '');
        // 아이디가 겹치지 않게 (같은 기호를 여러 개 놓아도 그라데이션이 안 깨지게)
        return t;
      }).catch(() => '');
    }
    return SVG[name];
  }
  function colorize(svg, fill, outline, ow) {
    return svg.replace(/param\(fill\)(\s*#[0-9a-fA-F]{3,8}|\s*[a-z]+)?/g, fill)
      .replace(/param\(outline\)(\s*#[0-9a-fA-F]{3,8}|\s*[a-z]+)?/g, outline)
      .replace(/param\(outline-width\)(\s*[\d.]+)?/g, String(ow))
      .replace(/param\(fill-opacity\)(\s*[\d.]+)?/g, '1').replace(/param\(outline-opacity\)(\s*[\d.]+)?/g, '1')
      .replace(/<svg\b/, '<svg class="fxd-g" preserveAspectRatio="xMidYMid meet"').replace(/\s(width|height)="[^"]*"/g, (m, a, i) => i < 400 ? '' : m);
  }
  const vbSize = (svg) => { const m = /viewBox="[\d.\-]+\s+[\d.\-]+\s+([\d.]+)\s+([\d.]+)"/.exec(svg); return m ? Math.max(+m[1], +m[2]) : 100; };
  // 단순 마커 모양 (24×24, 가운데 12,12)
  const reg = (n, r, rot) => Array.from({ length: n }, (_, i) => { const a = (rot + i * 360 / n) * Math.PI / 180; return (12 + r * Math.sin(a)).toFixed(2) + ',' + (12 - r * Math.cos(a)).toFixed(2); }).join(' ');
  const starPts = () => Array.from({ length: 10 }, (_, i) => { const a = i * 36 * Math.PI / 180, r = i % 2 ? 4.4 : 10.5; return (12 + r * Math.sin(a)).toFixed(2) + ',' + (12.6 - r * Math.cos(a)).toFixed(2); }).join(' ');
  const SHAPE_SVG = {
    circle: '<circle cx="12" cy="12" r="9"/>',
    square: '<rect x="3.5" y="3.5" width="17" height="17"/>',
    rsquare: '<rect x="3.5" y="3.5" width="17" height="17" rx="4.5"/>',
    diamond: '<polygon points="12,1.8 22.2,12 12,22.2 1.8,12"/>',
    triangle: '<polygon points="12,2.5 22,20.5 2,20.5"/>',
    pentagon: '<polygon points="' + reg(5, 10, 0) + '"/>',
    hexagon: '<polygon points="' + reg(6, 10, 0) + '"/>',
    octagon: '<polygon points="' + reg(8, 10, 22.5) + '"/>',
    star: '<polygon points="' + starPts() + '"/>',
    cross: '<path d="M9 2.5h6v6.5h6.5v6H15v6.5H9V15H2.5V9H9z"/>',
    x: '<path d="M9 2.5h6v6.5h6.5v6H15v6.5H9V15H2.5V9H9z" transform="rotate(45 12 12)"/>',
    heart: '<path d="M12 21C5 15.6 2.5 12.4 2.5 8.6A4.9 4.9 0 0 1 12 6.4a4.9 4.9 0 0 1 9.5 2.2c0 3.8-2.5 7-9.5 12.4z"/>',
    shield: '<path d="M12 2 20.5 5v6.5c0 5-3.6 8.8-8.5 10.5C7.1 20.3 3.5 16.5 3.5 11.5V5z"/>',
    trapezoid: '<polygon points="7,4.5 17,4.5 22,19.5 2,19.5"/>',
    semi: '<path d="M2.5 16a9.5 9.5 0 0 1 19 0z"/>',
    arrow: '<path d="M12 2 21 11.5h-5.5V22h-7V11.5H3z"/>',
  };
  const FRAME_SVG = {
    circle: '<circle cx="16" cy="16" r="14.5"/>',
    square: '<rect x="2" y="2" width="28" height="28" rx="6"/>',
    diamond: '<rect x="6" y="6" width="20" height="20" rx="3" transform="rotate(45 16 16)"/>',
    triangle: '<path d="M16 2.2c.9 0 1.7.5 2.2 1.3l12.6 22.4c1 1.7-.3 3.8-2.2 3.8H3.4c-1.9 0-3.2-2.1-2.2-3.8L13.8 3.5c.5-.8 1.3-1.3 2.2-1.3z"/>',
  };
  async function markerHtml(it) {
    const c = it.color || '#E5484D', lt = light(c);
    const ring = lt ? 'rgba(0,0,0,.55)' : 'rgba(255,255,255,.95)';
    const icon = it.icon || 'pin';
    const lab = (cls) => it.text ? '<span class="fxd-mlab ' + cls + '">' + esc(it.text) + '</span>' : '';
    if (icon.startsWith('s:')) {
      return '<span class="fxd-sym fxd-shp" style="--c:' + c + ';--ring:' + ring + '"><svg viewBox="0 0 24 24" aria-hidden="true">' + (SHAPE_SVG[icon.slice(2)] || SHAPE_SVG.circle) + '</svg></span>' + lab('mid');
    }
    const g = await glyph(icon);
    const ink = lt ? '#1A1A1A' : '#FFFFFF';
    const gl = g ? colorize(g, ink, ink, vbSize(g) * 0.01) : '';
    const frame = it.frame || 'pin';
    if (frame === 'none') {
      // 기호만: 기호를 고른 색으로, 둘레는 흰(밝은 색이면 검은) 테두리
      const halo = lt ? '#1A1A1A' : '#FFFFFF';
      const body = g ? colorize(g, c, halo, vbSize(g) * 0.1) : '<svg class="fxd-g" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" fill="' + c + '" stroke="' + halo + '" stroke-width="2"/></svg>';
      return '<span class="fxd-sym fxd-bare">' + body + '</span>' + lab('mid');
    }
    if (FRAME_SVG[frame]) {
      return '<span class="fxd-sym fxd-fr fr-' + frame + '" style="--c:' + c + ';--ring:' + ring + '"><svg class="fxd-frb" viewBox="0 0 32 32" aria-hidden="true">' + FRAME_SVG[frame] + '</svg>' +
        (g ? '<span class="fxd-gl">' + gl + '</span>' : '<i class="fxd-dot"></i>') + '</span>' + lab('mid');
    }
    return '<span class="fxd-sym fxd-pin" style="--c:' + c + ';--ring:' + ring + '"><svg class="fxd-pinb" viewBox="0 0 36 46" aria-hidden="true"><path d="M18 44.5c-1-1.6-15.5-16-15.5-26A15.5 15.5 0 0 1 33.5 18.5c0 10-14.5 24.4-15.5 26z"/></svg>' +
      (g ? '<span class="fxd-gl">' + gl + '</span>' : '<i class="fxd-dot"></i>') + '</span>' + lab('');
  }

  // ---------- 붙이기 ----------
  function attach(map, host, opts) {
    opts = opts || {};
    map.createPane('fxDraw').style.zIndex = 620;
    map.createPane('fxDrawLbl').style.zIndex = 645;
    const rend = L.svg({ pane: 'fxDraw', padding: 0.5 });
    const group = L.layerGroup().addTo(map);
    // 그린 것은 켤 때마다 비어 있음 — 남기려면 '저장'으로 파일(GeoJSON)에, 다시 쓰려면 '불러오기'
    let items = [], dirty = false;
    try { localStorage.removeItem(KEY); } catch (e) { /* 무시 (예전엔 PC 에 자동으로 남겼음) */ }
    let style = { color: '#FFD60A', width: 3.5, size: 17, icon: 'flag', frame: 'pin' };
    try { Object.assign(style, JSON.parse(localStorage.getItem(KEY + '.style')) || {}); } catch (e) { /* 무시 */ }
    let open = false; try { open = !!localStorage.getItem(KEY + '.open'); } catch (e) { /* 무시 */ }
    let tool = null, draft = null, sel = null, undo = [];
    const views = new Map();  // id → {layers:[], handles:[]}
    const save = () => { dirty = items.length > 0; paintDirty(); try { localStorage.setItem(KEY + '.style', JSON.stringify(style)); } catch (e) { /* 무시 */ } };
    const snapshot = () => { undo.push(JSON.stringify(items)); if (undo.length > 50) undo.shift(); };
    const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    const LL = (p) => L.latLng(p[0], p[1]);

    // ----- 도구 상자 -----
    const box = document.createElement('div');
    box.className = 'fxd-box';
    L.DomEvent.disableClickPropagation(box); L.DomEvent.disableScrollPropagation(box);
    host.appendChild(box);
    box.innerHTML =
      '<button type="button" class="fxd-fab" data-act="toggle" aria-expanded="false" title="그리기·측정 도구 (D)">' + ICON('<path d="M4 20l4.5-1 10-10a2.1 2.1 0 0 0-3-3l-10 10z"/><path d="M13.5 6.5l3 3"/>') + '<span>그리기·측정</span></button>' +
      '<div class="fxd-bar" role="toolbar" aria-label="그리기·측정 도구">' +
      TOOLS.map(([k, t, key, p]) => '<button type="button" class="fxd-t" data-tool="' + k + '" title="' + t + ' (' + key + ')" aria-label="' + t + '">' + ICON(p) + '<b>' + t.split(' ')[0] + '</b></button>').join('') +
      '<i class="fxd-sep"></i>' +
      '<button type="button" class="fxd-t fxd-sw" data-act="style" title="색·굵기·크기" aria-label="색·굵기·크기"><i class="fxd-swc"></i><b>색</b></button>' +
      '<i class="fxd-sep"></i>' +
      '<button type="button" class="fxd-t" data-act="undo" title="되돌리기 (Ctrl+Z)" aria-label="되돌리기">' + ICON('<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>') + '<b>되돌리기</b></button>' +
      '<button type="button" class="fxd-t" data-act="fsave" title="그린 것 파일로 저장 (Ctrl+S)" aria-label="저장">' + ICON('<path d="M5 3h11l3 3v15H5z"/><path d="M8 3v6h8V3"/><rect x="8" y="13" width="8" height="5" rx="1"/>') + '<b>저장</b></button>' +
      '<button type="button" class="fxd-t" data-act="fopen" title="저장한 파일 불러오기 (Ctrl+O)" aria-label="불러오기">' + ICON('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v1H3z"/><path d="M3 10h18l-2 9H5z"/>') + '<b>불러오기</b></button>' +
      '<button type="button" class="fxd-t danger" data-act="clear" title="그린 것 모두 지우기" aria-label="모두 지우기">' + ICON('<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>') + '<b>모두 지우기</b></button>' +
      (opts.onPrint ? '<i class="fxd-sep"></i><button type="button" class="fxd-t fxd-print" data-act="print" title="인쇄·PDF (Ctrl+P)" aria-label="인쇄·PDF">' + ICON('<path d="M7 9V3h10v6"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M7 14h10v7H7z"/>') + '<b>인쇄·PDF</b></button>' : '') +
      '<button type="button" class="fxd-t fxd-close" data-act="toggle" title="접기" aria-label="접기">' + ICON('<path d="M6 15l6-6 6 6"/>', ' style="transform:rotate(180deg)"') + '</button>' +
      '</div>' +
      '<div class="fxd-pop" data-pop="style" hidden></div>' +
      '<div class="fxd-pop fxd-mpop" data-pop="marker" hidden></div>' +
      '<div class="fxd-hint" hidden></div>' +
      '<div class="fxd-res" hidden></div>';
    const $ = (s) => box.querySelector(s);
    const pop = (name) => box.querySelectorAll('.fxd-pop').forEach((p) => { p.hidden = p.dataset.pop !== name || !p.hidden; });
    const closePops = () => box.querySelectorAll('.fxd-pop').forEach((p) => { p.hidden = true; });
    const setOpen = (v) => {
      open = v; box.classList.toggle('open', v); $('.fxd-fab').setAttribute('aria-expanded', String(v));
      try { localStorage.setItem(KEY + '.open', v ? '1' : ''); } catch (e) { /* 무시 */ }
      if (!v) { setTool(null); closePops(); select(null); }
    };
    const paintSwatch = () => { $('.fxd-swc').style.background = style.color; };

    function renderStylePop() {
      const it = sel && items.find((x) => x.id === sel);
      const cur = it || style;
      const type = it ? it.type : tool;
      const showW = !type || ['line', 'poly', 'dist', 'area'].includes(type);
      const showS = !type || type === 'text' || type === 'marker';
      $('[data-pop="style"]').innerHTML =
        '<p class="fxd-ph">' + (it ? '고른 것 바꾸기' : '새로 그릴 색') + '</p>' +
        '<div class="fxd-cols">' + COLORS.map(([c, t]) => '<button type="button" class="fxd-c' + (cur.color === c ? ' on' : '') + '" data-color="' + c + '" title="' + t + '" aria-label="' + t + '" style="--c:' + c + '"></button>').join('') + '</div>' +
        (showW ? '<p class="fxd-ph">선 굵기</p><div class="fxd-seg">' + WIDTHS.map(([w, t]) => '<button type="button" data-width="' + w + '" class="' + ((cur.width || 3.5) === w ? 'on' : '') + '"><i style="height:' + w + 'px"></i>' + t + '</button>').join('') + '</div>' : '') +
        (!it ? '<p class="fxd-ph">거리·면적 결과 상자</p><div class="fxd-seg"><button type="button" data-boxes="1" class="' + (style.boxes !== false ? 'on' : '') + '">모두 보이기</button><button type="button" data-boxes="0" class="' + (style.boxes === false ? 'on' : '') + '">모두 숨기기</button></div>' : '') +
        (showS ? '<p class="fxd-ph">글자·마커 크기</p><div class="fxd-seg">' + SIZES.map(([s, t]) => '<button type="button" data-size="' + s + '" class="' + ((cur.size || 17) === s ? 'on' : '') + '">' + t + '</button>').join('') + '</div>' : '') +
        (it ? '<div class="fxd-row">' + (it.type === 'text' || it.type === 'marker' ? '<button type="button" class="btn sm line" data-act="edit">' + (it.type === 'text' ? '글자 고치기' : '이름 고치기') + '</button>' : '') +
          (it.type === 'marker' ? '<button type="button" class="btn sm line" data-act="icon">기호 바꾸기</button>' : '') +
          (it.type === 'dist' || it.type === 'area' ? '<button type="button" class="btn sm line" data-act="box">' + (it.hideBox ? '결과 상자 보이기' : '결과 상자 숨기기') + '</button>' +
            (it.boxAt && !it.hideBox ? '<button type="button" class="btn sm line" data-act="boxhome">상자 제자리로</button>' : '') : '') +
          '<button type="button" class="btn sm danger" data-act="del">지우기</button></div>' : '');
    }
    function renderMarkerPop() {
      const it = sel && items.find((x) => x.id === sel && x.type === 'marker');
      const curIcon = it ? it.icon : style.icon;
      const curFrame = (it ? it.frame : style.frame) || 'pin';
      const c = it ? it.color : style.color;
      const isShape = (curIcon || '').startsWith('s:');
      const fIcon = isShape || curIcon === 'pin' ? 'flag' : curIcon;
      const pop = $('[data-pop="marker"]');
      pop.innerHTML = '<p class="fxd-ph">' + (it ? '기호 바꾸기' : '놓을 마커') + ' <small>QGIS 기호</small></p>' +
        '<div class="fxd-cols sm">' + COLORS.map(([cc, t]) => '<button type="button" class="fxd-c' + (c === cc ? ' on' : '') + '" data-mcolor="' + cc + '" title="' + t + '" style="--c:' + cc + '"></button>').join('') + '</div>' +
        '<p class="fxd-mg">바탕 모양' + (isShape ? ' <small>(단순 마커는 바탕 없음 — 아래 기호를 고르면 씀)</small>' : '') + '</p><div class="fxd-mgrid fxd-frames' + (isShape ? ' off' : '') + '">' +
          FRAMES.map(([k, t]) => '<button type="button" class="fxd-mi' + (!isShape && curFrame === k ? ' on' : '') + '" data-frame="' + k + '" title="' + t + '"><span class="fxd-miw" data-fr="' + k + '"></span><small>' + t + '</small></button>').join('') + '</div>' +
        MARKERS.map(([g, list]) => '<p class="fxd-mg">' + g + (g === '단순 마커' ? ' <small>QGIS 단순 마커 모양</small>' : '') + '</p><div class="fxd-mgrid">' + list.map(([k, t]) => '<button type="button" class="fxd-mi' + (curIcon === k ? ' on' : '') + '" data-icon="' + k + '" title="' + t + '"><span class="fxd-miw" data-ic="' + k + '"></span><small>' + t + '</small></button>').join('') + '</div>').join('');
      pop.querySelectorAll('[data-fr]').forEach(async (s) => { s.innerHTML = await markerHtml({ icon: fIcon, color: c, frame: s.dataset.fr }); });
      pop.querySelectorAll('[data-ic]').forEach(async (s) => { s.innerHTML = await markerHtml({ icon: s.dataset.ic, color: c, frame: curFrame }); });
    }

    box.addEventListener('click', (e) => {
      const b = e.target.closest('button'); if (!b) return;
      const act = b.dataset.act;
      if (act === 'toggle') { setOpen(!open); return; }
      if (b.dataset.tool) { setTool(tool === b.dataset.tool ? null : b.dataset.tool); return; }
      if (act === 'style') { renderStylePop(); pop('style'); return; }
      if (act === 'undo') { doUndo(); return; }
      if (act === 'clear') {
        if (!items.length) return;
        if (!confirm('그린 것 ' + items.length + '개를 모두 지울까요? (되돌리기로 살릴 수 있음)')) return;
        snapshot(); items = []; select(null); redrawAll(); save(); return;
      }
      if (act === 'fsave') { fileSave(); return; }
      if (act === 'fopen') { fileOpen(); return; }
      if (act === 'print') { setTool(null); select(null); closePops(); opts.onPrint(); return; }
      if (act === 'del') { if (sel) { snapshot(); items = items.filter((x) => x.id !== sel); select(null); redrawAll(); save(); closePops(); } return; }
      if (act === 'edit') { const it = items.find((x) => x.id === sel); if (it) { closePops(); editText(it); } return; }
      if (act === 'icon') { renderMarkerPop(); pop('marker'); return; }
      if (act === 'box' || act === 'boxhome') {
        const it = items.find((x) => x.id === sel); if (!it) return;
        snapshot(); if (act === 'box') it.hideBox = !it.hideBox; else delete it.boxAt;
        redraw(it); save(); renderStylePop(); return;
      }
      if (b.dataset.boxes) {
        style.boxes = b.dataset.boxes === '1';
        items.forEach((x) => { if (style.boxes) delete x.hideBox; });
        redrawAll(); save(); renderStylePop(); return;
      }
      const it = sel && items.find((x) => x.id === sel);
      if (b.dataset.color) {
        if (it) { snapshot(); it.color = b.dataset.color; redraw(it); } else { style.color = b.dataset.color; paintSwatch(); }
        save(); renderStylePop(); return;
      }
      if (b.dataset.width) { const w = +b.dataset.width; if (it) { snapshot(); it.width = w; redraw(it); } else style.width = w; save(); renderStylePop(); return; }
      if (b.dataset.size) { const s = +b.dataset.size; if (it) { snapshot(); it.size = s; redraw(it); } else style.size = s; save(); renderStylePop(); return; }
      if (b.dataset.mcolor) {
        const mi = sel && items.find((x) => x.id === sel && x.type === 'marker');
        if (mi) { snapshot(); mi.color = b.dataset.mcolor; redraw(mi); } else { style.color = b.dataset.mcolor; paintSwatch(); }
        save(); renderMarkerPop(); return;
      }
      if (b.dataset.frame) {
        const mi = sel && items.find((x) => x.id === sel && x.type === 'marker');
        if (mi) { snapshot(); mi.frame = b.dataset.frame; if ((mi.icon || '').startsWith('s:')) mi.icon = 'flag'; redraw(mi); }
        else { style.frame = b.dataset.frame; if ((style.icon || '').startsWith('s:')) style.icon = 'flag'; }
        save(); renderMarkerPop(); return;
      }
      if (b.dataset.icon) {
        const mi = sel && items.find((x) => x.id === sel && x.type === 'marker');
        if (mi) { snapshot(); mi.icon = b.dataset.icon; redraw(mi); save(); closePops(); return; }
        style.icon = b.dataset.icon; save(); closePops();
        if (tool !== 'marker') setTool('marker'); else hint();
      }
    });

    // ----- 그리기 -----
    const cont = map.getContainer();
    function hint() {
      const h = $('.fxd-hint');
      const T = {
        line: '점을 차례로 누르세요 · 끝: 두 번 누르기·Enter · 한 점 빼기: Backspace · 취소: Esc',
        poly: '꼭짓점을 차례로 누르세요 · 끝: 첫 점 누르기·두 번 누르기·Enter · 취소: Esc',
        dist: '재고 싶은 길을 따라 누르세요 · 끝: 두 번 누르기·Enter · 취소: Esc',
        area: '둘레를 따라 누르세요 · 끝: 첫 점·두 번 누르기·Enter · 취소: Esc',
        text: '글자를 넣을 곳을 누르세요',
        marker: (MNAME[style.icon] || '마커') + ' 마커를 놓을 곳을 누르세요 · 기호 바꾸기는 위 그림 버튼',
      };
      h.hidden = !tool; h.innerHTML = tool ? esc(T[tool]) + (tool === 'marker' ? ' <button type="button" class="fxd-hb" data-act="icon">기호 고르기</button>' : '') : '';
    }
    function setTool(t) {
      finishDraft(false);
      tool = t; select(null); closePops();
      box.querySelectorAll('[data-tool]').forEach((b) => b.classList.toggle('on', b.dataset.tool === t));
      cont.classList.toggle('fxd-drawing', !!t);
      map.fxTool = t;  // 필지 조회 클릭이 이걸 보고 쉼
      if (t) map.doubleClickZoom.disable(); else map.doubleClickZoom.enable();
      hint();
      if (t === 'marker' && !style.icon) { renderMarkerPop(); pop('marker'); }
    }
    function liveRes(txt) { const r = $('.fxd-res'); r.hidden = !txt; r.innerHTML = txt || ''; }

    let lastClick = 0;
    map.on('click', (e) => {
      if (!tool) { if (sel) select(null); return; }
      const p = e.latlng;
      if (tool === 'text') { placeText(p); return; }
      if (tool === 'marker') { placeMarker(p); return; }
      const now = Date.now();
      if (!draft) draft = { type: tool, pts: [], color: style.color, width: style.width };
      // 다각형: 첫 점 가까이 누르면 닫기
      if ((tool === 'poly' || tool === 'area') && draft.pts.length >= 3) {
        const a = map.latLngToContainerPoint(LL(draft.pts[0])), c = map.latLngToContainerPoint(p);
        if (a.distanceTo(c) < 12) { finishDraft(true); return; }
      }
      if (now - lastClick < 320 && draft.pts.length >= (tool === 'poly' || tool === 'area' ? 3 : 2)) { finishDraft(true); return; }
      lastClick = now;
      draft.pts.push([p.lat, p.lng]);
      drawDraft(null);
    });
    map.on('dblclick', (e) => { if (tool && draft) { L.DomEvent.stop(e); finishDraft(true); } });
    map.on('mousemove', (e) => { if (draft) drawDraft(e.latlng); });
    map.on('contextmenu', (e) => { if (draft) { L.DomEvent.stop(e); finishDraft(true); } });

    let dLayers = [];
    function drawDraft(cur) {
      dLayers.forEach((l) => map.removeLayer(l)); dLayers = [];
      if (!draft) { liveRes(''); return; }
      const pts = draft.pts.map(LL); if (cur) pts.push(cur);
      const closed = draft.type === 'poly' || draft.type === 'area';
      const st = { renderer: rend, color: draft.color, weight: draft.width, opacity: 1, interactive: false, dashArray: draft.type === 'dist' || draft.type === 'area' ? null : null };
      if (pts.length >= 2) dLayers.push((closed && pts.length >= 3 ? L.polygon(pts, { ...st, fillColor: draft.color, fillOpacity: 0.18, dashArray: '6 5' }) : L.polyline(pts, { ...st, dashArray: '6 5' })).addTo(map));
      draft.pts.forEach((q, i) => dLayers.push(L.circleMarker(LL(q), { renderer: rend, radius: i === 0 && closed ? 6 : 4, color: '#fff', weight: 2, fillColor: draft.color, fillOpacity: 1, interactive: false }).addTo(map)));
      if (draft.type === 'dist' && pts.length >= 2) liveRes('<b>' + fmtLen(length(pts)) + '</b>' + (cur ? '<small>마지막 구간 ' + fmtLen(vincenty(pts[pts.length - 2], cur)) + '</small>' : ''));
      else if (draft.type === 'area' && pts.length >= 3) { const f = fmtArea(area(pts)); liveRes('<b>' + f.main + '</b><small>' + f.sub + ' · 둘레 ' + fmtLen(length(pts, true)) + '</small>'); }
      else if (draft.type === 'area' || draft.type === 'dist') liveRes('<small>' + (draft.type === 'dist' ? '다음 점을 누르세요' : '점 3개부터 면적이 나옵니다') + '</small>');
      else liveRes('');
    }
    function finishDraft(keep) {
      if (!draft) return;
      const d = draft; draft = null; drawDraft(null);
      const need = d.type === 'poly' || d.type === 'area' ? 3 : 2;
      // 두 번 누를 때 같은 자리 점이 겹쳐 들어간 것 정리
      d.pts = d.pts.filter((p, i, a) => !i || Math.abs(p[0] - a[i - 1][0]) + Math.abs(p[1] - a[i - 1][1]) > 1e-9);
      if (keep && d.pts.length >= need) {
        snapshot(); const it = { id: uid(), ...d }; items.push(it); redraw(it); save();
        if (d.type === 'dist' || d.type === 'area') select(it.id);
      }
    }
    // 글자·이름 넣기: 지도 위 바로 그 자리에 입력 칸
    function inlineInput(latlng, init, ph, done) {
      const pt = map.latLngToContainerPoint(latlng);
      const w = document.createElement('div'); w.className = 'fxd-input';
      w.style.left = pt.x + 'px'; w.style.top = pt.y + 'px';
      w.innerHTML = '<input type="text" maxlength="80" placeholder="' + esc(ph) + '"><small>Enter 넣기 · Esc 취소</small>';
      L.DomEvent.disableClickPropagation(w); cont.appendChild(w);
      const inp = w.querySelector('input'); inp.value = init || ''; setTimeout(() => { inp.focus(); inp.select(); }, 0);
      let fin = false;
      const end = (ok) => { if (fin) return; fin = true; w.remove(); done(ok ? inp.value.trim() : null); };
      inp.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Enter') end(true); if (e.key === 'Escape') end(false); });
      inp.addEventListener('blur', () => end(true));
    }
    function placeText(p) {
      inlineInput(p, '', '넣을 글자', (t) => { if (!t) return; snapshot(); const it = { id: uid(), type: 'text', pts: [[p.lat, p.lng]], text: t, color: style.color, size: style.size }; items.push(it); redraw(it); save(); });
    }
    function placeMarker(p) {
      snapshot();
      const it = { id: uid(), type: 'marker', pts: [[p.lat, p.lng]], icon: style.icon || 'pin', frame: style.frame || 'pin', color: style.color, size: style.size, text: '' };
      items.push(it); redraw(it); save();
      inlineInput(p, '', '이름 (없으면 Enter)', (t) => { if (t) { it.text = t; redraw(it); save(); } });
    }
    function editText(it) {
      inlineInput(LL(it.pts[0]), it.text, it.type === 'text' ? '글자' : '이름', (t) => {
        if (t == null) return;
        if (it.type === 'text' && !t) { snapshot(); items = items.filter((x) => x !== it); select(null); redrawAll(); save(); return; }
        snapshot(); it.text = t; redraw(it); save();
      });
    }

    // ----- 그린 것 보이기 -----
    const lbl = (latlng, html, cls, o) => L.marker(latlng, Object.assign({ pane: 'fxDrawLbl', interactive: false, keyboard: false,
      icon: L.divIcon({ className: 'fxd-lbl', html: '<div class="fxd-lb ' + (cls || '') + '">' + html + '</div>', iconSize: null }) }, o || {}));
    // 재기 결과 상자: 숨기기(it.hideBox, 전체 style.boxes === false), 잡아 옮기기(it.boxAt), 옮기면 제자리까지 얇은 점선
    function resultBox(it, anchor, html, add, mid) {
      if (it.hideBox || style.boxes === false) return;
      const at = it.boxAt ? LL(it.boxAt) : anchor;
      const lead = [];
      const leader = (to) => {
        lead.forEach((l) => group.removeLayer(l)); lead.length = 0;
        if (!to) return;
        lead.push(L.polyline([anchor, to], { renderer: rend, color: '#000', weight: 3, opacity: 0.3, interactive: false }),
          L.polyline([anchor, to], { renderer: rend, color: '#fff', weight: 1.3, dashArray: '4 4', interactive: false }),
          L.circleMarker(anchor, { renderer: rend, radius: 2.5, color: '#fff', weight: 1, fillColor: '#111', fillOpacity: 1, interactive: false }));
        lead.forEach((l) => add(l));
      };
      if (it.boxAt) leader(at);
      const m = add(lbl(at, html, 'tot' + (it.boxAt || mid ? ' moved' : ''), { interactive: true, draggable: !tool, bubblingMouseEvents: false }));
      m.on('click', (e) => { L.DomEvent.stop(e); if (!tool) select(it.id, true); });
      m.on('dragstart', () => { snapshot(); const el = m.getElement(); if (el) el.querySelector('.fxd-lb').classList.add('moved'); });
      m.on('drag', () => leader(m.getLatLng()));
      m.on('dragend', () => { const q = m.getLatLng(); it.boxAt = [q.lat, q.lng]; save(); if (sel === it.id) renderStylePop(); });
    }
    function centroid(pts) {
      let x = 0, y = 0, a = 0;
      const P = pts.map((p) => map.options.crs.project(p));
      for (let i = 0; i < P.length; i++) { const p = P[i], q = P[(i + 1) % P.length], c = p.x * q.y - q.x * p.y; a += c; x += (p.x + q.x) * c; y += (p.y + q.y) * c; }
      if (!a) return pts[0];
      return map.options.crs.unproject(L.point(x / (3 * a), y / (3 * a)));
    }
    // 한 개 다시 그리기. 고른 선·다각형엔 꼭짓점 손잡이(끌어 고치기)
    function redraw(it) {
      const old = views.get(it.id);
      if (old) { old.layers.concat(old.handles).forEach((l) => group.removeLayer(l)); }
      const v = { layers: [], handles: [] }; views.set(it.id, v);
      shape(it, v);
      if (sel === it.id && ['line', 'poly', 'dist', 'area'].includes(it.type)) {
        it.pts.forEach((p, i) => {
          const h = L.marker(LL(p), { pane: 'fxDrawLbl', draggable: true, keyboard: false, icon: L.divIcon({ className: 'fxd-vx', iconSize: [14, 14] }) });
          h.on('dragstart', snapshot);
          h.on('drag', () => { const q = h.getLatLng(); it.pts[i] = [q.lat, q.lng]; reshape(it); });
          h.on('dragend', () => { save(); reshape(it); select(it.id, !$('[data-pop="style"]').hidden); });
          v.handles.push(h); group.addLayer(h);
        });
      }
    }
    let rafId = 0;
    function reshape(it) {  // 끄는 중: 선·글자표만 다시 (손잡이는 그대로)
      cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => { const v = views.get(it.id); if (!v) return; v.layers.forEach((l) => group.removeLayer(l)); v.layers = []; shape(it, v); });
    }
    function shape(it, v) {
      const pts = it.pts.map(LL);
      const on = (l) => { l.on('click', (e) => { if (tool) return; L.DomEvent.stop(e); select(it.id, true); }); return l; };
      const isSel = sel === it.id;
      const add = (l) => { v.layers.push(l); group.addLayer(l); return l; };
      if (it.type === 'line' || it.type === 'dist') {
        if (isSel) add(L.polyline(pts, { renderer: rend, color: '#fff', weight: it.width + 5, opacity: 0.45, interactive: false }));
        add(on(L.polyline(pts, { renderer: rend, color: it.color, weight: it.width, opacity: 1, lineCap: 'round', lineJoin: 'round' })));
        if (it.type === 'dist') {
          for (let i = 1; i < pts.length && pts.length > 2; i++) {
            const a = map.options.crs.project(pts[i - 1]), b = map.options.crs.project(pts[i]);
            add(lbl(map.options.crs.unproject(a.add(b).divideBy(2)), esc(fmtLen(vincenty(pts[i - 1], pts[i]))), 'seg'));
          }
          if (!isSel) pts.slice(0, -1).forEach((p) => add(L.circleMarker(p, { renderer: rend, radius: 3.5, color: '#fff', weight: 1.5, fillColor: it.color, fillOpacity: 1, interactive: false })));
          resultBox(it, pts[pts.length - 1], '<b>' + esc(fmtLen(length(pts))) + '</b>', add);
        }
      } else if (it.type === 'poly' || it.type === 'area') {
        if (isSel) add(L.polygon(pts, { renderer: rend, color: '#fff', weight: it.width + 5, opacity: 0.45, fill: false, interactive: false }));
        add(on(L.polygon(pts, { renderer: rend, color: it.color, weight: it.width, opacity: 1, fillColor: it.color, fillOpacity: it.type === 'area' ? 0.16 : 0.12, lineJoin: 'round' })));
        if (it.type === 'area') {
          const f = fmtArea(area(pts));
          resultBox(it, centroid(pts), '<b>' + esc(f.main) + '</b><small>' + esc(f.sub) + '</small><small>둘레 ' + esc(fmtLen(length(pts, true))) + '</small>', add, true);
        }
      } else if (it.type === 'text') {
        const dark = light(it.color);
        const m = L.marker(pts[0], { pane: 'fxDrawLbl', draggable: isSel, keyboard: false,
          icon: L.divIcon({ className: 'fxd-text' + (dark ? ' dk' : '') + (isSel ? ' sel' : ''), html: '<span style="color:' + it.color + ';font-size:' + it.size + 'px">' + esc(it.text) + '</span>', iconSize: null }) });
        m.on('dragstart', snapshot); m.on('dragend', () => { const q = m.getLatLng(); it.pts = [[q.lat, q.lng]]; save(); });
        m.on('dblclick', (e) => { L.DomEvent.stop(e); editText(it); });
        add(on(m));
      } else if (it.type === 'marker') {
        const sz = (it.size || 17) / 17;
        const m = L.marker(pts[0], { pane: 'fxDrawLbl', draggable: isSel, keyboard: false,
          icon: L.divIcon({ className: 'fxd-mk' + (isSel ? ' sel' : ''), html: '<span class="fxd-mkw" style="--s:' + sz + '"></span>', iconSize: [0, 0] }) });
        m.on('dragstart', snapshot); m.on('dragend', () => { const q = m.getLatLng(); it.pts = [[q.lat, q.lng]]; save(); });
        m.on('dblclick', (e) => { L.DomEvent.stop(e); editText(it); });
        add(on(m));
        markerHtml(it).then((h) => { const el = m.getElement(); const w = el && el.querySelector('.fxd-mkw'); if (w) w.innerHTML = h; });
      }
    }
    function redrawAll() { group.clearLayers(); views.clear(); items.forEach(redraw); }
    function select(id, showPop) {
      const prev = sel; sel = id;
      [prev, id].forEach((k) => { const it = k && items.find((x) => x.id === k); if (it) redraw(it); });
      if (id && showPop) { renderStylePop(); $('[data-pop="style"]').hidden = false; $('[data-pop="marker"]').hidden = true; if (!open) setOpen(true); }
      else closePops();
      const it = id && items.find((x) => x.id === id);
      if (it && it.type === 'dist') liveRes('<b>' + fmtLen(length(it.pts.map(LL))) + '</b><small>꼭짓점을 끌어 고칠 수 있음</small>');
      else if (it && it.type === 'area') { const P = it.pts.map(LL); const f = fmtArea(area(P)); liveRes('<b>' + f.main + '</b><small>' + f.sub + ' · 둘레 ' + fmtLen(length(P, true)) + '</small>'); }
      else if (!draft) liveRes('');
    }
    function doUndo() { if (!undo.length) return; items = JSON.parse(undo.pop()); sel = null; closePops(); redrawAll(); save(); liveRes(''); }

    // ----- 파일로 저장·불러오기 (GeoJSON — QGIS 에서도 열림) -----
    const toast = (t, ms) => { try { (window.FX && window.FX.toast ? window.FX.toast : window.fxToast || alert)(t, ms); } catch (e) { /* 무시 */ } };
    const papi = () => window.pywebview && window.pywebview.api;
    function toGeoJSON() {
      const ring = (pts) => pts.map((p) => [+p[1].toFixed(8), +p[0].toFixed(8)]);
      return {
        type: 'FeatureCollection', name: '지도 그림',
        fx: { app: '산림사업 통합', kind: 'draw', v: 1 },
        features: items.map((it) => {
          let geometry;
          if (it.type === 'line' || it.type === 'dist') geometry = { type: 'LineString', coordinates: ring(it.pts) };
          else if (it.type === 'poly' || it.type === 'area') { const r = ring(it.pts); r.push(r[0]); geometry = { type: 'Polygon', coordinates: [r] }; }
          else geometry = { type: 'Point', coordinates: ring(it.pts)[0] };
          const props = Object.assign({}, it); delete props.pts; delete props.id;
          props.fx_type = it.type; delete props.type;
          const L_ = { line: '선', poly: '다각형', dist: '거리', area: '면적', text: '글자', marker: '마커' };
          props['종류'] = L_[it.type] || it.type;
          if (it.type === 'dist' || it.type === 'line') props['거리_m'] = Math.round(length(it.pts.map(LL)) * 10) / 10;
          if (it.type === 'area' || it.type === 'poly') { const a = area(it.pts.map(LL)); props['면적_m2'] = Math.round(a * 10) / 10; props['면적_ha'] = Math.round(a / 10) / 1000; props['면적_평'] = Math.round(a / 3.305785); }
          return { type: 'Feature', properties: props, geometry };
        }),
      };
    }
    function fromGeoJSON(gj) {
      const feats = gj && gj.type === 'FeatureCollection' ? gj.features : gj && gj.type === 'Feature' ? [gj] : [];
      const out = [];
      const okColor = (c) => typeof c === 'string' && /^#[0-9a-fA-F]{6}$/.test(c) ? c : style.color;
      for (const f of feats || []) {
        const g = f && f.geometry, pr = (f && f.properties) || {};
        if (!g) continue;
        const parts = g.type.startsWith('Multi') ? g.coordinates.map((c) => ({ type: g.type.slice(5), coordinates: c })) : [g];
        for (const part of parts) {
          const ll = (c) => [+c[1], +c[0]];
          let t = pr.fx_type, pts;
          if (part.type === 'Point') { pts = [ll(part.coordinates)]; if (!['text', 'marker'].includes(t)) t = 'marker'; }
          else if (part.type === 'LineString') { pts = part.coordinates.map(ll); if (!['line', 'dist'].includes(t)) t = 'line'; }
          else if (part.type === 'Polygon') { pts = part.coordinates[0].map(ll); if (pts.length > 1 && pts[0][0] === pts[pts.length - 1][0] && pts[0][1] === pts[pts.length - 1][1]) pts.pop(); if (!['poly', 'area'].includes(t)) t = 'poly'; }
          else continue;
          if (!pts.length || pts.some((p) => !isFinite(p[0]) || !isFinite(p[1]))) continue;
          const it = { id: uid(), type: t, pts, color: okColor(pr.color), width: +pr.width || style.width, size: +pr.size || style.size };
          const txt = pr.text != null ? pr.text : (pr.name || pr.Name || pr.label || '');
          if (t === 'text' || t === 'marker') it.text = String(txt || (t === 'text' ? '글자' : ''));
          if (t === 'marker') {  // 기호·바탕은 목록에 있는 이름만
            it.icon = typeof pr.icon === 'string' && Object.prototype.hasOwnProperty.call(MNAME, pr.icon) ? pr.icon : 'pin';
            it.frame = FRAMES.some(([k]) => k === pr.frame) ? pr.frame : 'pin';
          }
          if (pr.hideBox) it.hideBox = true;
          if (Array.isArray(pr.boxAt) && pr.boxAt.length === 2) it.boxAt = [+pr.boxAt[0], +pr.boxAt[1]];
          out.push(it);
        }
      }
      return out;
    }
    const stamp = () => { const d = new Date(), z = (n) => String(n).padStart(2, '0'); return d.getFullYear() + '-' + z(d.getMonth() + 1) + '-' + z(d.getDate()); };
    let lastName = '';
    function paintDirty() {  // 저장 안 한 그린 것이 있으면 저장 단추에 점
      const b = box.querySelector('[data-act="fsave"]'); if (b) b.classList.toggle('dirty', dirty && items.length > 0);
    }
    async function fileSave() {
      if (!items.length) { toast('저장할 그린 것이 없습니다.'); return; }
      setTool(null);
      const text = JSON.stringify(toGeoJSON(), null, 1);
      const name = lastName || ((opts.fileName ? opts.fileName() : '') || '지도그림') + '_' + stamp() + '.geojson';
      if (papi() && papi().save_text) {
        const r = await papi().save_text(name, text, '지도 그림', 'geojson');
        if (r && r.ok) { dirty = false; paintDirty(); lastName = r.name; toast('저장했습니다: ' + r.name); }
        else if (r && r.error) toast('저장하지 못했습니다: ' + r.error, 8000);
        return;
      }
      const a = document.createElement('a');  // 개발 브라우저: 내려받기
      a.href = URL.createObjectURL(new Blob([text], { type: 'application/geo+json' })); a.download = name;
      document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      dirty = false; paintDirty();
    }
    function useText(text, name) {
      let got;
      try { got = fromGeoJSON(JSON.parse(text)); } catch (e) { toast('불러오지 못했습니다: GeoJSON 파일이 아닙니다.', 8000); return; }
      if (!got.length) { toast('불러올 선·면·점이 없습니다.', 6000); return; }
      snapshot();
      if (items.length && confirm('지금 그린 것 ' + items.length + '개를 지우고 불러올까요?\n(취소를 누르면 지금 것에 더해서 불러옵니다)')) items = [];
      items = items.concat(got); select(null); redrawAll(); dirty = false; paintDirty(); lastName = name || '';
      if (!open) setOpen(true);
      const b = L.latLngBounds(got.flatMap((it) => it.pts.map(LL)));
      if (b.isValid()) map.fitBounds(b, { padding: [60, 60], maxZoom: 18 });
      toast((name ? name + ' — ' : '') + got.length + '개를 불러왔습니다.');
    }
    async function fileOpen() {
      setTool(null);
      if (papi() && papi().open_text) {
        const r = await papi().open_text('지도 그림', 'geojson;json');
        if (r && r.ok) useText(r.text, r.name); else if (r && r.error) toast('열지 못했습니다: ' + r.error, 8000);
        return;
      }
      const inp = document.createElement('input');
      inp.type = 'file'; inp.accept = '.geojson,.json,application/geo+json,application/json';
      inp.onchange = () => { const f = inp.files && inp.files[0]; if (!f) return; f.text().then((t) => useText(t, f.name)); };
      inp.click();
    }

    // ----- 키보드 -----
    const keys = (e) => {
      if (!cont.isConnected || cont.offsetParent === null) return;
      if (e.target.closest && e.target.closest('input, textarea, select, [contenteditable]')) return;
      if (e.key === 'Escape') { if (draft) { draft = null; drawDraft(null); } else if (tool) setTool(null); else if (sel) select(null); else return; e.preventDefault(); return; }  // 그리기 쪽에서 쓴 Esc 는 표시해 둠 (필지 선택 취소와 겹치지 않게)
      if (e.key === 'Enter' && draft) { finishDraft(true); return; }
      if (e.key === 'Backspace' && draft) { e.preventDefault(); draft.pts.pop(); if (!draft.pts.length) draft = null; drawDraft(null); return; }
      if ((e.key === 'Delete' || e.key === 'Backspace') && sel && !draft) { e.preventDefault(); snapshot(); items = items.filter((x) => x.id !== sel); select(null); redrawAll(); save(); return; }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); doUndo(); return; }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); fileSave(); return; }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'o') { e.preventDefault(); fileOpen(); return; }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'p' && opts.onPrint) { e.preventDefault(); setTool(null); select(null); opts.onPrint(); return; }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === 'd' || e.key === 'D') { setOpen(!open); return; }
      const t = TOOLS.find((x) => x[2] === e.key);
      if (t && open) setTool(tool === t[0] ? null : t[0]);
    };
    document.addEventListener('keydown', keys);

    paintSwatch(); setOpen(open); redrawAll();
    return {
      count: () => items.length,
      busy: () => !!draft,
      stop: () => { setTool(null); select(null); closePops(); },
    };
  }

  window.FXDraw = { attach, _test: { vincenty, area, fmtLen, fmtArea } };
})();
