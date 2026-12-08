"""점검 보고서 (HTML 한 파일, 인쇄·PDF 저장용). 외부 파일 없이 열린다."""
from __future__ import annotations

import math
from datetime import datetime
from html import escape

from shapely.geometry import box
from shapely.ops import unary_union

BAD = {"위치 불일치", "지번 외 침범", "지번 문자 없음", "걸침 확인 필요"}

CSS = """
:root { --paper:#FFFFFF; --ink:#1F2A24; --ink-2:#4C5A52; --rule:#C9D0C8; --grid:#E4E9E2;
  --pine:#2E5A45; --boundary:#C7362C; --cadastre:#2D5C8A; --caution:#8A5E0E; --caution-bg:#F3EAD3; --pass-bg:#DDE8DF;
  --font:"IBM Plex Sans KR","Malgun Gothic","Apple SD Gothic Neo",system-ui,sans-serif;
  --mono:"IBM Plex Mono",Consolas,ui-monospace,monospace; color-scheme: light; }
* { box-sizing: border-box; }
html, body { overflow-x: clip; }
body { margin: 0; background: var(--paper); color: var(--ink); font-family: var(--font); font-size: 14px; line-height: 1.55; }
main { max-width: 880px; margin: 0 auto; padding: 32px 24px 48px; }
h1 { font-size: 22px; margin: 0 0 4px; font-weight: 600; overflow-wrap: break-word; }
h2 { font-size: 16px; margin: 28px 0 8px; font-weight: 600; padding-bottom: 4px; border-bottom: 1px solid var(--rule); }
.meta { color: var(--ink-2); font-size: 13px; margin: 0; }
.summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin: 20px 0 0; }
.summary div { border: 1px solid var(--rule); border-radius: 6px; padding: 10px 12px; }
.summary b { display: block; font-size: 18px; font-weight: 600; }
.summary span { color: var(--ink-2); font-size: 12.5px; }
.num { font-family: var(--mono); font-variant-numeric: tabular-nums; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th { text-align: left; font-weight: 500; color: var(--ink-2); border-bottom: 1px solid var(--rule); padding: 6px 4px; }
td { border-bottom: 1px solid var(--grid); padding: 6px 4px; vertical-align: top; }
td.r, th.r { text-align: right; }
.chk { color: var(--caution); }
.ok { color: var(--pine); }
figure { margin: 12px 0 0; border: 1px solid var(--rule); border-radius: 6px; padding: 8px; }
figure svg { display: block; width: 100%; height: auto; }
figcaption { color: var(--ink-2); font-size: 12.5px; margin-top: 6px; }
ul.warn { margin: 0; padding-left: 18px; }
ul.warn li { margin: 4px 0; }
.sign { display: grid; grid-template-columns: repeat(2, 1fr); gap: 16px; margin-top: 32px; }
.sign div { border-top: 1px solid var(--ink); padding-top: 4px; color: var(--ink-2); font-size: 12.5px; }
@media print { main { padding: 0; } h2 { break-after: avoid; } figure, table { break-inside: avoid; } }
"""


def _svg(rings, parcels, w_px=840) -> str:
    U = unary_union([r.geom for r in rings])
    minx, miny, maxx, maxy = U.bounds
    m = max(maxx - minx, maxy - miny, 50) * 0.12
    x0, y0, x1, y1 = minx - m, miny - m, maxx + m, maxy + m
    W, H = x1 - x0, y1 - y0
    view = box(x0, y0, x1, y1)
    sw = max(W, H) / 400
    fs = max(W, H) / 110
    near = U.buffer(max(W, H) / 200)  # 경계에 닿은 필지만 진하게, 지번 표시

    def pts(coords):
        return " ".join(f"{x - x0:.2f},{y1 - y:.2f}" for x, y in coords)

    out = [f'<svg viewBox="0 0 {W:.2f} {H:.2f}" role="img" aria-label="사업 경계와 지적">',
           f'<rect width="{W:.2f}" height="{H:.2f}" fill="#F7F9F5"/>']
    for p in parcels or []:
        if not p.geom.intersects(view):
            continue
        g = p.geom.intersection(view)
        touch = p.geom.intersects(near) and p.geom.intersection(U).area >= 1.0
        for q in getattr(g, "geoms", [g]):
            if q.geom_type != "Polygon":
                continue
            style = (f'fill="rgba(45,92,138,0.10)" stroke="#2D5C8A" stroke-width="{sw * 0.6:.3f}"' if touch else
                     f'fill="none" stroke="#9DB3C8" stroke-width="{sw * 0.35:.3f}"')
            out.append(f'<polygon points="{pts(q.exterior.coords)}" {style}/>')
        lp = p.geom.intersection(U).representative_point() if touch else None
        if touch and p.geom.intersection(U).area >= 100 and p.label and p.label != "(지번 없음)" and view.contains(lp):
            out.append(f'<text x="{lp.x - x0:.2f}" y="{y1 - lp.y:.2f}" font-size="{fs:.2f}" fill="#2D5C8A" '
                       f'text-anchor="middle" font-family="sans-serif">{escape(p.label)}</text>')
    for i, r in enumerate(rings, 1):
        out.append(f'<polygon points="{pts(r.track_xy())}" fill="rgba(199,54,44,0.06)" stroke="#C7362C" '
                   f'stroke-width="{sw * 1.6:.3f}" stroke-linejoin="round"/>')
        c = r.geom.representative_point()
        c = r.geom.buffer(-max(W, H) / 150).representative_point() if r.geom.buffer(-max(W, H) / 150).area > 0 else c
        out.append(f'<text x="{c.x - x0:.2f}" y="{y1 - c.y + fs * 2.2:.2f}" font-size="{fs * 1.6:.2f}" fill="#C7362C" '
                   f'font-weight="600" text-anchor="middle" font-family="sans-serif">{i}</text>')
    # 축척 막대와 북쪽 표시
    target = W / 5
    step = 10 ** math.floor(math.log10(target))
    bar = max(s * step for s in (1, 2, 5) if s * step <= target)
    bx, by = W * 0.04, H * 0.95
    out.append(f'<rect x="{bx:.2f}" y="{by - sw * 2:.2f}" width="{bar:.2f}" height="{sw * 2:.2f}" fill="#1F2A24"/>')
    out.append(f'<text x="{bx:.2f}" y="{by - sw * 4:.2f}" font-size="{fs * 1.3:.2f}" fill="#1F2A24" font-family="sans-serif">'
               f'{bar:g}m</text>')
    nx, ny = W * 0.95, H * 0.06
    out.append(f'<path d="M{nx:.2f} {ny - fs:.2f} l{fs * 0.5:.2f} {fs * 1.6:.2f} l{-fs:.2f} 0 z" fill="#1F2A24"/>'
               f'<text x="{nx:.2f}" y="{ny + fs * 1.9:.2f}" font-size="{fs:.2f}" text-anchor="middle" '
               f'font-family="sans-serif">N</text>')
    out.append("</svg>")
    return "".join(out)


def _jibun_table(rows: list[dict]) -> str:
    h = ['<table><thead><tr><th>지번</th><th>설계서</th><th class="r">사업면적</th><th class="r">㎡</th>'
         '<th class="r">필지면적</th><th>판정</th></tr></thead><tbody>']
    for r in rows:
        d = "-" if r["설계서"] is None else ("있음" if r["설계서"] else "없음")
        cls = "chk" if r["판정"] in BAD else "ok"
        h.append(f'<tr><td>{escape(r["지번"])}</td><td>{d}</td><td class="r num">{r["사업면적"]}</td>'
                 f'<td class="r num">{r["사업면적㎡"]:,.1f}</td><td class="r num">{r["필지면적"] or "-"}</td>'
                 f'<td class="{cls}">{escape(r["판정"])}</td></tr>')
    h.append("</tbody></table>")
    return "".join(h)


def report_html(rep: dict, rings, parcels, parcel_source: str) -> str:
    b = rep.get("경계", {})
    crs = rep.get("좌표계", {})
    ok = rep.get("원도면 대조 통과")
    jt = rep.get("지번표", {})
    rows = jt.get("브이월드") or jt.get("도면") or []
    nbad = sum(1 for r in rows if r["판정"] in BAD)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    H = [f'<!doctype html><html lang="ko"><head><meta charset="utf-8">'
         f'<meta name="viewport" content="width=device-width, initial-scale=1">'
         f'<title>{escape(rep["사업명"])} 점검 보고서</title><style>{CSS}</style></head><body><main>',
         f'<h1>{escape(rep["사업명"])}</h1>',
         f'<p class="meta">사업대상지 경계 점검 보고서, 원본 도면 {escape(rep["원본"])}, 작성 {now}</p>',
         '<div class="summary">',
         f'<div><b class="num">{escape(b.get("사업면적", "-"))}</b><span>사업면적, 구역 {b.get("구역 수", "-")}개</span></div>',
         f'<div><b>{"일치" if ok else "확인 필요"}</b><span>원도면 대조 (DXF 2007)</span></div>',
         f'<div><b class="num">{("EPSG:" + str(crs.get("epsg"))) if crs.get("확정") else "보류"}</b><span>좌표계</span></div>',
         f'<div><b>{"확인 " + str(nbad) + "곳" if nbad else ("일치" if rows else "-")}</b><span>지번 위치 대조</span></div>',
         '</div>']
    if rings:
        H.append(f'<figure>{_svg(rings, parcels)}<figcaption>빨간 선: 사업 경계(숫자는 구역 번호)'
                 + (f", 파란 선: {escape(parcel_source)}" if parcel_source else "") + "</figcaption></figure>")
    H.append('<h2>구역</h2><table><thead><tr><th>구역</th><th>레이어</th><th class="r">면적</th><th class="r">꼭짓점</th></tr></thead><tbody>')
    for i, z in enumerate(b.get("구역", []), 1):
        H.append(f'<tr><td>{i}</td><td>{escape(z["레이어"])}</td><td class="r num">{z["면적"]}</td><td class="r num">{z["꼭짓점"]}</td></tr>')
    H.append("</tbody></table>")
    H.append('<h2>원도면 대조</h2><table><thead><tr><th>항목</th><th>결과</th><th>내용</th></tr></thead><tbody>')
    for c in rep.get("원도면 대조", []):
        H.append(f'<tr><td>{escape(c["name"])}</td><td class="{"ok" if c["ok"] else "chk"}">{"통과" if c["ok"] else "불일치"}</td>'
                 f'<td class="num">{escape(c["detail"])}</td></tr>')
    H.append("</tbody></table>")
    H.append(f'<h2>좌표계</h2><p>{escape(crs.get("판정", "-"))}</p>')
    if crs.get("후보"):
        H.append('<table><thead><tr><th>후보</th><th>위경도</th><th>근거</th></tr></thead><tbody>')
        for h in crs["후보"]:
            H.append(f'<tr><td>EPSG:{h["epsg"]}</td><td class="num">{h["lat"]:.5f}, {h["lon"]:.5f}</td>'
                     f'<td>{escape("; ".join(h["근거"]))}</td></tr>')
        H.append("</tbody></table>")
    if jt.get("브이월드"):
        H.append("<h2>지번 위치 대조 (브이월드 실제 지적)</h2>" + _jibun_table(jt["브이월드"]))
    if jt.get("도면"):
        H.append("<h2>지번 위치 대조 (도면 속 지적)</h2>" + _jibun_table(jt["도면"]))
        if jt.get("생략"):
            H.append(f'<p class="meta">1㎡ 미만으로 선만 닿은 필지 {jt["생략"]}곳은 생략했습니다.</p>')
    if rows:
        H.append('<p class="meta">필지 일부만 사업하는 것은 정상입니다. 설계 지번 위에 경계가 있는지, 설계서에 없는 지번으로 넘어가는지만 판정합니다. '
                 '면적은 ha 소수점 둘째 자리까지 버림한 값입니다.</p>')
    if rep.get("설계서 필지 대조"):
        H.append('<h2>설계서 필지 대조 (필지조서 사업면적 ↔ 경계 겹침)</h2><table><thead><tr><th>지번</th>'
                 '<th class="r">설계 사업면적</th><th class="r">경계 겹침</th><th class="r">차이㎡</th><th>판정</th></tr></thead><tbody>')
        for c in rep["설계서 필지 대조"]:
            H.append(f'<tr><td>{escape(c["지번"])}</td><td class="r num">{c["설계 사업면적"]}</td><td class="r num">{c["경계 겹침"]}</td>'
                     f'<td class="r num">{c["차이㎡"]:+,.1f}</td><td class="{"ok" if c["판정"] == "일치" else "chk"}">{escape(c["판정"])}</td></tr>')
        H.append("</tbody></table>")
    if rep.get("경고"):
        H.append('<h2>확인 필요</h2><ul class="warn">' + "".join(f"<li>{escape(w)}</li>" for w in rep["경고"]) + "</ul>")
    H.append(f'<h2>결과 파일</h2><p class="num">{escape(rep.get("GPX") or "GPX 없음")}<br>{escape(rep.get("DXF") or "")}</p>')
    H.append('<div class="sign"><div>확인자</div><div>확인일</div></div></main></body></html>')
    return "".join(H)
