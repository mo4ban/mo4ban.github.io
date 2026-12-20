"""경계를 DXF 2007(AC1021)로 저장하고, 저장본을 다시 읽어 원본과 대조한다."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import ezdxf
from shapely.ops import unary_union

from .areas import ha_trunc
from .extract import OpenLine, Ring, _ring_from

OUT_LAYER = "사업대상지경계"
APPID = "FOREST_SUITE"  # 내보낸 DXF 선에 붙이는 표시 (원래 레이어·핸들)
COORD_TOL = 1e-6      # 꼭짓점 좌표 일치 허용 (m)
HAUSDORFF_TOL = 0.001  # 1mm
AREA_TOL_M2 = 0.01


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


def write_dxf2007(rings: list[Ring], out: Path, lines: list[OpenLine] | None = None) -> Path:
    doc = ezdxf.new("R2007", setup=False)
    doc.header["$INSUNITS"] = 6  # meters
    doc.layers.add(OUT_LAYER, color=1)
    if APPID not in doc.appids:
        doc.appids.add(APPID)
    msp = doc.modelspace()
    for r in rings:
        pl = msp.add_lwpolyline([(x, y, b) for x, y, b in r.vertices], format="xyb", close=True,
                                dxfattribs={"layer": OUT_LAYER})
        pl.set_xdata(APPID, [(1000, f"src_layer={r.layer}"), (1000, f"src_handle={r.handle}")])
        for h in r.holes:  # 해치 구멍은 같은 레이어에 따로 닫힌 선으로, 표시를 달아 둔다
            hp = msp.add_lwpolyline(h, close=True, dxfattribs={"layer": OUT_LAYER})
            hp.set_xdata(APPID, [(1000, "role=hole"), (1000, f"src_handle={r.handle}")])
    for ln in lines or []:  # 열린 선(운재로 등)은 닫지 않고 그대로, 표시를 달아 둔다
        lp = msp.add_lwpolyline([(x, y, b) for x, y, b in ln.vertices], format="xyb", close=False,
                                dxfattribs={"layer": OUT_LAYER})
        lp.set_xdata(APPID, [(1000, "role=line"), (1000, f"src_layer={ln.layer}"), (1000, f"src_handle={ln.handle}")])
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(out)
    return out


def verify(rings: list[Ring], dxf_path: Path) -> list[Check]:
    doc = ezdxf.readfile(dxf_path)
    got, hole_geoms = [], {}
    for e in doc.modelspace().query(f'LWPOLYLINE[layer=="{OUT_LAYER}"]'):
        try:
            xd = [v for _c, v in e.get_xdata(APPID)]
        except Exception:
            xd = []
        g = _ring_from(e)
        if not g:
            continue
        if "role=hole" in xd:
            src = next((v.split("=", 1)[1] for v in xd if v.startswith("src_handle=")), "")
            hole_geoms.setdefault(src, []).append(g.geom)
            continue
        src = next((v.split("=", 1)[1] for v in xd if v.startswith("src_handle=")), "")
        g.handle = src or g.handle
        got.append(g)
    for g in got:  # 구멍을 빼서 원본(해치)과 같은 면으로 되돌린다
        hs = hole_geoms.get(g.handle)
        if hs:
            from shapely.ops import unary_union as _uu
            g.geom = g.geom.difference(_uu(hs))
    checks = [Check("DXF 버전", doc.dxfversion == "AC1021", f"{doc.dxfversion} (R2007 = AC1021)"),
              Check("구역 수", len(got) == len(rings), f"원본 {len(rings)} / 저장본 {len(got)}")]
    nv_src = sum(len(r.vertices) for r in rings)
    nv_got = sum(len(g.vertices) for g in got)
    checks.append(Check("꼭짓점 수", nv_src == nv_got, f"원본 {nv_src} / 저장본 {nv_got}"))
    max_d = 0.0
    same = len(got) == len(rings)
    for a, b in zip(rings, got):
        if len(a.vertices) != len(b.vertices):
            same = False
            continue
        for (x1, y1, b1), (x2, y2, b2) in zip(a.vertices, b.vertices):
            max_d = max(max_d, abs(x1 - x2), abs(y1 - y2), abs(b1 - b2))
    checks.append(Check("꼭짓점 좌표", same and max_d <= COORD_TOL, f"최대 차이 {max_d:.9f}m"))
    ua = unary_union([r.geom for r in rings])
    ub = unary_union([g.geom for g in got]) if got else None
    if ub is not None:
        da = abs(ua.area - ub.area)
        checks.append(Check("면적", da <= AREA_TOL_M2, f"원본 {ha_trunc(ua.area)}ha / 저장본 {ha_trunc(ub.area)}ha (차이 {da:.4f}㎡)"))
        dp = abs(ua.length - ub.length)
        checks.append(Check("둘레", dp <= HAUSDORFF_TOL, f"차이 {dp:.6f}m"))
        hd = ua.hausdorff_distance(ub)
        checks.append(Check("최대 이격", hd <= HAUSDORFF_TOL, f"{hd:.6f}m (기준 1mm)"))
        checks.append(Check("외곽 범위", all(abs(p - q) <= COORD_TOL for p, q in zip(ua.bounds, ub.bounds)),
                            "bbox " + ", ".join(f"{v:.3f}" for v in ub.bounds)))
    return checks
