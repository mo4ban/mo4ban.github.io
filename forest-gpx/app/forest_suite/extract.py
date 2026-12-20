"""모형 공간에서 사업대상지 경계 후보를 찾고, 고른 레이어의 폐합 도형(면)과 열린 선(운재로 등)을 뽑는다."""
from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass, field

from ezdxf import recover
from ezdxf.path import from_hatch, make_path
from shapely.geometry import Polygon, MultiPolygon
from shapely.validation import make_valid

from .areas import ha_trunc

HATCH_SUFFIX = " (해치)"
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
class OpenLine:
    """닫히지 않은 선 (운재로·작업로 등). GPX·DXF 에 선으로만 나가고 사업면적에는 안 들어감"""
    layer: str
    handle: str
    dxftype: str
    vertices: list[tuple[float, float, float]]  # x, y, bulge (원본 그대로)
    pts: list[tuple[float, float]]              # 호를 채운 선


@dataclass
class LayerInfo:
    name: str
    counts: dict[str, int] = field(default_factory=dict)
    rings: list[Ring] = field(default_factory=list)
    lines: list[OpenLine] = field(default_factory=list)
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
    title_candidates: list[str] = field(default_factory=list)  # 표제란 등에서 찾은 사업명 후보
    layouts: list = field(default_factory=list)                  # 배치 정보 (layouts.LayoutInfo)
    doc: object = field(default=None, repr=False)                # 배치 그림을 그릴 때 쓰는 원본 문서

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


def _line_from(e) -> OpenLine | None:
    """열린 LWPOLYLINE·POLYLINE·LINE → OpenLine (면이 되는 것은 _ring_from 이 먼저 가져감)"""
    t = e.dxftype()
    if t == "LINE":
        a, b = e.dxf.start, e.dxf.end
        verts = [(a.x, a.y, 0.0), (b.x, b.y, 0.0)]
        pts = [(a.x, a.y), (b.x, b.y)]
    elif t in ("LWPOLYLINE", "POLYLINE"):
        if t == "POLYLINE" and not e.is_2d_polyline:
            return None
        verts = ([(p[0], p[1], p[2]) for p in e.get_points("xyb")] if t == "LWPOLYLINE" else
                 [(v.dxf.location.x, v.dxf.location.y, v.dxf.get("bulge", 0.0)) for v in e.vertices])
        try:
            pts = [(v.x, v.y) for v in make_path(e).flattening(FLATTEN_M)]
        except Exception:  # 해석할 수 없는 선은 건너뜀
            return None
    else:
        return None
    if len(pts) < 2 or math.dist(pts[0], pts[-1]) == 0 and len(pts) == 2:
        return None
    return OpenLine(e.dxf.layer, e.dxf.handle, t, verts, pts)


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
    titles: dict[str, float] = {}
    for e in msp:
        L = e.dxf.get("layer", "0")
        li = layers.get(L) or layers.setdefault(L, LayerInfo(L, score=_layer_score(L)))
        t = e.dxftype()
        li.counts[t] = li.counts.get(t, 0) + 1
        if t in ("LWPOLYLINE", "POLYLINE"):
            r = _ring_from(e)
            if r:
                li.rings.append(r)
            else:
                ln = _line_from(e)
                if ln:
                    li.lines.append(ln)
        elif t == "LINE":
            ln = _line_from(e)
            if ln:
                li.lines.append(ln)
        elif t == "HATCH":
            # 해치는 같은 레이어의 선과 따로 '레이어 (해치)' 항목으로 둔다 (다른 사업의 채우기가 섞이는 것 방지)
            hl = L + HATCH_SUFFIX
            hli = layers.get(hl) or layers.setdefault(hl, LayerInfo(hl, score=_layer_score(L)))
            hli.counts["HATCH"] = hli.counts.get("HATCH", 0) + 1
            try:
                hli.rings += _rings_from_hatch(e)
            except Exception:  # 해석할 수 없는 해치 경계(스플라인 등)는 건너뜀
                pass
        elif t == "TEXT" and (text_layers is None or L in text_layers):
            texts.append((L, e.dxf.insert.x, e.dxf.insert.y, e.dxf.text.strip()))
        if t in ("TEXT", "MTEXT"):
            _collect_title(e, titles)
        target = layers[L + HATCH_SUFFIX] if t == "HATCH" else li
        if len(target.ys) < 400:
            xy = _first_xy(e)
            if xy:
                target.ys.append(xy[1])
    # 배치(종이) 공간의 표제란: 글자, 블록 속성, 블록 안 글자
    for lay in doc.layouts:
        if lay.name == "Model":
            continue
        for e in lay:
            t = e.dxftype()
            if t in ("TEXT", "MTEXT"):
                _collect_title(e, titles, bonus=1.0)
            elif t == "INSERT":
                for a in getattr(e, "attribs", []):
                    _collect_title(a, titles, bonus=1.0)
                try:
                    for v in e.virtual_entities():
                        if v.dxftype() in ("TEXT", "MTEXT", "ATTDEF"):
                            _collect_title(v, titles, bonus=1.0)
                except Exception:
                    pass
    ranked = sorted(titles.items(), key=lambda kv: -kv[1])
    from .layouts import read_layouts
    try:
        lays = read_layouts(doc)
    except Exception:
        lays = []
    return Drawing(path, doc.dxfversion, doc.header.get("$INSUNITS"), layers, texts,
                   [k for k, v in ranked if v >= 3][:5], lays, doc)


TITLE_WORDS = ["숲가꾸기", "조림", "방제", "예방나무", "나무주사", "산불예방", "임도", "사방", "산림", "숲길", "벌채",
               "가지치기", "풀베기", "어린나무", "큰나무", "내화수", "공익", "경제림", "권역", "지구"]
TITLE_BAD = ["범례", "축척", "도면번호", "도면명", "설계자", "감리", "승인", "날짜", "일자", "비고", "면적", "ha", "㎡", "번지",
             "제외", "타권역", "작업방법", "해당", "반출", "표준지", "금지"]


def _plain(e) -> str:
    try:
        s = e.plain_text() if e.dxftype() == "MTEXT" else e.dxf.text
    except Exception:
        return ""
    s = re.sub(r"\s+", " ", (s or "").replace("\n", " ")).strip()
    s = re.sub(r"^[-*※•·\s]+", "", s)               # 앞머리 기호
    return re.sub(r"^(작업종|사업명|공사명|건명)\s*[:：]\s*", "", s).strip()


def _collect_title(e, titles: dict, bonus: float = 0.0) -> None:
    """사업명처럼 보이는 글자에 점수를 매긴다: 연도, '사업', 산림사업 낱말, 큰 글씨, 여러 번 나옴."""
    s = _plain(e)
    if not (6 <= len(s) <= 60) or not re.search("[가-힣]", s):
        return
    if any(b in s for b in TITLE_BAD) or looks_like_jibun(s):
        return
    if re.search(r"(구역|대상지|소반)$", s):  # 구역 이름표
        return
    sc = bonus
    if re.search(r"20\d\d", s):
        sc += 2
    if "사업" in s:
        sc += 2
    sc += min(sum(1 for w in TITLE_WORDS if w in s), 2) * 1.5
    try:
        h = e.dxf.height if e.dxftype() != "MTEXT" else e.dxf.char_height
        if h and h >= 5:
            sc += 1
    except Exception:
        pass
    if sc <= bonus:
        return
    titles[s] = max(titles.get(s, 0), sc) + (0.5 if s in titles else 0)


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
    seen: dict[str, int] = {}  # 같은 경고는 한 줄로 (도곽 6개면 6줄 나오던 것)
    for n in notes:
        seen[n] = seen.get(n, 0) + 1
    return rings, [n + (f" ({k}개)" if k > 1 else "") for n, k in seen.items()]


def select_lines(drw: Drawing, layer_names: list[str]) -> list[OpenLine]:
    """고른 레이어의 열린 선 (운재로 등)"""
    return [ln for name in layer_names for ln in (drw.layers[name].lines if name in drw.layers else [])]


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
