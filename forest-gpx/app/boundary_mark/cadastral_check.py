"""지번 위치 대조.

필지 면적의 몇 %를 쓰는지는 판정하지 않는다(일부만 시공하는 것이 정상).
사업 경계가 설계 지번 위에 실제로 놓였는지, 설계서에 없는 지번으로 넘어가는지만 본다.
"""
from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import Point
from shapely.ops import unary_union
from shapely.strtree import STRtree

from .areas import ha_trunc
from .extract import Drawing, normalize_jibun

SLIVER_M2 = 100.0  # 0.01ha 미만으로 넘어간 것은 '걸침 확인 필요'
TOUCH_M2 = 1.0     # 1㎡ 미만은 선이 닿은 정도(작도 잡음)로 보고 표에서 생략, 건수만 보고

MATCH = "위치 일치"
MISSING = "위치 불일치"
INTRUDE = "지번 외 침범"
SLIVER = "걸침 확인 필요"
FOUND = "경계가 놓임"  # 설계 지번 목록이 없을 때
NOLABEL = "지번 문자 없음"


@dataclass
class Parcel:
    label: str          # 원래 표기 (예: '산212-1임')
    jibun: str | None   # 정규화 (예: '산212-1')
    geom: object
    source: str         # '도면' / '브이월드'
    addr: str = ""


@dataclass
class Row:
    jibun: str
    label: str
    in_design: bool | None
    overlap_m2: float
    parcel_m2: float | None
    verdict: str
    point: tuple[float, float] | None = None  # 사업구역 안 대표점 (GPX 웨이포인트용)


def parcels_from_drawing(drw: Drawing, cadastre_layers: list[str], text_layers: list[str],
                         near=None) -> list[Parcel]:
    geoms = []
    for name in cadastre_layers:
        li = drw.layers.get(name)
        if li:
            geoms += [r.geom for r in li.rings if near is None or r.geom.intersects(near)]
    if not geoms:
        return []
    tree = STRtree(geoms)
    label = {}
    minx = min(g.bounds[0] for g in geoms); miny = min(g.bounds[1] for g in geoms)
    maxx = max(g.bounds[2] for g in geoms); maxy = max(g.bounds[3] for g in geoms)
    for L, x, y, t in drw.texts:
        if L not in text_layers or not normalize_jibun(t):
            continue
        if not (minx <= x <= maxx and miny <= y <= maxy):
            continue
        p = Point(x, y)
        hits = [i for i in tree.query(p) if geoms[i].contains(p)]
        if hits:  # 겹친 필지면 가장 작은 필지에 붙인다
            i = min(hits, key=lambda k: geoms[k].area)
            label.setdefault(i, t)
    out = []
    for i, g in enumerate(geoms):
        t = label.get(i, "")
        out.append(Parcel(t or "(지번 없음)", normalize_jibun(t), g, "도면"))
    return out


def design_jibun_from_drawing(drw: Drawing, layers: list[str]) -> list[str]:
    js = []
    for L, _x, _y, t in drw.texts:
        if L in layers:
            j = normalize_jibun(t)
            if j and j not in js:
                js.append(j)
    return js


def compare(boundary_geoms: list, parcels: list[Parcel], design: list[str] | None,
            touches: list | None = None) -> list[Row]:
    """touches 를 넘기면 1㎡ 미만으로 닿은 필지 지번을 거기에 모은다."""
    U = unary_union(boundary_geoms)
    rows: dict[str, Row] = {}
    for p in parcels:
        if not p.geom.intersects(U):
            continue
        ov = p.geom.intersection(U).area
        if ov < TOUCH_M2:
            if touches is not None and ov > 0:
                touches.append(p.jibun or p.label)
            continue
        key = p.jibun or f"?{id(p)}"
        if key in rows:  # 같은 지번이 여러 조각이면 합친다
            rows[key].overlap_m2 += ov
            rows[key].parcel_m2 = (rows[key].parcel_m2 or 0) + p.geom.area
            continue
        in_d = None if design is None else (p.jibun in design)
        part = p.geom.intersection(U)
        big = max(getattr(part, "geoms", [part]), key=lambda g: g.area)
        rp = big.representative_point()
        rows[key] = Row(p.jibun or "?", p.label, in_d, ov, p.geom.area, "", (rp.x, rp.y))
    for r in rows.values():
        if r.jibun == "?":
            r.verdict = SLIVER if r.overlap_m2 < SLIVER_M2 else NOLABEL
        elif design is None:
            r.verdict = SLIVER if r.overlap_m2 < SLIVER_M2 else FOUND
        elif r.in_design:
            r.verdict = MATCH
        else:
            r.verdict = SLIVER if r.overlap_m2 < SLIVER_M2 else INTRUDE
    out = sorted(rows.values(), key=lambda r: -r.overlap_m2)
    if design:
        present = {r.jibun for r in out}
        for j in design:
            if j not in present:
                out.append(Row(j, j, True, 0.0, None, MISSING))
    return out


def jibun_match_rate(rows: list[Row], design: list[str] | None) -> float:
    """좌표계 판정용: 설계 지번 중 경계가 실제로 놓인 비율 (설계 지번이 없으면 '지번이 붙은 필지 위에 놓인 면적 비율')."""
    if design:
        hit = {r.jibun for r in rows if r.verdict == MATCH}
        return len(hit & set(design)) / len(design)
    tot = sum(r.overlap_m2 for r in rows)
    lab = sum(r.overlap_m2 for r in rows if r.jibun != "?")
    return lab / tot if tot else 0.0


def table_md(rows: list[Row]) -> str:
    lines = ["| 지번 | 설계서 | 사업면적 | (㎡) | 필지면적 | 판정 |", "|---|---|---|---|---|---|"]
    for r in rows:
        d = "-" if r.in_design is None else ("있음" if r.in_design else "없음")
        pa = f"{ha_trunc(r.parcel_m2)}ha" if r.parcel_m2 else "-"
        lines.append(f"| {r.label} | {d} | {ha_trunc(r.overlap_m2)}ha | {r.overlap_m2:,.1f} | {pa} | {r.verdict} |")
    return "\n".join(lines)


def cross_check(drawing_rows: list[Row], vworld_rows: list[Row], min_m2: float = SLIVER_M2) -> list[str]:
    """도면 속 지적과 브이월드에서 경계가 놓인 지번이 서로 다르면 알려준다 (도면 지적이 오래됐거나 지번 표기가 틀린 경우)."""
    d = {r.jibun: r for r in drawing_rows if r.jibun and r.jibun != "?" and r.overlap_m2 >= min_m2}
    v = {r.jibun: r for r in vworld_rows if r.jibun and r.jibun != "?" and r.overlap_m2 >= min_m2}
    msgs = []
    only_d = [k for k in d if k not in v]
    only_v = [k for k in v if k not in d]
    if only_d:
        msgs.append("도면 속 지적에만 있는 지번: " + ", ".join(f"{d[k].label}({ha_trunc(d[k].overlap_m2)}ha)" for k in only_d))
    if only_v:
        msgs.append("브이월드에서만 나온 지번: " + ", ".join(f"{v[k].label}({ha_trunc(v[k].overlap_m2)}ha)" for k in only_v))
    if msgs:
        msgs.insert(0, "도면 지적과 실제 지적(브이월드)의 지번이 다릅니다. 도면 지적이 오래됐거나 지번 표기가 틀렸을 수 있습니다.")
    return msgs
