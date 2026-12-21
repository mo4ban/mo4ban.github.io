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
  const SH = window.FXShapes;
  // 도장식 기호(화살표·표지): 상자 크기·각도를 마음대로 (엑셀 그림처럼)
  const STAMP = {}; SH.STAMPS.forEach(([k, t]) => { STAMP[k] = t; });
  const isStamp = (k) => Object.prototype.hasOwnProperty.call(STAMP, k || '');
  const MNAME = {}; MARKERS.forEach(([, l]) => l.forEach(([k, t]) => { MNAME[k] = t; })); Object.assign(MNAME, STAMP);
  const LKIND = {}; SH.LINE_KINDS.forEach(([k, t]) => { LKIND[k] = t; });
  // 기호 상자 탭 (선 기호는 점을 찍어 그리는 선 — 고르면 선 그리기로)
  const MTABS = [['stamp', '화살표·표지'], ['line', '선 기호']].concat(MARKERS.map(([g]) => [g, g]));
  const PT = [8, 9, 10, 11, 12, 14, 18, 24, 36];
  const ICON_BASE = 32;  // 기존 기호(핀·원 바탕 등)의 기준 폭 px (크기 배율 1)
  // 화면 1px 이 땅에서 몇 m (웹 메르카토르)
  const mppAt = (map, lat) => 40075016.686 * Math.cos(lat * Math.PI / 180) / Math.pow(2, map.getZoom() + 8);
  const TOOLS = [
    ['line', '선 그리기', '1', '<path d="M4 18 10 9l4 5 6-9"/><circle cx="4" cy="18" r="1.6"/><circle cx="20" cy="5" r="1.6"/>'],
    ['poly', '다각형 그리기', '2', '<path d="M5 7l8-3 7 7-4 9H7z"/>'],
    ['dist', '거리 재기', '3', '<path d="M3 16 16 3l5 5L8 21z"/><path d="M7 12l2 2M10 9l1.5 1.5M13 6l2 2"/>'],
    ['area', '면적 재기', '4', '<path d="M4 5h16v14H4z" stroke-dasharray="3 2.4"/><path d="M8 15l3-6 3 4 2-2"/>'],
    ['text', '글자 넣기', '5', '<path d="M5 6V4h14v2M12 4v16M9 20h6"/>'],
    ['marker', '마커 놓기', '6', '<path d="M12 21s-6-6.2-6-11a6 6 0 0 1 12 0c0 4.8-6 11-6 11z"/><circle cx="12" cy="10" r="2.2"/>'],
    ['circle', '원 그리기', '7', '<circle cx="12" cy="12" r="8.5" stroke-dasharray="3 2.5"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><path d="M12 12h8.5"/>'],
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
    let style = { color: '#FFD60A', width: 3.5, size: 17, icon: 'flag', frame: 'pin', dash: 'solid', pt: 12, mtab: 'stamp', fill: true, showR: true };
    try { Object.assign(style, JSON.parse(localStorage.getItem(KEY + '.style')) || {}); } catch (e) { /* 무시 */ }
    let open = false; try { open = !!localStorage.getItem(KEY + '.open'); } catch (e) { /* 무시 */ }
    let tool = null, draft = null, sel = null, undo = [];
    const views = new Map();  // id → {layers:[], handles:[]}
    const save = () => { dirty = items.length > 0; paintDirty(); try { localStorage.setItem(KEY + '.style', JSON.stringify(style)); } catch (e) { /* 무시 */ } };
    const snapshot = () => { undo.push(JSON.stringify(items)); if (undo.length > 50) undo.shift(); };
    const uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    const LL = (p) => L.latLng(p[0], p[1]);
    const textPt = (it) => it.pt || (it.size ? Math.round(SH.pxToPt(it.size)) : 12);
    // 마커 크기 w·h 는 px (확대 단계 it.z 에서). 보일 때는 지도와 같이 커지고 작아짐 (아래 zk)
    function sizeOf(it) {
      if (!(it.w > 0)) {
        if (isStamp(it.icon)) { it.w = 120; it.h = it.icon === 'sign-entry' ? 44 : 40; }
        else { it.w = it.h = ICON_BASE * ((it.size || 17) / 17); }
      }
      if (!(it.h > 0)) it.h = it.w;
      delete it.wm; delete it.hm;
    }
    // 마커·기호·글자는 지도에 붙은 크기 (사용자 요청: 축소하면 같이 작아지고 확대하면 같이 커지게).
    // it.w·it.h·글자 pt 는 확대 단계 it.z 에서의 크기. 처음 그릴 때(또는 예전 그림) 지금 단계로 정함
    const zk = (it) => { if (!(typeof it.z === 'number' && isFinite(it.z))) it.z = map.getZoom(); return SH.zoomK(it.z, map.getZoom()); };
    function rebase(it) {  // 크기를 고치기 전에: 지금 보이는 크기를 지금 단계 기준으로 다시 적음
      const k = zk(it);
      if (Math.abs(k - 1) > 1e-9) {
        if (it.type === 'marker') { sizeOf(it); it.w *= k; it.h *= k; }
        else if (it.type === 'text') { it.pt = Math.round(textPt(it) * k * 2) / 2; delete it.size; }
      }
      it.z = map.getZoom();
    }
    const shownPt = (it) => Math.round(textPt(it) * zk(it) * 2) / 2;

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
      (opts.onPhone ? '<button type="button" class="fxd-t" data-act="phone" title="폰 웹(필지)에서 보이게 회사 서버에 올리기" aria-label="폰으로 올리기">' + ICON('<rect x="7" y="2.5" width="10" height="19" rx="2"/><path d="M12 14V7M9 10l3-3 3 3"/><path d="M11 18.5h2"/>') + '<b>폰으로</b></button>' : '') +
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
      const showW = !type || ['line', 'poly', 'dist', 'area', 'circle'].includes(type);
      const showS = !type || type === 'marker' && !it;
      const showD = !type || ['line', 'poly', 'dist', 'area', 'circle'].includes(type);
      const showPt = !type || type === 'text';
      const curDash = cur.dash || 'solid';
      const curPt = it ? shownPt(it) : style.pt || 12;
      if (it && it.type === 'marker') sizeOf(it);
      const num = (k, v, unit, step) => '<label class="fxd-num">' + k + ' <input type="number" data-num="' + k + '" value="' + v + '" step="' + (step || 1) + '"> ' + unit + '</label>';
      $('[data-pop="style"]').innerHTML =
        '<p class="fxd-ph">' + (it ? '고른 것 바꾸기' : '새로 그릴 색') + '</p>' +
        '<div class="fxd-cols">' + COLORS.map(([c, t]) => '<button type="button" class="fxd-c' + (cur.color === c ? ' on' : '') + '" data-color="' + c + '" title="' + t + '" aria-label="' + t + '" style="--c:' + c + '"></button>').join('') + '</div>' +
        (showW ? '<p class="fxd-ph">선 굵기</p><div class="fxd-seg">' + WIDTHS.map(([w, t]) => '<button type="button" data-width="' + w + '" class="' + ((cur.width || 3.5) === w ? 'on' : '') + '"><i style="height:' + w + 'px"></i>' + t + '</button>').join('') + '</div>' : '') +
        (!it ? '<p class="fxd-ph">거리·면적 결과 상자</p><div class="fxd-seg"><button type="button" data-boxes="1" class="' + (style.boxes !== false ? 'on' : '') + '">모두 보이기</button><button type="button" data-boxes="0" class="' + (style.boxes === false ? 'on' : '') + '">모두 숨기기</button></div>' : '') +
        (showD ? '<p class="fxd-ph">선 모양</p><div class="fxd-seg fxd-dash">' + SH.LINE_KINDS.filter(([k]) => type !== 'circle' || !['road', 'entry'].includes(k)).map(([k, t]) => '<button type="button" data-dash="' + k + '" class="' + (curDash === k ? 'on' : '') + '" title="' + t + '">' + lineSample(k, cur.color || '#FFD60A') + '<small>' + t + '</small></button>').join('') + '</div>' : '') +
        (showPt ? '<p class="fxd-ph">글자 크기 <small>pt = 인쇄했을 때 종이 위 크기</small></p><div class="fxd-seg fxd-pt"><button type="button" data-pt="-">−</button><b>' + curPt + ' pt</b><button type="button" data-pt="+">+</button></div><div class="fxd-seg fxd-pt">' + PT.map((v) => '<button type="button" data-pt="' + v + '" class="' + (curPt === v ? 'on' : '') + '">' + v + '</button>').join('') + '</div>' : '') +
        (it && it.type === 'circle' ? '<p class="fxd-ph">원</p><div class="fxd-row">' + num('반지름', Math.round(it.r * 10) / 10, 'm', 0.5) + '</div><p class="fxd-ph">원 안쪽</p>' + fillSeg(it.fill !== false) + '<div class="fxd-seg"><button type="button" data-tog="showR" class="' + (it.showR !== false ? 'on' : '') + '">반지름 글자</button></div>' : '') +
        (!it && type === 'circle' ? '<p class="fxd-ph">원 안쪽</p>' + fillSeg(style.fill !== false) + '<div class="fxd-seg"><button type="button" data-tog="showR" class="' + (style.showR !== false ? 'on' : '') + '">반지름 글자</button></div>' : '') +
        (it && it.type === 'marker' ? '<p class="fxd-ph">크기·각도 <small>모서리 끌기·위 동그라미 끌기로도</small></p><div class="fxd-row">' + num('각도', Math.round(it.rot || 0), '°') +
          num('폭', Math.round(it.w * zk(it)), 'px') + (isStamp(it.icon) ? num('높이', Math.round(it.h * zk(it)), 'px') : '') + '</div>' : '') +
        (showS ? '<p class="fxd-ph">마커 크기 <small>놓은 뒤 모서리를 끌어 바꿀 수 있음</small></p><div class="fxd-seg">' + SIZES.map(([s, t]) => '<button type="button" data-size="' + s + '" class="' + ((cur.size || 17) === s ? 'on' : '') + '">' + t + '</button>').join('') + '</div>' : '') +
        (it ? '<div class="fxd-row">' + (it.type === 'text' || it.type === 'marker' ? '<button type="button" class="btn sm line" data-act="edit">' + (it.type === 'text' ? '글자 고치기' : it.icon === 'sign-entry' ? '표지 글자 고치기' : '이름 고치기') + '</button>' : '') +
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
      // 탭: 화살표·표지 / 선 기호 / 단순 마커 / 기본 / 산림 / 지형 / 시설 (고른 기호가 있는 탭부터)
      let tab = style.mtab || 'stamp';
      if (it) tab = isStamp(curIcon) ? 'stamp' : (MARKERS.find(([, l]) => l.some(([k]) => k === curIcon)) || ['stamp'])[0];
      if (it && tab === 'line') tab = 'stamp';
      const tabs = '<div class="fxd-tabs">' + MTABS.filter(([k]) => !(it && k === 'line')).map(([k, t]) => '<button type="button" data-mtab="' + k + '" class="' + (tab === k ? 'on' : '') + '">' + t + '</button>').join('') + '</div>';
      const colors = '<div class="fxd-cols sm">' + COLORS.map(([cc, t]) => '<button type="button" class="fxd-c' + (c === cc ? ' on' : '') + '" data-mcolor="' + cc + '" title="' + t + '" style="--c:' + cc + '"></button>').join('') + '</div>';
      let body = '';
      if (tab === 'stamp') {
        body = '<div class="fxd-mgrid st">' + SH.STAMPS.map(([k, t]) => '<button type="button" class="fxd-mi' + (curIcon === k ? ' on' : '') + '" data-icon="' + k + '" title="' + t + '"><span class="fxd-stw">' + SH.stampSvg(k, 54, k === 'sign-entry' ? 22 : 18, c, '진입로') + '</span><small>' + t + '</small></button>').join('') + '</div>' +
          '<p class="fxd-note">화살표: 시작점 → 목적지 두 번 누르면 그 방향·길이로. 놓은 뒤에도 모서리를 끌어 크기, 위 동그라미를 끌어 각도</p>';
      } else if (tab === 'line') {
        body = '<div class="fxd-mgrid st">' + SH.LINE_KINDS.map(([k, t]) => '<button type="button" class="fxd-mi' + (tool === 'line' && style.dash === k ? ' on' : '') + '" data-lkind="' + k + '" title="' + t + '"><span class="fxd-stw">' + lineSample(k, c) + '</span><small>' + t + '</small></button>').join('') + '</div>' +
          '<p class="fxd-note">지도를 따라 점을 찍어 그립니다 (굽은 길도 그대로) · 끝: 두 번 누르기·Enter</p>';
      } else {
        const list = (MARKERS.find(([g]) => g === tab) || MARKERS[0])[1];
        body = (tab === '단순 마커' ? '' : '<p class="fxd-mg">바탕 모양</p><div class="fxd-mgrid fxd-frames">' +
          FRAMES.map(([k, t]) => '<button type="button" class="fxd-mi' + (!isShape && curFrame === k ? ' on' : '') + '" data-frame="' + k + '" title="' + t + '"><span class="fxd-miw" data-fr="' + k + '"></span><small>' + t + '</small></button>').join('') + '</div><p class="fxd-mg">기호</p>') +
          '<div class="fxd-mgrid">' + list.map(([k, t]) => '<button type="button" class="fxd-mi' + (curIcon === k ? ' on' : '') + '" data-icon="' + k + '" title="' + t + '"><span class="fxd-miw" data-ic="' + k + '"></span><small>' + t + '</small></button>').join('') + '</div>';
      }
      pop.innerHTML = '<p class="fxd-ph">' + (it ? '기호 바꾸기' : '놓을 기호 고르기') + '</p>' + tabs + colors + body;
      pop.querySelectorAll('[data-fr]').forEach(async (s) => { s.innerHTML = await markerHtml({ icon: fIcon, color: c, frame: s.dataset.fr }); });
      pop.querySelectorAll('[data-ic]').forEach(async (s) => { s.innerHTML = await markerHtml({ icon: s.dataset.ic, color: c, frame: curFrame }); });
    }

    box.addEventListener('change', (e) => {
      const inp = e.target.closest('input[data-num]'); if (!inp) return;
      const it = sel && items.find((x) => x.id === sel); if (!it) return;
      const v = parseFloat(inp.value); if (!isFinite(v)) return;
      snapshot();
      const k = inp.dataset.num;
      if ((k === '폭' || k === '높이') && v > 0) rebase(it);
      if (k === '각도') it.rot = ((v % 360) + 360) % 360;
      else if (k === '폭' && v > 0) { if (!isStamp(it.icon)) it.h = v; it.w = v; }
      else if (k === '높이' && v > 0) it.h = v;
      else if (k === '반지름' && v > 0) it.r = v;
      redraw(it); save();
    });
    // 원 안쪽: 투명(색 없음) / 옅게 채우기
    const fillSeg = (on) => '<div class="fxd-seg"><button type="button" data-fill="0" class="' + (on ? '' : 'on') + '">투명 (색 없음)</button><button type="button" data-fill="1" class="' + (on ? 'on' : '') + '">옅게 채우기</button></div>';
    // 선 기호 견본 (기호 상자·선 모양 단추)
    function lineSample(k, c) {
      const y = 9, d = SH.dashArray(k, 2.5);
      let g = '';
      if (k === 'double') g = '<path d="M2 6H52M2 12H52" stroke="' + c + '" stroke-width="1.6"/>';
      else if (k === 'road') g = '<path d="M2 9H52" stroke="' + c + '" stroke-width="8"/><path d="M2 9H52" stroke="#fff" stroke-width="4.4"/>';
      else if (k === 'entry') g = '<path d="M2 9H52" stroke="' + c + '" stroke-width="2.5"/>' + [16, 34, 52].map((x) => '<path d="M' + (x - 7) + ' 4L' + x + ' 9L' + (x - 7) + ' 14Z" fill="' + c + '"/>').join('');
      else g = '<path d="M2 ' + y + 'H52" stroke="' + c + '" stroke-width="2.5"' + (d ? ' stroke-dasharray="' + d + '"' : '') + (k === 'dot' ? ' stroke-linecap="round"' : '') + '/>';
      return '<svg viewBox="0 0 54 18" width="54" height="18" fill="none">' + g + '</svg>';
    }

    box.addEventListener('click', (e) => {
      const b = e.target.closest('button'); if (!b) return;
      const act = b.dataset.act;
      if (b.dataset.mtab) { style.mtab = b.dataset.mtab; save(); renderMarkerPop(); return; }
      if (b.dataset.lkind) { style.dash = b.dataset.lkind; save(); closePops(); setTool('line'); return; }
      if (b.dataset.dash) { const it0 = sel && items.find((x) => x.id === sel); if (it0) { snapshot(); it0.dash = b.dataset.dash; redraw(it0); } else style.dash = b.dataset.dash; save(); renderStylePop(); return; }
      if (b.dataset.pt) { const it0 = sel && items.find((x) => x.id === sel); if (it0) rebase(it0); const v = b.dataset.pt === '+' || b.dataset.pt === '-' ? Math.min(72, Math.max(6, ((it0 ? textPt(it0) : style.pt) || 12) + (b.dataset.pt === '+' ? 1 : -1))) : +b.dataset.pt;
        if (it0) { snapshot(); it0.pt = v; delete it0.size; redraw(it0); } else style.pt = v; save(); renderStylePop(); return; }
      if (b.dataset.fill) { const it0 = sel && items.find((x) => x.id === sel); const v = b.dataset.fill === '1'; if (it0) { snapshot(); it0.fill = v; redraw(it0); } else style.fill = v; save(); renderStylePop(); return; }
      if (b.dataset.tog) { const it0 = sel && items.find((x) => x.id === sel); const k = b.dataset.tog; if (it0) { snapshot(); it0[k] = !(it0[k] !== false); redraw(it0); } else style[k] = !(style[k] !== false); save(); renderStylePop(); return; }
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
      if (act === 'phone') { if (!items.length) { toast('올릴 그린 것이 없습니다.'); return; } setTool(null); opts.onPhone(toGeoJSON()); return; }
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
        style.icon = b.dataset.icon; save();
        if (tool !== 'marker') setTool('marker'); closePops(); hint();
      }
    });

    // ----- 그리기 -----
    const cont = map.getContainer();
    function hint() {
      const h = $('.fxd-hint');
      const T = {
        line: (style.dash && style.dash !== 'solid' ? LKIND[style.dash] + ' — ' : '') + '점을 차례로 누르세요 · 끝: 두 번 누르기·Enter · 한 점 빼기: Backspace · 취소: Esc',
        poly: '꼭짓점을 차례로 누르세요 · 끝: 첫 점 누르기·두 번 누르기·Enter · 취소: Esc',
        dist: '재고 싶은 길을 따라 누르세요 · 끝: 두 번 누르기·Enter · 취소: Esc',
        area: '둘레를 따라 누르세요 · 끝: 첫 점·두 번 누르기·Enter · 취소: Esc',
        text: '글자를 넣을 곳을 누르세요',
        marker: isArrow(style.icon) ? '‘' + MNAME[style.icon] + '’ 시작점을 누르고, 가리킬 곳(목적지)을 누르세요 · 끝: Esc'
          : '‘' + (MNAME[style.icon] || '마커') + '’ 놓을 곳을 누르세요 · 계속 놓을 수 있음 · 끝: Esc',
        circle: '원의 중심을 누르고, 반지름이 될 곳을 한 번 더 누르세요 · 취소: Esc',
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
      if (t === 'marker') { if (!open) setOpen(true); renderMarkerPop(); $('[data-pop="marker"]').hidden = false; }
    }
    function liveRes(txt) { const r = $('.fxd-res'); r.hidden = !txt; r.innerHTML = txt || ''; }

    let lastClick = 0;
    map.on('click', (e) => {
      if (Date.now() - grabbedAt < 350) return;  // 손잡이 끌기를 끝낸 누름
      if (!tool) { if (sel) select(null); return; }
      const p = e.latlng;
      if (tool === 'text') { placeText(p); return; }
      if (tool === 'marker') {
        // 화살표: 처음 점(꼬리) → 목적지(머리) 두 번 누르면 그 방향·길이로 (진입로 표지는 한 번 누르기)
        if (isArrow(style.icon)) {
          if (!draft) { draft = { type: 'arrow', a: [p.lat, p.lng] }; drawDraft(null); return; }
          const a = LL(draft.a); draft = null; drawDraft(null); placeArrow(a, p); return;
        }
        placeMarker(p); return;
      }
      if (tool === 'circle') {
        if (!draft) { draft = { type: 'circle', pts: [[p.lat, p.lng]], r: 0, color: style.color, width: style.width, dash: style.dash === 'road' || style.dash === 'entry' ? 'solid' : style.dash, fill: style.fill !== false, showR: style.showR !== false }; drawDraft(null); return; }
        draft.r = vincenty(LL(draft.pts[0]), p); finishDraft(true); return;
      }
      const now = Date.now();
      if (!draft) draft = { type: tool, pts: [], color: style.color, width: style.width, dash: style.dash || 'solid' };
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
      if (draft.type === 'arrow') {
        const a = LL(draft.a);
        dLayers.push(L.circleMarker(a, { renderer: rend, radius: 4, color: '#fff', weight: 2, fillColor: style.color, fillOpacity: 1, interactive: false }).addTo(map));
        if (cur) {
          const g = arrowGeom(a, cur);
          dLayers.push(L.marker(g.mid, { pane: 'fxDrawLbl', interactive: false, keyboard: false, opacity: 0.75,
            icon: L.divIcon({ className: 'fxd-mk', html: stampHtml(style.icon, g.w, g.h, g.rot, style.color, ''), iconSize: [0, 0] }) }).addTo(map));
          liveRes('<b>' + Math.round(g.rot) + '°</b><small>목적지를 누르면 화살표 · 취소: Esc</small>');
        } else liveRes('<small>화살표가 가리킬 곳(목적지)을 누르세요</small>');
        return;
      }
      if (draft.type === 'circle') {
        const c = LL(draft.pts[0]);
        dLayers.push(L.circleMarker(c, { renderer: rend, radius: 4, color: '#fff', weight: 2, fillColor: draft.color, fillOpacity: 1, interactive: false }).addTo(map));
        if (cur) {
          const r = vincenty(c, cur);
          dLayers.push(L.circle(c, { renderer: rend, radius: r, color: draft.color, weight: draft.width, dashArray: '6 5', fillColor: draft.color, fillOpacity: draft.fill ? 0.12 : 0, interactive: false }).addTo(map),
            L.polyline([c, cur], { renderer: rend, color: '#fff', weight: 1.3, dashArray: '4 4', interactive: false }).addTo(map));
          liveRes('<b>반지름 ' + fmtLen(r) + '</b><small>한 번 더 누르면 원 · 반지름은 나중에 숫자로도</small>');
        } else liveRes('<small>반지름이 될 곳을 누르세요</small>');
        return;
      }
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
      if (d.type === 'arrow') return;
      if (d.type === 'circle') {
        if (keep && d.r > 0.5) { snapshot(); const it = { id: uid(), ...d }; items.push(it); redraw(it); save(); select(it.id); }
        return;
      }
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
      inlineInput(p, '', '넣을 글자', (t) => { if (!t) return; snapshot(); const it = { id: uid(), type: 'text', pts: [[p.lat, p.lng]], text: t, color: style.color, pt: style.pt || 12 }; items.push(it); redraw(it); save(); });
    }
    const isArrow = (k) => isStamp(k) && k !== 'sign-entry';
    function stampHtml(icon, w, h, rot, color, text) {
      return '<span class="fxd-st" style="width:' + w.toFixed(1) + 'px;height:' + h.toFixed(1) + 'px;transform:translate(-50%,-50%) rotate(' + rot + 'deg)">' + SH.stampSvg(icon, w, h, color, text) + '</span>';
    }
    // 꼬리 a → 머리 b: 가운데 자리, 길이(px), 굵기(px), 각도(오른쪽 0°, 시계 방향)
    function arrowGeom(a, b) {
      const A = map.latLngToContainerPoint(a), B = map.latLngToContainerPoint(b);
      const dx = B.x - A.x, dy = B.y - A.y, w = Math.max(12, Math.hypot(dx, dy));
      return { mid: map.containerPointToLatLng([(A.x + B.x) / 2, (A.y + B.y) / 2]), w, h: Math.max(14, Math.min(40, w * 0.35)),
        rot: ((Math.atan2(dy, dx) * 180 / Math.PI) + 360) % 360 };
    }
    function placeArrow(a, b) {
      const g = arrowGeom(a, b);
      if (g.w < 16) { placeMarker(a); return; }  // 같은 곳을 두 번 누르면 기본 크기로
      snapshot();
      const it = { id: uid(), type: 'marker', pts: [[g.mid.lat, g.mid.lng]], icon: style.icon, frame: style.frame || 'pin', color: style.color, text: '', rot: Math.round(g.rot * 10) / 10, w: Math.round(g.w), h: Math.round(g.h) };
      items.push(it); redraw(it); save(); select(it.id);
    }
    function placeMarker(p) {
      snapshot();
      const icon = style.icon || 'pin';
      const it = { id: uid(), type: 'marker', pts: [[p.lat, p.lng]], icon, frame: style.frame || 'pin', color: style.color, size: style.size, text: icon === 'sign-entry' ? '진입로' : '', rot: 0 };
      sizeOf(it);
      items.push(it); redraw(it); save();
      if (isStamp(icon) && icon !== 'sign-entry') { select(it.id); return; }  // 화살표는 이름 없이 바로 고른 상태 (끌어 크기·각도)
      inlineInput(p, it.text, icon === 'sign-entry' ? '표지 글자' : '이름 (없으면 Enter)', (t) => { if (t != null && (t || icon !== 'sign-entry')) { it.text = t; redraw(it); save(); } select(it.id); });
    }
    function editText(it) {
      inlineInput(LL(it.pts[0]), it.text, it.type === 'text' ? '글자' : it.icon === 'sign-entry' ? '표지 글자' : '이름', (t) => {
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
    // 선 무늬대로 그리기: 실선·파선·점선·일점쇄선은 한 줄, 이중선은 평행선 두 줄, 도로는 색 테두리+흰 속, 진입로는 선+화살촉
    function strokes(it, pts, closed, add, on) {
      const k = it.dash || 'solid', w = it.width || 3.5, c = it.color;
      const base = { renderer: rend, color: c, opacity: 1, lineJoin: 'round' };
      const ring = closed ? pts.concat([pts[0]]) : pts;
      const toPx = (a) => a.map((q) => { const P = map.latLngToContainerPoint(q); return [P.x, P.y]; });
      const toLL = (a) => a.map(([x, y]) => map.containerPointToLatLng([x, y]));
      if (k === 'double') {
        const P = toPx(pts);
        [1, -1].forEach((sg) => { const o = toLL(SH.offsetLine(P, sg * w * 0.9, closed)); add(on((closed ? L.polygon : L.polyline)(o, { ...base, weight: Math.max(1.2, w * 0.45), fill: false }))); });
        return;
      }
      if (k === 'road') {
        add(on(L.polyline(ring, { ...base, weight: w * 2.6, lineCap: 'butt' })));
        add(L.polyline(ring, { ...base, color: '#FFFFFF', weight: w * 1.4, lineCap: 'butt', interactive: false }));
        return;
      }
      add(on(L.polyline(ring, { ...base, weight: w, dashArray: SH.dashArray(k, w), lineCap: k === 'dot' ? 'round' : k === 'solid' ? 'round' : 'butt' })));
      if (k === 'entry') {
        const P = toPx(ring), hl = Math.max(9, w * 3.2), hw = hl * 0.62;
        SH.entryHeads(P, Math.max(60, hl * 6)).forEach((h) => {
          const a = h.ang * Math.PI / 180, ca = Math.cos(a), sa = Math.sin(a);
          const tip = [h.x + ca * hl / 2, h.y + sa * hl / 2], bx = h.x - ca * hl / 2, by = h.y - sa * hl / 2;
          add(L.polygon(toLL([tip, [bx - sa * hw, by + ca * hw], [bx + sa * hw, by - ca * hw]]), { ...base, weight: 1, fillColor: c, fillOpacity: 1, interactive: false }));
        });
      }
    }
    function shape(it, v) {
      const pts = it.pts.map(LL);
      const on = (l) => { l.on('click', (e) => { if (tool) return; L.DomEvent.stop(e); select(it.id, true); }); return l; };
      const isSel = sel === it.id;
      const add = (l) => { v.layers.push(l); group.addLayer(l); return l; };
      if (it.type === 'line' || it.type === 'dist') {
        if (isSel) add(L.polyline(pts, { renderer: rend, color: '#fff', weight: it.width * (it.dash === 'road' ? 2.6 : it.dash === 'double' ? 2.4 : 1) + 5, opacity: 0.45, interactive: false }));
        strokes(it, pts, false, add, on);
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
        add(on(L.polygon(pts, { renderer: rend, stroke: false, fillColor: it.color, fillOpacity: it.type === 'area' ? 0.16 : 0.12 })));
        strokes(it, pts, true, add, on);
        if (it.type === 'area') {
          const f = fmtArea(area(pts));
          resultBox(it, centroid(pts), '<b>' + esc(f.main) + '</b><small>' + esc(f.sub) + '</small><small>둘레 ' + esc(fmtLen(length(pts, true))) + '</small>', add, true);
        }
      } else if (it.type === 'circle') {
        const c = pts[0], w = it.width || 3.5, m_ = mppAt(map, c.lat);
        const ring = (r, o) => L.circle(c, Object.assign({ renderer: rend, radius: r, color: it.color, weight: w, opacity: 1, fill: false }, o || {}));
        if (isSel) add(ring(it.r, { color: '#fff', weight: w * (it.dash === 'double' ? 2.4 : 1) + 5, opacity: 0.45, interactive: false }));
        if (it.fill !== false) add(on(ring(it.r, { stroke: false, fill: true, fillColor: it.color, fillOpacity: 0.12 })));
        if (it.dash === 'double') [1, -1].forEach((sg) => add(on(ring(Math.max(0.1, it.r + sg * w * 0.9 * m_), { weight: Math.max(1.2, w * 0.45) }))));
        else add(on(ring(it.r, { dashArray: SH.dashArray(it.dash || 'solid', w), lineCap: it.dash === 'dot' ? 'round' : 'butt' })));
        add(L.circleMarker(c, { renderer: rend, radius: 3, color: '#fff', weight: 1.5, fillColor: it.color, fillOpacity: 1, interactive: false }));
        const edge = L.latLng(c.lat, c.lng + it.r / (111320 * Math.cos(c.lat * Math.PI / 180)));
        if (it.showR !== false) add(lbl(L.latLng(c.lat, (c.lng + edge.lng) / 2), '반지름 ' + esc(fmtLen(it.r)), 'seg'));
        if (isSel) {
          const hc = L.marker(c, { pane: 'fxDrawLbl', draggable: true, keyboard: false, icon: L.divIcon({ className: 'fxd-vx', iconSize: [14, 14] }) });
          hc.on('dragstart', snapshot); hc.on('drag', () => { const q = hc.getLatLng(); it.pts = [[q.lat, q.lng]]; reshape(it); }); hc.on('dragend', () => { save(); redraw(it); });
          const he = L.marker(edge, { pane: 'fxDrawLbl', draggable: true, keyboard: false, icon: L.divIcon({ className: 'fxd-vx sq', iconSize: [14, 14] }) });
          he.on('dragstart', snapshot); he.on('drag', () => { it.r = Math.max(0.5, vincenty(c, he.getLatLng())); reshape(it); }); he.on('dragend', () => { save(); redraw(it); if (!$('[data-pop="style"]').hidden) renderStylePop(); });
          add(hc); add(he);
        }
      } else if (it.type === 'text') {
        const dark = light(it.color);
        const m = L.marker(pts[0], { pane: 'fxDrawLbl', draggable: isSel, keyboard: false,
          icon: L.divIcon({ className: 'fxd-text' + (dark ? ' dk' : '') + (isSel ? ' sel' : ''), html: '<span style="color:' + it.color + ';font-size:' + (textPt(it) * zk(it)).toFixed(2) + 'pt">' + esc(it.text) + '</span>', iconSize: null }) });
        m.on('dragstart', snapshot); m.on('dragend', () => { const q = m.getLatLng(); it.pts = [[q.lat, q.lng]]; save(); });
        m.on('dblclick', (e) => { L.DomEvent.stop(e); editText(it); });
        add(on(m));
      } else if (it.type === 'marker') {
        sizeOf(it);
        const stamp = isStamp(it.icon), rot = it.rot || 0;
        const k = zk(it), w = Math.min(4000, Math.max(2, it.w * k)), h = stamp ? Math.min(4000, Math.max(2, it.h * k)) : w;
        const html = stamp
          ? stampHtml(it.icon, w, h, rot, it.color, it.text)
          : '<span class="fxd-mkw" style="--s:' + (w / ICON_BASE).toFixed(4) + ';--r:' + rot + 'deg"></span>';
        const m = L.marker(pts[0], { pane: 'fxDrawLbl', draggable: isSel, keyboard: false,
          icon: L.divIcon({ className: 'fxd-mk', html, iconSize: [0, 0] }) });
        m.on('dragstart', snapshot); m.on('dragend', () => { const q = m.getLatLng(); it.pts = [[q.lat, q.lng]]; save(); redraw(it); });
        m.on('dblclick', (e) => { L.DomEvent.stop(e); editText(it); });
        add(on(m));
        if (!stamp) markerHtml(it).then((hh) => { const el = m.getElement(); const ww = el && el.querySelector('.fxd-mkw'); if (ww) ww.innerHTML = hh; });
        if (isSel) add(handles(it, w, h, stamp));
      }
    }
    // ----- 엑셀식 손잡이: 모서리·변 끌어 크기, 위 동그라미 끌어 각도 -----
    // 기존 기호는 바탕 모양마다 그림 자리(기준점 0,0 에서 배율 1 일 때)가 다름
    function iconBox(it) {
      const ic = it.icon || 'pin', fr = it.frame || 'pin';
      // 실제로 그려지는 바탕 테두리에 딱 맞게 (32 칸 그림 안의 바탕 크기)
      if (ic.startsWith('s:')) return [-12, -12, 24, 24];
      if (fr === 'none') return [-13, -13, 26, 26];
      if (fr === 'square') return [-14, -14, 28, 28];
      if (fr === 'circle') return [-14.5, -14.5, 29, 29];
      if (fr === 'diamond') return [-14.2, -14.2, 28.4, 28.4];
      if (fr === 'triangle') return [-15, -13.8, 30, 27.5];
      return [-18, -46, 36, 46];
    }
    let grabbedAt = 0;
    function handles(it, w, h, stamp) {
      const s = w / ICON_BASE;
      const [bx, by, bw, bh] = stamp ? [-w / 2, -h / 2, w, h] : iconBox(it).map((q) => q * s);
      const H = stamp ? ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'] : ['nw', 'ne', 'se', 'sw'];
      const html = '<div class="fxd-hbx" style="transform:rotate(' + (it.rot || 0) + 'deg)"><div class="fxd-hf" style="left:' + bx.toFixed(1) + 'px;top:' + by.toFixed(1) + 'px;width:' + bw.toFixed(1) + 'px;height:' + bh.toFixed(1) + 'px">' +
        H.map((k) => '<i class="fxd-h h-' + k + '" data-h="' + k + '" title="끌어 크기 (' + (stamp ? '모서리: 비율 그대로, Shift: 자유' : '비율 그대로') + ')"></i>').join('') +
        '<i class="fxd-hrl"></i><i class="fxd-hr" data-h="rot" title="끌어 돌리기 (Shift: 15°씩)"></i></div></div>';
      const mk = L.marker(LL(it.pts[0]), { pane: 'fxDrawLbl', interactive: false, keyboard: false, icon: L.divIcon({ className: 'fxd-hm', html, iconSize: [0, 0] }) });
      mk.on('add', () => {
        const el = mk.getElement(); if (!el) return;
        el.querySelectorAll('[data-h]').forEach((x) => {
          x.addEventListener('pointerdown', (e) => grab(e, it, x.dataset.h, stamp, [bw / s, bh / s]));
          x.addEventListener('click', (e) => e.stopPropagation());
        });
      });
      return mk;
    }
    function grab(e, it, hk, stamp, base) {
      e.preventDefault(); e.stopPropagation();
      snapshot(); map.dragging.disable(); rebase(it);
      const c0 = map.latLngToContainerPoint(LL(it.pts[0]));
      const R = cont.getBoundingClientRect();
      const s0 = it.w / ICON_BASE;
      const st = stamp ? { w: it.w, h: it.h, rot: it.rot || 0 } : { w: base[0] * s0, h: base[1] * s0, rot: it.rot || 0 };
      const w0 = it.w, x0 = e.clientX, y0 = e.clientY;
      let raf = 0;
      const mv = (ev) => {
        if (hk === 'rot') it.rot = SH.angleFrom(c0.x, c0.y, ev.clientX - R.left, ev.clientY - R.top, ev.shiftKey);
        else {
          const q = SH.resizeBox(st, hk, ev.clientX - x0, ev.clientY - y0, stamp ? hk.length === 2 && !ev.shiftKey : true);
          if (stamp) {
            it.w = q.w; it.h = q.h;
            const ll = map.containerPointToLatLng([c0.x + q.dx, c0.y + q.dy]); it.pts = [[ll.lat, ll.lng]];
          } else { it.w = it.h = Math.max(8, w0 * (q.w / st.w)); }
        }
        cancelAnimationFrame(raf); raf = requestAnimationFrame(() => redraw(it));
        const tip = hk === 'rot' ? Math.round(it.rot) + '°' : Math.round(it.w) + (stamp ? ' × ' + Math.round(it.h) : '') + ' px';
        liveRes('<b>' + tip + '</b>');
      };
      const up = () => {
        document.removeEventListener('pointermove', mv); document.removeEventListener('pointerup', up);
        map.dragging.enable(); grabbedAt = Date.now(); liveRes('');
        save(); redraw(it); if (!$('[data-pop="style"]').hidden) renderStylePop();
      };
      document.addEventListener('pointermove', mv); document.addEventListener('pointerup', up);
    }
    // 확대·축소하면 땅 크기(m)로 정한 것(마커·원·이중선·진입로 화살촉)을 다시 그림
    map.on('zoomend', () => { if (items.some((x) => x.type === 'circle' || x.type === 'marker' || x.type === 'text' || x.dash === 'double' || x.dash === 'entry')) redrawAll(); });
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
          const L_ = { line: '선', poly: '다각형', dist: '거리', area: '면적', text: '글자', marker: '마커', circle: '원' };
          if (it.type === 'circle') props['반지름_m'] = Math.round(it.r * 10) / 10;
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
          if (part.type === 'Point') { pts = [ll(part.coordinates)]; if (!['text', 'marker', 'circle'].includes(t) || (t === 'circle' && !(+pr.r > 0))) t = 'marker'; }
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
          if (pr.dash && LKIND[pr.dash]) it.dash = pr.dash;
          if ((t === 'text' || t === 'marker') && typeof pr.z === 'number' && isFinite(pr.z)) it.z = pr.z;
          if (t === 'text' && +pr.pt > 0) it.pt = Math.min(72, Math.max(6, +pr.pt));
          if (t === 'marker') { if (isFinite(+pr.rot)) it.rot = +pr.rot; if (+pr.w > 0) it.w = Math.min(2000, +pr.w); if (+pr.h > 0) it.h = Math.min(2000, +pr.h); }
          if (t === 'circle') { it.r = +pr.r; it.fill = pr.fill !== false; it.showR = pr.showR !== false; }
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
