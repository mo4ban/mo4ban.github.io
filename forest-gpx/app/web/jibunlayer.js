// 지도의 지번 글자: 필지마다 하나, 확대해도 같은 크기로 또렷하게 (/api/parcel/jibun 칸 = 16단계)
// - 필지 안 가장 넓은 곳(서버가 구한 점)에 놓고, 필지가 화면에서 글자보다 작으면 안 씀
// - 글자끼리 겹치면 큰 필지 것부터 남김
// - 아주 큰 필지(산 등)는 제자리가 화면 밖이면 화면에 보이는 부분 안 가장 넓은 곳에 놓음
//   (서버가 보낸 칸별 모양 조각 big). 다시 축소해 제자리가 보이면 제자리로
(function () {
  'use strict';
  const LZ = 16, MIN_Z = 15, EDGE = 24;

  // 볼록 사각형(화면)으로 고리 자르기 (Sutherland–Hodgman)
  function clipRing(pts, r) {
    const sides = [
      [(p) => p.x >= r.x0, (a, b) => ({ x: r.x0, y: a.y + (b.y - a.y) * (r.x0 - a.x) / (b.x - a.x) })],
      [(p) => p.x <= r.x1, (a, b) => ({ x: r.x1, y: a.y + (b.y - a.y) * (r.x1 - a.x) / (b.x - a.x) })],
      [(p) => p.y >= r.y0, (a, b) => ({ x: a.x + (b.x - a.x) * (r.y0 - a.y) / (b.y - a.y), y: r.y0 })],
      [(p) => p.y <= r.y1, (a, b) => ({ x: a.x + (b.x - a.x) * (r.y1 - a.y) / (b.y - a.y), y: r.y1 })],
    ];
    let out = pts;
    for (const [inside, cut] of sides) {
      const src = out; out = [];
      for (let i = 0; i < src.length; i++) {
        const a = src[(i + src.length - 1) % src.length], b = src[i];
        if (inside(b)) { if (!inside(a)) out.push(cut(a, b)); out.push(b); } else if (inside(a)) out.push(cut(a, b));
      }
      if (!out.length) break;
    }
    return out;
  }
  function inRings(x, y, rings) {  // 짝홀 규칙 (구멍 포함)
    let c = false;
    for (const R of rings) for (let i = 0, j = R.length - 1; i < R.length; j = i++) {
      const a = R[i], b = R[j];
      if ((a.y > y) !== (b.y > y) && x < (b.x - a.x) * (y - a.y) / (b.y - a.y) + a.x) c = !c;
    }
    return c;
  }
  function edgeDist(x, y, rings) {
    let d = Infinity;
    for (const R of rings) for (let i = 0, j = R.length - 1; i < R.length; j = i++) {
      const a = R[j], b = R[i], dx = b.x - a.x, dy = b.y - a.y, L2 = dx * dx + dy * dy;
      let t = L2 ? ((x - a.x) * dx + (y - a.y) * dy) / L2 : 0; t = Math.max(0, Math.min(1, t));
      const ex = a.x + t * dx - x, ey = a.y + t * dy - y, e = ex * ex + ey * ey;
      if (e < d) d = e;
    }
    return Math.sqrt(d);
  }
  // 잘린 모양 안 가장 넓은 곳 (격자로 찾고 두 번 좁혀 다듬음) → {x, y, d}
  function widest(rings) {
    const o = rings[0];
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    o.forEach((p) => { x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x); y1 = Math.max(y1, p.y); });
    let best = null, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, hw = (x1 - x0) / 2, hh = (y1 - y0) / 2;
    for (let round = 0; round < 3; round++) {
      const N = round ? 8 : 16;
      for (let i = 0; i <= N; i++) for (let j = 0; j <= N; j++) {
        const x = cx - hw + 2 * hw * i / N, y = cy - hh + 2 * hh * j / N;
        if (!inRings(x, y, rings)) continue;
        const d = edgeDist(x, y, rings);
        if (!best || d > best.d) best = { x, y, d };
      }
      if (!best) return null;
      cx = best.x; cy = best.y; hw = hw * 2 / (round ? 8 : 16) * 1.5; hh = hh * 2 / (round ? 8 : 16) * 1.5;
    }
    return best;
  }

  function attach(map, opts) {
    opts = opts || {};
    const pane = map.createPane('pcJibun');
    pane.style.zIndex = 450; pane.style.pointerEvents = 'none';
    const box = L.DomUtil.create('div', 'pc-jb', pane);
    const tiles = new Map();   // "x/y" → 받은 칸 {items, big}
    const busy = new Map();    // "x/y" → 받는 중 AbortController
    let on = true, timer = 0;
    const key = (x, y) => x + '/' + y;
    function need() {
      const b = map.getBounds().pad(0.15), n = 2 ** LZ;
      const tx = (lng) => Math.floor((lng + 180) / 360 * n);
      const ty = (lat) => Math.floor((1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2 * n);
      const out = [];
      for (let x = tx(b.getWest()); x <= tx(b.getEast()); x++) for (let y = ty(b.getNorth()); y <= ty(b.getSouth()); y++) out.push([x, y]);
      return out;
    }
    function load() {
      if (!on || map.getZoom() < MIN_Z) { draw(); return; }
      const want = need();
      if (want.length > 160) { draw(); return; }  // 큰 화면 15단계 ≈ 18×10 칸
      const keep = new Set(want.map(([x, y]) => key(x, y)));
      // 화면에서 벗어난 칸 요청만 그만둠 (아직 보이는 칸은 받던 것을 그대로)
      busy.forEach((c, k) => { if (!keep.has(k)) { c.abort(); busy.delete(k); } });
      want.forEach(([x, y]) => {
        const k = key(x, y);
        if (tiles.has(k) || busy.has(k)) return;
        const c = new AbortController(); busy.set(k, c);
        fetch('/api/parcel/jibun/' + x + '/' + y + '?v=2', { signal: c.signal })  // v: 받는 모양이 바뀌면 올림 (브라우저 보관 무시)
          .then((r) => r.ok && r.status === 200 ? r.json() : null)
          .then((d) => { if (busy.get(k) === c) busy.delete(k); if (d) { tiles.set(k, d); schedule(); } })
          .catch(() => { if (busy.get(k) === c) busy.delete(k); });
      });
      if (tiles.size > 400) [...tiles.keys()].filter((k) => !keep.has(k)).slice(0, tiles.size - 400).forEach((k) => tiles.delete(k));
      draw();
    }
    function schedule() { clearTimeout(timer); timer = setTimeout(draw, 60); }
    function draw() {
      box.innerHTML = '';
      if (!on || map.getZoom() < MIN_Z) return;
      const size = map.getSize(), b = map.getBounds();
      const c = map.getCenter();
      const mpp = 40075016.686 * Math.cos(c.lat * Math.PI / 180) / (256 * 2 ** map.getZoom());  // 화면 1px = 몇 m
      const z = map.getZoom();
      const fs = z >= 19 ? 17 : z >= 17.5 ? 16 : z >= 16.5 ? 15 : 14;
      const tw = (t) => t.length * fs * 0.62 + 6;
      const cand = [], shown = new Set(), bigs = new Map();
      tiles.forEach((d) => {
        for (const g of d.big || []) {
          const e = bigs.get(g[0]) || { j: g[1], polys: [] };
          e.polys.push(...g[2]); bigs.set(g[0], e);
        }
      });
      const tl = map.containerPointToLayerPoint([0, 0]);
      tiles.forEach((d) => {
        for (const it of d.items) {
          if (!b.contains([it[0], it[1]])) continue;
          if (bigs.has(it[4])) {  // 큰 필지: 제자리 글자가 화면 가장자리에 잘리면 보이는 부분 안으로 옮김
            const q = map.latLngToContainerPoint([it[0], it[1]]), hx = tw(it[2]) / 2 + 4, hy = fs / 2 + 4;
            if (q.x < hx || q.y < hy || q.x > size.x - hx || q.y > size.y - hy) continue;
          }
          shown.add(it[4]);  // 제자리가 화면 안 → 제자리에 (작아서 안 쓰더라도 옮기지 않음)
          if (it[3] / mpp * 2 < Math.min(tw(it[2]), fs * 2.2)) continue;  // 필지가 화면에서 글자보다 작음
          cand.push(it);
        }
      });
      // 제자리가 화면 밖인 큰 필지 → 보이는 부분 안 가장 넓은 곳
      bigs.forEach((e, pnu) => {
        if (shown.has(pnu)) return;
        const mx = tw(e.j) / 2 + EDGE, my = fs / 2 + EDGE;  // 글자가 화면 가장자리에 잘리지 않게
        const view = { x0: tl.x + mx, y0: tl.y + my, x1: tl.x + size.x - mx, y1: tl.y + size.y - my };
        let best = null;
        for (const poly of e.polys) {
          const rings = [];
          for (const ring of poly) {
            const pts = ring.map((q) => map.latLngToLayerPoint([q[1], q[0]]));
            const cl = clipRing(pts, view);
            if (cl.length >= 3) rings.push(cl); else if (!rings.length) break;
          }
          if (!rings.length) continue;
          const w = widest(rings);
          if (w && (!best || w.d > best.d)) best = w;
        }
        if (!best || best.d * 2 < Math.min(tw(e.j), fs * 2.2)) return;
        const ll = map.layerPointToLatLng([best.x, best.y]);
        cand.push([ll.lat, ll.lng, e.j, best.d * mpp, pnu]);
      });
      cand.sort((a, b2) => b2[3] - a[3]);
      const placed = [];
      const html = [];
      for (const it of cand) {
        const p = map.latLngToLayerPoint([it[0], it[1]]);
        const w = tw(it[2]), h = fs + 4;
        const r = { x0: p.x - w / 2, y0: p.y - h / 2, x1: p.x + w / 2, y1: p.y + h / 2 };
        if (placed.some((q) => r.x0 < q.x1 && r.x1 > q.x0 && r.y0 < q.y1 && r.y1 > q.y0)) continue;
        placed.push(r);
        html.push('<span style="left:' + p.x.toFixed(1) + 'px;top:' + p.y.toFixed(1) + 'px;font-size:' + fs + 'px">' + it[2].replace(/[<>&"]/g, '') + '</span>');
        if (placed.length > 900) break;
      }
      box.innerHTML = html.join('');
      void size;
    }
    map.on('moveend', load);
    map.on('zoomstart', () => { box.style.display = 'none'; });
    map.on('zoomend', () => { box.style.display = ''; });
    map.whenReady(load);  // 지도 자리를 정하기 전에 붙여도 됨
    return {
      set(v) { on = !!v; if (on) load(); else draw(); },
      redraw: draw,
    };
  }
  window.FXJibun = { attach };
})();
