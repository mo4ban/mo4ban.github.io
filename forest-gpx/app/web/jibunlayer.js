// 지도의 지번 글자: 필지마다 하나, 확대해도 같은 크기로 또렷하게 (/api/parcel/jibun 칸 = 16단계)
// - 필지 안 가장 넓은 곳(서버가 구한 점)에 놓고, 필지가 화면에서 글자보다 작으면 안 씀
// - 글자끼리 겹치면 큰 필지 것부터 남김
(function () {
  'use strict';
  const LZ = 16, MIN_Z = 15;
  function attach(map, opts) {
    opts = opts || {};
    const pane = map.createPane('pcJibun');
    pane.style.zIndex = 450; pane.style.pointerEvents = 'none';
    const box = L.DomUtil.create('div', 'pc-jb', pane);
    const tiles = new Map();   // "x/y" → items | 'busy'
    let ctl = null, on = true, timer = 0;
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
      if (want.length > 40) { draw(); return; }
      if (ctl) ctl.abort();
      ctl = new AbortController();
      const sig = ctl.signal;
      want.forEach(([x, y]) => {
        const k = key(x, y);
        if (tiles.has(k) && tiles.get(k) !== 'busy') return;
        tiles.set(k, 'busy');
        fetch('/api/parcel/jibun/' + x + '/' + y, { signal: sig })
          .then((r) => r.ok && r.status === 200 ? r.json() : null)
          .then((d) => { if (d) { tiles.set(k, d.items); schedule(); } else tiles.delete(k); })
          .catch(() => tiles.delete(k));
      });
      if (tiles.size > 400) [...tiles.keys()].slice(0, tiles.size - 400).forEach((k) => tiles.delete(k));
      draw();
    }
    function schedule() { clearTimeout(timer); timer = setTimeout(draw, 60); }
    function draw() {
      box.innerHTML = '';
      if (!on || map.getZoom() < MIN_Z) return;
      const size = map.getSize(), b = map.getBounds().pad(0.05);
      const c = map.getCenter();
      const mpp = 40075016.686 * Math.cos(c.lat * Math.PI / 180) / (256 * 2 ** map.getZoom());  // 화면 1px = 몇 m
      const z = map.getZoom();
      const fs = z >= 19 ? 17 : z >= 17.5 ? 16 : z >= 16.5 ? 15 : 14;
      const cand = [];
      tiles.forEach((items) => {
        if (items === 'busy') return;
        for (const it of items) {
          if (!b.contains([it[0], it[1]])) continue;
          const w = it[2].length * fs * 0.62 + 6;
          if (it[3] / mpp * 2 < Math.min(w, fs * 2.2)) continue;  // 필지가 화면에서 글자보다 작음
          cand.push(it);
        }
      });
      cand.sort((a, b2) => b2[3] - a[3]);
      const placed = [];
      const html = [];
      for (const it of cand) {
        const p = map.latLngToLayerPoint([it[0], it[1]]);
        const w = it[2].length * fs * 0.62 + 6, h = fs + 4;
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
