"""DWG/DXF 하나를 처리하는 전체 흐름."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from shapely.geometry import LineString
from shapely.ops import unary_union

from . import cadastral_check as cc
from . import crs as crsmod
from .areas import ha_trunc, sums_agree
from .convert_dwg import convert
from .dxf_export import verify, write_dxf2007
from .extract import read_drawing, select, select_lines
from .gpx_export import safe_filename, unique_path, write_gpx


@dataclass
class Job:
    source: str
    project: str
    boundary_layers: list[str]
    out_dir: str
    cadastre_layers: list[str] = field(default_factory=list)   # 도면 속 지적선 레이어
    jibun_text_layers: list[str] = field(default_factory=list)  # 도면 속 지번 문자 레이어
    design_layers: list[str] = field(default_factory=list)      # 설계 대상지적 (지번 문자) 레이어
    design_jibun: list[str] | None = None                       # 설계 지번 직접 입력
    max_ha: float = 1000
    hint_lonlat: tuple[float, float] | None = None
    force_epsg: int | None = None
    use_vworld: bool = True
    waypoints: bool = False  # GPX 에 지번 위치를 웨이포인트로 넣기
    design_areas: dict | None = None  # 설계서 필지조서: 지번 → 사업면적(㎡)
    design_tables: list | None = None  # 설계서의 필지표 후보 [{sheet, parcels: [(지번, 사업면적㎡)]}] — 경계 아래 지번으로 고름


def _rows(rows) -> list[dict]:
    return [{"지번": r.label, "정규": r.jibun, "설계서": r.in_design, "사업면적": f"{ha_trunc(r.overlap_m2)}ha",
             "사업면적㎡": round(r.overlap_m2, 1),
             "필지면적": f"{ha_trunc(r.parcel_m2)}ha" if r.parcel_m2 else None, "판정": r.verdict} for r in rows]


def run(job: Job, drw=None) -> dict:
    """drw 를 넘기면(화면에서 이미 읽은 도면) 변환·읽기를 건너뛴다."""
    out = Path(job.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rep: dict = {"사업명": job.project, "원본": Path(job.source).name, "경고": []}
    src = Path(job.source)

    # 1. DWG → DXF, 2. 도면 읽기
    if drw is None:
        if src.suffix.lower() == ".dwg":
            dxf, how = convert(src, out / "_work")
            rep["변환"] = how
        else:
            dxf = src
        drw = read_drawing(str(dxf))
    rep["도면 DXF 버전"] = drw.dxfversion
    rep["사업명 후보"] = drw.title_candidates
    rings, notes = select(drw, job.boundary_layers, job.max_ha)
    lines = select_lines(drw, job.boundary_layers)
    rep["경고"] += notes
    if not rings:
        rep["결과"] = "경계를 찾지 못했습니다"
        if lines:
            rep["경고"].append(f"고른 레이어에 열린 선 {len(lines)}개만 있습니다. 면(닫힌 경계) 레이어를 함께 고르세요.")
        return rep
    U = unary_union([r.geom for r in rings])
    rep["지번표"] = {}
    rep["경계"] = {"레이어": job.boundary_layers, "구역 수": len(rings), "사업면적": f"{ha_trunc(U.area)}ha",
                 "구역": [{"면적": f"{ha_trunc(r.area)}ha", "꼭짓점": len(r.vertices), "레이어": r.layer,
                         "핸들": r.handle} for r in rings]}
    if lines:
        rep["경계"]["선 수"] = len(lines)
        rep["경계"]["선"] = [{"길이": f"{LineString(ln.pts).length:,.0f}m", "레이어": ln.layer, "핸들": ln.handle} for ln in lines]
    overlap = sum(r.area for r in rings) - U.area
    if overlap > 1.0:  # 버림 전 ㎡ 로 판단해야 절사 차이에 묻히지 않는다
        rep["경고"].append(f"구역끼리 {overlap:,.1f}㎡ 겹칩니다. 사업면적은 겹친 부분을 한 번만 셉니다"
                         f"({ha_trunc(U.area)}ha). GPX 는 구역별 선을 그대로 내보냅니다.")
    ok_sum, diff = sums_agree(U.area, [r.area for r in rings])
    rep["경계"]["구역별 합계"] = f"{sum(ha_trunc(r.area) for r in rings)}ha" + ("" if ok_sum else f" (전체와 {diff}ha 차이)")

    # 3. DXF 2007 저장 + 원도면 대조
    stem = safe_filename(job.project)
    dxf_out = write_dxf2007(rings, unique_path(out, f"{stem}_경계", ".dxf"), lines)
    checks = verify(rings, dxf_out)
    rep["DXF"] = dxf_out.name
    rep["원도면 대조"] = [asdict(c) for c in checks]
    rep["원도면 대조 통과"] = all(c.ok for c in checks)

    # 4. 좌표계
    ok, msg = crsmod.proj_self_test()
    if not ok:
        rep["경고"].append(msg)
    c = U.centroid
    near = U.envelope.buffer(30)
    draw_parcels = []
    if job.cadastre_layers:
        tl = list(dict.fromkeys((job.jibun_text_layers or job.cadastre_layers) + job.design_layers))
        draw_parcels = cc.parcels_from_drawing(drw, job.cadastre_layers, tl, near)
    if job.design_tables and draw_parcels:
        # 설계서에 필지표가 여러 개면, 경계 아래에 실제로 놓인 지번과 가장 많이 겹치는 표를 쓴다
        under = {r.jibun for r in cc.compare([r.geom for r in rings], draw_parcels, None) if r.jibun != "?"}
        def fit(t):
            js = {j for j, _a in t["parcels"]}
            return (len(js & under) / max(len(js), 1), len(js & under))
        best = max(job.design_tables, key=fit)
        if fit(best)[1] > 0:
            job.design_jibun = [j for j, _a in best["parcels"]]
            job.design_areas = {j: a for j, a in best["parcels"]}
            rep["설계서 필지표"] = f'{best["sheet"]} ({len(best["parcels"])}필지, 경계 아래 지번 {fit(best)[1]}개 일치)'
    design = job.design_jibun
    if design is None and job.design_layers:
        design = cc.design_jibun_from_drawing(drw, job.design_layers) or None
    rep["설계 지번"] = design
    vw_scores, vw_rows, vw_parcels, vw_err = {}, {}, {}, None
    from .vworld import load_key
    key, _domain = load_key()
    if job.use_vworld and key:
        from . import vworld
        # 사용자가 좌표계를 정했으면 그 좌표계로만 대조, 아니면 두 후보 모두 조회해 판정 근거로 쓴다
        for epsg in ([job.force_epsg] if job.force_epsg else crsmod.MAIN):
            try:
                parcels = vworld.fetch_parcels(near.bounds, epsg, key)
            except Exception as e:  # 네트워크/키 오류는 보고만 하고 계속
                vw_err = str(e)
                rep["경고"].append(f"브이월드 조회 실패(EPSG:{epsg}): {e}")
                continue
            vw_parcels[epsg] = parcels
            rows = cc.compare([r.geom for r in rings], parcels, design)
            vw_rows[epsg] = rows
            vw_scores[epsg] = cc.jibun_match_rate(rows, design) if rows else 0.0
        if not job.force_epsg and len(vw_scores) < len(crsmod.MAIN):
            vw_scores = {}  # 한쪽만 조회되면 치우친 판정이 되므로 좌표계 근거로 쓰지 않는다
    hint = job.hint_lonlat
    site = next((li.location for li in getattr(drw, "layouts", []) if li.location), None)
    if site:
        rep["표제란 위치"] = site
    if hint is None and site and key and job.use_vworld:
        try:
            from .vworld import geocode
            hint = geocode(site, key)
            if hint:
                rep["표제란 위치 좌표"] = [round(hint[0], 6), round(hint[1], 6)]
        except Exception as e:
            rep["경고"].append(f"표제란 위치를 좌표로 바꾸지 못했습니다: {e}")
    res = crsmod.judge(c.x, c.y, hint, vw_scores or None)
    cands = [{"epsg": h.epsg, "이름": crsmod.NAMES[h.epsg], "lat": h.lat, "lon": h.lon, "점수": h.score,
              "근거": h.reasons} for h in res.hypotheses]
    if job.force_epsg:
        epsg, decided = job.force_epsg, True
        rep["좌표계"] = {"판정": f"EPSG:{epsg} ({crsmod.NAMES.get(epsg, '')}, 사용자 확인)", "epsg": epsg,
                      "확정": True, "후보": cands}
    else:
        epsg, decided = res.epsg, res.decided
        rep["좌표계"] = {"판정": res.summary(), "epsg": epsg, "확정": decided, "후보": cands,
                      "근거": {f"EPSG:{h.epsg}": h.reasons for h in res.hypotheses}}
        rep["경고"] += res.warnings
    mixed = crsmod.mixed_layers({n: li.median_y for n, li in drw.layers.items()}, c.y)
    if mixed:
        rep["경고"].append("경계와 약 10만m 떨어진 레이어가 있습니다. 다른 좌표계로 그린 것일 수 있습니다: "
                         + ", ".join(mixed))

    # 5. 지번 위치 대조
    draw_rows = None
    if job.cadastre_layers:
        parcels = draw_parcels
        touches: list = []
        rows = cc.compare([r.geom for r in rings], parcels, design, touches)
        draw_rows = rows
        md = cc.table_md(rows)
        if touches:
            md += f"\n\n1㎡ 미만으로 선만 닿은 필지 {len(touches)}곳은 표에서 생략했습니다."
        rep["지번 대조 (도면 속 지적)"] = md
        rep["지번표"]["도면"] = _rows(rows)
        rep["지번표"]["생략"] = len(touches)
        bad = [r for r in rows if r.verdict in (cc.MISSING, cc.INTRUDE, cc.NOLABEL)]
        if bad:
            rep["경고"].append("지번 대조 확인 필요: " + ", ".join(f"{r.label}({r.verdict})" for r in bad[:12])
                             + (" 외" if len(bad) > 12 else ""))
    if decided and epsg in vw_rows:
        rep["지번 대조 (브이월드)"] = cc.table_md(vw_rows[epsg])
        rep["지번표"]["브이월드"] = _rows(vw_rows[epsg])
        if draw_rows is not None:
            diff = cc.cross_check(draw_rows, vw_rows[epsg])
            rep["지번 차이"] = diff
            if diff:
                rep["경고"].append(" ".join(diff))
    elif not key:
        rep["경고"].append("브이월드 키가 없어 실제 지적 대조는 건너뛰었습니다.")

    # 5-1. 설계서 필지조서의 사업면적과 실제 경계 겹침 면적 비교
    if job.design_areas:
        src = vw_rows.get(epsg) if decided and epsg in vw_rows else draw_rows
        got = {}
        for r in src or []:
            got[r.jibun] = got.get(r.jibun, 0) + r.overlap_m2
        cmp_rows = []
        for j, want in job.design_areas.items():
            have = got.get(j, 0.0)
            diff = have - (want or 0)
            ok = want is None or abs(diff) <= max(100.0, (want or 0) * 0.05)  # 0.01ha 또는 5% 이내
            cmp_rows.append({"지번": j, "설계 사업면적": f"{ha_trunc(want)}ha" if want is not None else "-",
                             "경계 겹침": f"{ha_trunc(have)}ha", "차이㎡": round(diff, 1),
                             "판정": "일치" if ok else ("경계가 더 큼" if diff > 0 else "경계가 더 작음")})
        rep["설계서 필지 대조"] = cmp_rows
        bad = [c for c in cmp_rows if c["판정"] != "일치"]
        if bad:
            rep["경고"].append("설계서 사업면적과 경계가 다른 지번: " + ", ".join(f'{c["지번"]}({c["차이㎡"]:+,.0f}㎡)' for c in bad[:10]))

    # 6. GPX
    if decided:
        wps = None
        if job.waypoints:
            src_rows = vw_rows.get(epsg) if epsg in vw_rows else draw_rows
            wps = [(r.label.replace(" ", ""), r.point[0], r.point[1], f"사업면적 {ha_trunc(r.overlap_m2)}ha, {r.verdict}")
                   for r in (src_rows or []) if r.point and r.jibun != "?" and r.overlap_m2 >= cc.SLIVER_M2]
            rep["웨이포인트"] = len(wps)
        tracks = []
        for i, r in enumerate(rings, 1):
            tracks.append((f"구역{i}", r.track_xy()))
            for k, h in enumerate(r.tracks()[1:], 1):
                tracks.append((f"구역{i}_제외{k}", h))
        seen: dict[str, int] = {}
        for ln in lines:  # 열린 선은 레이어 이름 + 번호 (예: c-운재로_선1)
            seen[ln.layer] = seen.get(ln.layer, 0) + 1
            tracks.append((f"{ln.layer}_선{seen[ln.layer]}", ln.pts, False))
        gpx = write_gpx(tracks, epsg, job.project, out, wps)
        rep["GPX 트랙"] = len(tracks)
        rep["GPX"] = gpx.name
        rep["결과"] = "완료"
    else:
        rep["결과"] = "좌표계 판정 보류로 GPX 를 만들지 않았습니다"

    (out / f"{stem}_점검.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / f"{stem}_점검.md").write_text(report_md(rep), encoding="utf-8")
    from .report import report_html
    shown = vw_parcels.get(epsg) if decided and epsg in vw_parcels else draw_parcels
    src = "브이월드 실제 지적" if decided and epsg in vw_parcels else ("도면 속 지적" if draw_parcels else "")
    (out / f"{stem}_점검보고서.html").write_text(report_html(rep, rings, shown, src), encoding="utf-8")
    rep["보고서"] = f"{stem}_점검보고서.html"
    return rep


def report_md(rep: dict) -> str:
    L = [f"# {rep['사업명']} 점검 보고서", "", f"- 원본: {rep['원본']}", f"- 결과: **{rep.get('결과')}**"]
    if "경계" in rep:
        b = rep["경계"]
        L += [f"- 경계 레이어: {', '.join(b['레이어'])}", f"- 구역 {b['구역 수']}개, 사업면적 **{b['사업면적']}**", ""]
        L += ["| 구역 | 면적 | 꼭짓점 |", "|---|---|---|"]
        L += [f"| {i} | {z['면적']} | {z['꼭짓점']} |" for i, z in enumerate(b["구역"], 1)]
    if "원도면 대조" in rep:
        L += ["", "## 원도면 대조 (DXF 2007)", "", "| 항목 | 결과 | 내용 |", "|---|---|---|"]
        L += [f"| {c['name']} | {'통과' if c['ok'] else '불일치'} | {c['detail']} |" for c in rep["원도면 대조"]]
    if "좌표계" in rep:
        L += ["", "## 좌표계", "", f"**{rep['좌표계']['판정']}**", ""]
        for k, v in rep["좌표계"].get("근거", {}).items():
            L.append(f"- {k}: " + "; ".join(v))
    for k in ("지번 대조 (도면 속 지적)", "지번 대조 (브이월드)"):
        if k in rep:
            L += ["", f"## {k}", "", rep[k]]
    if rep.get("경고"):
        L += ["", "## 확인 필요", ""] + [f"- {w}" for w in rep["경고"]]
    if rep.get("GPX"):
        L += ["", f"GPX: `{rep['GPX']}`  /  DXF: `{rep['DXF']}`"]
    return "\n".join(L) + "\n"
