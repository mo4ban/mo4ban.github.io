// 통합조회 그리기·인쇄의 순수 계산 (화면 없이 node 로도 시험: tests/test_drawshapes.py)
// - 엑셀 그림처럼 손잡이 끌어 크기·각도, 도장식 화살표·표지 그림, 선 무늬, 진입로 화살촉 자리, pt↔px, 필지 요약표 집계
(function (root) {
  'use strict';
  const MIN = 8;  // 상자 가장 작은 변 (화면 px)
  const R = (d) => d * Math.PI / 180;
  const n2 = (v) => +(+v).toFixed(2);
  const comma = (v) => String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // 손잡이 이름 → 방향 (sx, sy): 모서리 nw·ne·se·sw, 변 가운데 n·e·s·w
  const HANDLE = { nw: [-1, -1], n: [0, -1], ne: [1, -1], e: [1, 0], se: [1, 1], s: [0, 1], sw: [-1, 1], w: [-1, 0] };

  // 상자 {w,h,rot(도)} 의 손잡이를 화면에서 (dx,dy) 만큼 끌었을 때: 새 w·h 와 가운데가 화면에서 옮겨 갈 (dx,dy).
  // 반대편 변·모서리는 제자리 (엑셀처럼). keep: 모서리는 가로·세로 비율 그대로
  function resizeBox(box, handle, dx, dy, keep) {
    const [sx, sy] = HANDLE[handle] || [0, 0];
    const t = R(box.rot || 0), c = Math.cos(t), s = Math.sin(t);
    const lx = dx * c + dy * s, ly = -dx * s + dy * c;  // 화면 끌기를 상자 자기 축으로
    let w = box.w + sx * lx, h = box.h + sy * ly;
    if (keep && sx && sy) { const k = Math.max(MIN / box.w, MIN / box.h, ((box.w + sx * lx) / box.w + (box.h + sy * ly) / box.h) / 2); w = box.w * k; h = box.h * k; }
    w = Math.max(MIN, sx ? w : box.w); h = Math.max(MIN, sy ? h : box.h);
    const ox = sx * (w - box.w) / 2, oy = sy * (h - box.h) / 2;  // 자기 축에서 가운데 이동
    return { w, h, dx: ox * c - oy * s, dy: ox * s + oy * c };
  }

  // 가운데 (cx,cy) 에서 본 점 (x,y) 의 각도: 위 0°, 오른쪽 90° (시계 방향). snap: 15° 단위
  function angleFrom(cx, cy, x, y, snap) {
    let a = Math.atan2(x - cx, -(y - cy)) * 180 / Math.PI;
    if (snap) a = Math.round(a / 15) * 15;
    return ((a % 360) + 360) % 360;
  }

  // 화살촉 크기는 높이로만 (길게 늘려도 찌그러지지 않게): [길이, 반폭]
  const arrowHead = (w, h) => [n2(h * 0.8), n2(h * 0.46)];

  // 도장식 기호 그림 (w×h 화면 px, 오른쪽을 향함 — 돌리기는 바깥에서)
  function stampSvg(kind, w, h, color, text) {
    const c = /^#[0-9a-fA-F]{6}$/.test(color || '') ? color : '#E5484D';
    const cy = h / 2;
    let [len, half] = arrowHead(w, h);
    len = Math.min(len, w * 0.6);
    const sw = n2(Math.max(2, h * 0.17));
    const halo = 'stroke="#fff" stroke-opacity=".85" paint-order="stroke"';
    const head = (x, dir) => '<path d="M' + n2(x) + ' ' + n2(cy - half) + 'L' + n2(x + dir * len) + ' ' + n2(cy) + 'L' + n2(x) + ' ' + n2(cy + half) + 'Z" fill="' + c + '" ' + halo + ' stroke-width="1.5" stroke-linejoin="round"/>';
    const shaft = (x0, x1, dash) => '<path d="M' + n2(x0) + ' ' + n2(cy) + 'H' + n2(x1) + '" stroke="' + c + '" stroke-width="' + sw + '" fill="none"' + (dash ? ' stroke-dasharray="' + n2(sw * 2.4) + ' ' + n2(sw * 1.5) + '"' : ' stroke-linecap="round"') + '/>';
    let body = '';
    if (kind === 'a-solid' || kind === 'a-dash') body = shaft(sw / 2, w - len + 1, kind === 'a-dash') + head(w - len, 1);
    else if (kind === 'a-double') body = shaft(len - 1, w - len + 1) + head(len, -1) + head(w - len, 1);
    else if (kind === 'a-block') {
      const L2 = Math.min(h * 0.9, w * 0.6), t0 = h * 0.3, t1 = h * 0.7;
      body = '<path d="M0 ' + n2(t0) + 'H' + n2(w - L2) + 'V0L' + n2(w) + ' ' + n2(cy) + 'L' + n2(w - L2) + ' ' + n2(h) + 'V' + n2(t1) + 'H0Z" fill="' + c + '" ' + halo + ' stroke-width="1.5" stroke-linejoin="round"/>';
    } else if (kind === 'a-curve') {
      // 왼쪽 아래에서 시작해 위로 휘어 오른쪽 가운데로. 끝 방향(접선)대로 화살촉
      const x0 = sw, y0 = h - sw, x1 = w - len * 0.9, y1 = cy, qx = w * 0.3, qy = -h * 0.2;
      const a = Math.atan2(y1 - qy, x1 - qx), ca = Math.cos(a), sa = Math.sin(a);
      const tip = [x1 + ca * len, y1 + sa * len], l = [x1 + sa * half, y1 - ca * half], r = [x1 - sa * half, y1 + ca * half];
      body = '<path d="M' + n2(x0) + ' ' + n2(y0) + 'Q' + n2(qx) + ' ' + n2(qy) + ' ' + n2(x1) + ' ' + n2(y1) + '" stroke="' + c + '" stroke-width="' + sw + '" fill="none" stroke-linecap="round"/>' +
        '<path d="M' + n2(l[0]) + ' ' + n2(l[1]) + 'L' + n2(tip[0]) + ' ' + n2(tip[1]) + 'L' + n2(r[0]) + ' ' + n2(r[1]) + 'Z" fill="' + c + '" ' + halo + ' stroke-width="1.5" stroke-linejoin="round"/>';
    } else if (kind === 'sign-entry') {
      const t = String(text == null || text === '' ? '진입로' : text);
      const fs = n2(Math.min(h * 0.56, (w * 0.84) / Math.max(1, t.length)));
      body = '<rect x="1" y="1" width="' + n2(w - 2) + '" height="' + n2(h - 2) + '" rx="' + n2(Math.min(h * 0.22, 10)) + '" fill="' + c + '" stroke="#fff" stroke-width="2"/>' +
        '<text x="' + n2(w / 2) + '" y="' + n2(cy) + '" fill="#fff" font-size="' + fs + '" font-weight="700" text-anchor="middle" dominant-baseline="central" font-family="Malgun Gothic, 맑은 고딕, sans-serif">' + esc(t) + '</text>';
    }
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + n2(w) + ' ' + n2(h) + '" width="100%" height="100%" preserveAspectRatio="none" overflow="visible">' + body + '</svg>';
  }
  const STAMPS = [['a-solid', '실선 화살표'], ['a-dash', '점선 화살표'], ['a-block', '굵은 화살표'], ['a-curve', '굽은 화살표'], ['a-double', '양쪽 화살표'], ['sign-entry', '진입로 표지']];

  // 선 무늬 (굵기에 맞춰 늘림). 이중선·도로·진입로는 따로 그림 → null
  function dashArray(kind, width) {
    const k = (width || 2) / 2;
    const f = (a) => a.map((v) => n2(v * k)).join(' ');
    if (kind === 'dash') return f([8, 5]);
    if (kind === 'dot') return '0.1 ' + n2(width * 2);
    if (kind === 'dashdot') return f([10, 4, 1, 4]);
    return null;
  }
  const LINE_KINDS = [['solid', '실선'], ['dash', '파선'], ['dot', '점선'], ['dashdot', '일점쇄선'], ['double', '이중선'], ['road', '도로'], ['entry', '진입로']];

  // 진입로 선: 선을 따라 every px 마다 화살촉 자리 {x,y,ang(도, 0=오른쪽)}
  function entryHeads(pts, every) {
    const out = [];
    let next = every, run = 0;
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i];
      const L = Math.hypot(x1 - x0, y1 - y0); if (!L) continue;
      const ang = Math.atan2(y1 - y0, x1 - x0) * 180 / Math.PI;
      while (next < run + L) { const t = (next - run) / L; out.push({ x: x0 + (x1 - x0) * t, y: y0 + (y1 - y0) * t, ang }); next += every; }
      run += L;
    }
    return out;
  }

  // 선을 왼쪽(진행 방향 기준)으로 d px 평행하게 옮김 (음수면 오른쪽). 꺾인 곳은 마이터(너무 뾰족하면 4d 까지만)
  function offsetLine(pts, d, closed) {
    const n = pts.length; if (n < 2) return pts.slice();
    const nrm = (a, b) => { const dx = b[0] - a[0], dy = b[1] - a[1], L = Math.hypot(dx, dy) || 1; return [dy / L, -dx / L]; };
    return pts.map((p, i) => {
      const prev = i > 0 ? nrm(pts[i - 1], p) : closed ? nrm(pts[n - 1], p) : null;
      const next = i < n - 1 ? nrm(p, pts[i + 1]) : closed ? nrm(p, pts[0]) : null;
      const a = prev || next, b = next || prev;
      let mx = a[0] + b[0], my = a[1] + b[1]; const ml = Math.hypot(mx, my);
      if (ml < 1e-9) return [p[0] + a[0] * d, p[1] + a[1] * d];
      mx /= ml; my /= ml;
      const k = Math.min(4, 1 / Math.max(1e-6, mx * a[0] + my * a[1])) * d;
      return [p[0] + mx * k, p[1] + my * k];
    });
  }

  // 지도에 붙은 크기: 크기를 정한 확대 단계 z 에서 지금 단계 cur 로 가면 몇 배인지 (z 모르면 1)
  const zoomK = (z, cur) => (typeof z === 'number' && isFinite(z) && isFinite(cur) ? Math.pow(2, cur - z) : 1);
  const ptToPx = (pt) => pt * 96 / 72;
  const pxToPt = (px) => px * 72 / 96;

  // ---------- 필지 요약표 ----------
  function fmtArea(m2, unit) {
    if (unit === 'ha') return (m2 / 10000).toFixed(2) + ' ha';
    if (unit === 'py') return comma(m2 / 3.305785) + ' 평';
    return comma(m2) + ' ㎡';
  }
  function jibunOf(p) {
    if (p.jibun && /\d/.test(p.jibun)) return String(p.jibun).replace(/^산\s*/, '산 ');
    const m = (p.addr || '').match(/(산\s*)?([\d-]+)\s*$/);
    return m ? (m[1] ? '산 ' : '') + m[2] : (p.pnu || '');
  }
  function riOf(p) { const m = (p.addr || '').match(/(\S+[동리가])\s+(산\s*)?[\d-]+\s*$/); return m ? m[1] : ''; }
  const nameOf = (p) => [riOf(p), jibunOf(p)].filter(Boolean).join(' ');
  function summarize(parcels, opt) {
    const unit = (opt && opt.unit) || 'm2';
    const list = parcels || [];
    const m2 = (p) => (p.area && +p.area.m2) || 0;
    const own = new Map(), fn = new Map();
    const addTo = (m, k, v) => m.set(k, (m.get(k) || 0) + v);
    const rows = list.map((p) => {
      const a = m2(p);
      addTo(own, (p.owner && p.owner.kind) || '확인 안 됨', a);
      const ff = Array.isArray(p.forest_fn) ? p.forest_fn : [];
      if (ff.length) ff.forEach((f) => addTo(fn, f.main, a * ((f.pct == null ? 100 : f.pct) / 100)));
      else addTo(fn, '확인 안 됨', a);
      return {
        지번: jibunOf(p), 지목: p.jimok || '', 면적: fmtArea(a, unit), 면적_m2: a,
        소유: (p.owner && p.owner.kind) || '', 관리기관: (p.owner && p.owner.agency) || '',
        산림기능: ff.map((f) => f.main + (f.pct != null && f.pct < 100 ? ' ' + f.pct + '%' : '')).join(' · '),
        산지구분: (p.forest || []).join(', '), 용도지역: p.zone || '',
        나무지도: (p.stand || []).map((x) => (x['수종'] || '?') + (x.pct != null && x.pct < 100 ? ' ' + x.pct + '%' : '')).join(' · '),
      };
    });
    const total = list.reduce((s, p) => s + m2(p), 0);
    return {
      title: list.length ? nameOf(list[0]) + (list.length > 1 ? ' 외 ' + (list.length - 1) + '필지' : '') : '',
      count: list.length, total: fmtArea(total, unit), total_m2: total, rows,
      byOwner: [...own].map(([k, v]) => [k, fmtArea(v, unit)]),
      byFn: [...fn].sort((a, b) => (a[0] === '확인 안 됨') - (b[0] === '확인 안 됨') || b[1] - a[1]).map(([k, v]) => [k, fmtArea(v, unit)]),
    };
  }
  const SUM_COLS = [['지번', '지번'], ['지목', '지목'], ['면적', '면적'], ['소유', '소유'], ['관리기관', '관리기관'], ['산림기능', '산림기능'], ['산지구분', '산지구분'], ['용도지역', '용도지역'], ['나무지도', '나무지도(임상)']];

  const api = { zoomK, resizeBox, angleFrom, arrowHead, stampSvg, STAMPS, dashArray, LINE_KINDS, entryHeads, offsetLine, ptToPx, pxToPt, summarize, SUM_COLS, fmtArea, esc, HANDLE };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FXShapes = api;
})(typeof window !== 'undefined' ? window : globalThis);
