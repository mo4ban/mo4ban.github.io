"""모형 공간에서 사업대상지 경계 후보를 찾고, 고른 레이어의 폐합 도형을 뽑는다."""
from __future__ import annotations

import math
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field

from ezdxf import recover
from ezdxf.path import from_hatch, make_path
from shapely.geometry import Polygon, MultiPolygon
from shapely.validation import make_valid

from .areas import ha_trunc

FLATTEN_M = 0.05  # 호(bulge) 구간을 점으로 채울 때 허용 오차 (m)
CLOSE_TOL = 0.01  # 시작점-끝점이 이 거리 안이면 닫힌 것으로 본다 (m)

POSITIVE = [("사업대상지", 6), ("대상지 라인", 5), ("최종대상지", 6), ("사업구역", 6), ("구역계", 5),
            ("시업지", 4), ("사업지", 4), ("경계", 4), ("boundary", 4), ("bnd", 2), ("대상지", 2)]
NEGATIVE = [("지적", -6), ("지번", -6), ("표준지", -5), ("도곽", -6), ("범례", -6), ("현황", -4),
            ("등고", -4), ("그리드", -5), ("제외", -4), ("임도", -3), ("국도", -3), ("읍면동", -5), ("리경계", -5),
            ("소반", -2), ("타권역", -10), ("grid", -6)]  # 소반경계는 사업구역 안을 나누는 선이라 바깥 경계보다 낮게


@dataclass
class Ring:
    layer: str
    handle: str
    dxftype: str
    vertices: list[tuple[float, float, float]]  # x, y, bulge (원본 그대로)
    geom: Polygon | MultiPolygon                 # 호를 점으로 채운 면
    self_intersecting: bool = False
    path_xy: list[tuple[float, float]] = field(default_factory=list)  # 호를 채운 선 (원래 그린 순서)
    holes: list[list[tuple[float, float]]] = field(default_factory=list)  # 해치 안쪽 구멍(제외 구역)

    @property
    def area(self) -> float:
        return self.geom.area

    def track_xy(self) -> list[tuple[float, float]]:
        """GPX 로 내보낼 선: 원래 그린 순서 그대로, 닫힘."""
        pts = list(self.path_xy)
        if pts and pts[0] != pts[-1]:
            pts.append(pts[0])
        return pts

    def tracks(self) -> list[list[tuple[float, float]]]:
        """GPX 트랙: 바깥 경계 + 구멍(있으면) 각각."""
        out = [self.track_xy()]
        for h in self.holes:
            out.append(list(h) + ([h[0]] if h and h[0] != h[-1] else []))
        return out


@dataclass
class LayerInfo:
    name: str
    counts: dict[str, int] = field(default_factory=dict)
    rings: list[Ring] = field(default_factory=list)
    ys: list[float] = field(default_factory=list)
    score: int = 0

    @property
    def median_y(self) -> float | None:
        return statistics.median(self.ys) if self.ys else None


@dataclass
class Drawing:
    path: str
    dxfversion: str
    insunits: int | None
    layers: dict[str, LayerInfo]
    texts: list[tuple[str, float, float, str]]  # layer, x, y, text

    def candidates(self, max_ha: float = 1000) -> list[LayerInfo]:
        out = [li for li in self.layers.values() if any(r.area <= max_ha * 1e4 for r in li.rings)]
        return sorted(out, key=lambda li: (-li.score, -len(li.rings)))


def _layer_score(name: str) -> int:
    n = name.lower()
    s = sum(w for k, w in POSITIVE if k in n) + sum(w for k, w in NEGATIVE if k in n)
    return s


def _ring_from(e) -> Ring | None:
    t = e.dxftype()
    if t == "LWPOLYLINE":
        verts = [(p[0], p[1], p[2]) for p in e.get_points("xyb")]
        closed = e.closed
    elif t == "POLYLINE":
        if not e.is_2d_polyline:
            return None
        verts = [(v.dxf.location.x, v.dxf.location.y, v.dxf.get("bulge", 0.0)) for v in e.vertices]
        closed = e.is_closed
    else:
        return None
    if len(verts) < 3:
        return None
    if not closed:
        if math.dist(verts[0][:2], verts[-1][:2]) > CLOSE_TOL:
            return None
    pts = [(v.x, v.y) for v in make_path(e).flattening(FLATTEN_M)]
    if len(pts) < 3:
        return None
    poly = Polygon(pts)
    bad = not poly.is_valid
    if bad:
        fixed = make_valid(poly)
        polys = [g for g in getattr(fixed, "geoms", [fixed]) if isinstance(g, (Polygon, MultiPolygon))]
        if not polys:
            return None
        flat = []
        for g in polys:
            flat += list(getattr(g, "geoms", [g]))
        poly = MultiPolygon(flat) if len(flat) > 1 else flat[0]
    if poly.area <= 0:
        return None
    return Ring(e.dxf.layer, e.dxf.handle, t, verts, poly, bad, pts)


def _rings_from_hatch(e) -> list[Ring]:
    """해치 경계 경로 → 바깥 경계마다 Ring 1개, 안쪽 경로는 구멍(짝수/홀수 규칙)."""
    paths = []
    for p in from_hatch(e):
        pts = [(v.x, v.y) for v in p.flattening(FLATTEN_M)]
        if len(pts) >= 3:
            g = make_valid(Polygon(pts))
            if g.area > 0:
                paths.append((pts, g))
    if not paths:
        return []
    paths.sort(key=lambda t: -t[1].area)
    depth, parent = [], []
    for i, (_pts, g) in enumerate(paths):
        rp = g.representative_point()
        cont = [j for j in range(i) if paths[j][1].contains(rp)]
        depth.append(len(cont))
        parent.append(cont[-1] if cont else None)
    rings = []
    for i, (pts, g) in enumerate(paths):
        if depth[i] % 2:
            continue
        holes = [paths[j][0] for j in range(len(paths)) if parent[j] == i and depth[j] % 2]
        poly = Polygon(pts, holes)
        bad = not poly.is_valid
        if bad:
            fixed = make_valid(poly)
            parts = [q for q in getattr(fixed, "geoms", [fixed]) if isinstance(q, (Polygon, MultiPolygon))]
            flat = [x for q in parts for x in getattr(q, "geoms", [q])]
            if not flat:
                continue
            poly = MultiPolygon(flat) if len(flat) > 1 else flat[0]
        rings.append(Ring(e.dxf.layer, f"{e.dxf.handle}#{i}", "HATCH", [(x, y, 0.0) for x, y in pts], poly, bad,
                          pts, holes))
    return rings


def _first_xy(e):
    t = e.dxftype()
    try:
        if t == "LWPOLYLINE":
            p = e.get_points("xy")
            return p[0] if p else None
        if t == "HATCH":
            for p in from_hatch(e):
                for v in p.flattening(1.0):
                    return (v.x, v.y)
            return None
        if t in ("TEXT", "MTEXT", "INSERT"):
            return e.dxf.insert[:2]
        if t == "LINE":
            return e.dxf.start[:2]
        if t == "POLYLINE":
            v = next(iter(e.vertices), None)
            return v.dxf.location[:2] if v else None
        if t in ("CIRCLE", "ARC"):
            return e.dxf.center[:2]
    except Exception:
        return None
    return None


def read_drawing(path: str, text_layers: set[str] | None = None) -> Drawing:
    doc, _auditor = recover.readfile(path)
    msp = doc.modelspace()
    layers: dict[str, LayerInfo] = {}
    texts = []
    for e in msp:
        L = e.dxf.get("layer", "0")
        li = layers.get(L) or layers.setdefault(L, LayerInfo(L, score=_layer_score(L)))
        t = e.dxftype()
        li.counts[t] = li.counts.get(t, 0) + 1
        if t in ("LWPOLYLINE", "POLYLINE"):
            r = _ring_from(e)
            if r:
                li.rings.append(r)
        elif t == "HATCH":
            try:
                li.rings += _rings_from_hatch(e)
            except Exception:  # 해석할 수 없는 해치 경계(스플라인 등)는 건너뜀
                pass
        elif t == "TEXT" and (text_layers is None or L in text_layers):
            texts.append((L, e.dxf.insert.x, e.dxf.insert.y, e.dxf.text.strip()))
        if len(li.ys) < 400:
            xy = _first_xy(e)
            if xy:
                li.ys.append(xy[1])
    return Drawing(path, doc.dxfversion, doc.header.get("$INSUNITS"), layers, texts)


def select(drw: Drawing, layer_names: list[str], max_ha: float = 1000, min_m2: float = 0.0) -> tuple[list[Ring], list[str]]:
    """고른 레이어의 폐합 도형. 도곽처럼 너무 큰 것(max_ha 초과)은 빼고 경고를 남긴다."""
    rings, notes = [], []
    for name in layer_names:
        li = drw.layers.get(name)
        if not li:
            notes.append(f"레이어 '{name}' 가 도면에 없습니다.")
            continue
        for r in li.rings:
            if r.area > max_ha * 1e4:
                notes.append(f"'{name}' 의 {ha_trunc(r.area)}ha 도형은 도곽 등으로 보고 제외했습니다.")
                continue
            if r.area < min_m2:
                continue
            if r.self_intersecting:
                notes.append(f"'{name}' 핸들 {r.handle}: 선이 스스로 교차해 면을 나눠 계산했습니다.")
            if r.area < 10:
                notes.append(f"'{name}' 핸들 {r.handle}: 면적 {r.area:.1f}㎡의 아주 작은 조각입니다.")
            rings.append(r)
    return rings, notes


JIBUN_RE = re.compile(r"^\s*(산)?\s*(\d+)(?:\s*-\s*(\d+))?\s*([^\d\s-])?")


JIMOK = "전답과목임광염대장학주창도철제천구유양수공체사종잡"
LOOKS_JIBUN = re.compile(r"^\s*(?:산\s*\d+(?:\s*-\s*\d+)?|\d+\s*-\s*\d+|\d+(?=\s*[" + JIMOK + r"]))\s*[" + JIMOK + r"]?\s*$")


def looks_like_jibun(s: str) -> bool:
    """좌표·번호 같은 숫자와 구분: '산'으로 시작하거나, 부번(-)이 있거나, 지목 글자로 끝나야 지번으로 본다."""
    return bool(s and LOOKS_JIBUN.match(s.strip()))


def normalize_jibun(s: str) -> str | None:
    """'산212-1임', '산 212-1 임', '1192-5 도' → '산212-1' / '1192-5' (지목 글자 제거)."""
    m = JIBUN_RE.match(s or "")
    if not m:
        return None
    san, bon, bu, _jimok = m.groups()
    return f"{'산' if san else ''}{int(bon)}" + (f"-{int(bu)}" if bu else "")
