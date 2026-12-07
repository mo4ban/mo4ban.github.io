"""리(법정리) 경계·이름 — 브이월드 2D 데이터 API 의 LT_C_ADRI_INFO 레이어.

지도에서 보이는 범위를 0.05° 칸으로 나눠 칸마다 한 번 받아 PC 에 30일 저장해 두고 다시 쓴다.
"""
from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path
from .paths import CONF

LAYER = "LT_C_ADRI_INFO"
CELL = 0.05          # 약 5km 칸
MAX_CELLS = 36       # 이보다 넓으면 더 확대해 달라고 한다
CACHE_DAYS = 30
MIN_ZOOM = 11


class RiError(RuntimeError):
    pass


def _cache_dir() -> Path:
    return Path(os.environ.get("RI_CACHE") or CONF / "ri")


def _name(props: dict) -> tuple[str, str]:
    """(리 이름, 전체 이름). 칸 이름이 조금 달라도 찾는다."""
    low = {str(k).lower(): v for k, v in props.items()}
    full = str(low.get("full_nm") or "").strip()
    name = str(low.get("li_kor_nm") or "").strip()
    if not name:
        name = next((str(v).strip() for k, v in low.items() if k.endswith("kor_nm") and v), "")
    if not name and full:
        name = full.split()[-1]
    return name, full


def _fetch(geom_filter: str, get) -> list[dict]:
    """geomFilter(BOX·POINT)에 걸리는 리 [{code, name, full, geometry(GeoJSON, 경위도)}]."""
    from shapely.geometry import mapping, shape
    box = geom_filter
    out = []
    page = 1
    while True:
        res = get({"service": "data", "version": "2.0", "request": "GetFeature", "format": "json", "errorformat": "json",
                   "size": 1000, "page": page, "data": LAYER, "geomFilter": box, "geometry": "true", "attribute": "true",
                   "crs": "EPSG:4326"})
        for f in res["features"]:
            props = f.get("properties") or {}
            name, full = _name(props)
            code = str(props.get("li_cd") or f.get("id") or full or name)
            try:
                g = shape(f["geometry"]).simplify(0.00003)  # 약 3m — 지도에 그리기엔 충분
            except Exception:
                continue
            out.append({"code": code, "name": name, "full": full, "geometry": mapping(g)})
        if page >= res["total_pages"]:
            break
        page += 1
    return out


def _cache_file(cx: int, cy: int) -> Path:
    # v2: 예전(1.5.5~1.6.1)에 빈 결과까지 30일 저장한 것은 버리고 새로 받음
    return _cache_dir() / f"v2_{cx}_{cy}.json"


def _load(cx: int, cy: int):
    p = _cache_file(cx, cy)
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text("utf-8"))
    except Exception:
        return None
    feats = d.get("features", [])
    missed = [m for m in d.get("missed", []) if time.time() - m[2] < 86400]  # 빈 자리로 확인한 점 [경도, 위도, 시각]
    age = time.time() - p.stat().st_mtime
    # 빈 칸(바다·휴전선 북쪽 또는 브이월드가 잠깐 비워 준 것)은 하루만 믿음
    if age > (CACHE_DAYS if feats else 1) * 86400:
        return None
    return {"features": feats, "missed": missed}


def _save(cx: int, cy: int, feats: list[dict], missed: list | None = None):
    p = _cache_file(cx, cy)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".part")
        tmp.write_text(json.dumps({"features": feats, "missed": missed or []}, ensure_ascii=False), "utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def _cell(cx: int, cy: int, get) -> list[dict]:
    c = _load(cx, cy)
    if c is not None:
        return c["features"]
    feats = _fetch(f"BOX({cx * CELL:.4f},{cy * CELL:.4f},{(cx + 1) * CELL:.4f},{(cy + 1) * CELL:.4f})", get)
    _save(cx, cy, feats)
    return feats


GAP_MIN = 0.0025 ** 2   # 이보다 작은 빈틈(약 6ha)은 무시
GAP_MAX_ASK = 8         # 한 번에 다시 물어볼 빈틈 수


def _fill_gaps(bounds, seen: dict, get):
    """받은 리들 사이에 빈 곳이 있으면(브이월드가 칸 경계에 걸친 리를 빠뜨린 경우) 그 자리 점으로 다시 물어봄.
    찾으면 그 칸 저장 파일에 더하고, 없으면(바다·휴전선 북쪽) 하루 동안 다시 묻지 않음."""
    from shapely.geometry import Point, box, shape
    from shapely.ops import unary_union
    polys = []
    for f in seen.values():
        try:
            polys.append(shape(f["geometry"]).buffer(0))
        except Exception:
            pass
    gap = box(*bounds)
    if polys:
        gap = gap.difference(unary_union(polys))
    pieces = sorted((g for g in getattr(gap, "geoms", [gap]) if g.area > GAP_MIN), key=lambda g: -g.area)
    asked = 0
    for piece in pieces:
        if asked >= GAP_MAX_ASK:
            break
        pt = piece.representative_point()
        if any(shape(f["geometry"]).buffer(0).contains(pt) for f in seen.values()):
            continue  # 앞에서 찾은 리가 이미 채움
        cx, cy = math.floor(pt.x / CELL), math.floor(pt.y / CELL)
        c = _load(cx, cy) or {"features": _cell(cx, cy, get), "missed": []}
        if any(piece.contains(Point(m[0], m[1])) for m in c["missed"]):
            continue  # 하루 안에 이미 물어봤는데 없던 자리
        asked += 1
        found = [f for f in _fetch(f"POINT({pt.x:.6f} {pt.y:.6f})", get) if f["code"] not in seen]
        for f in found:
            seen[f["code"]] = f
        have = {f["code"] for f in c["features"]}
        _save(cx, cy, c["features"] + [f for f in found if f["code"] not in have],
              c["missed"] + ([] if found else [[round(pt.x, 6), round(pt.y, 6), time.time()]]))


def _center(g):
    """이름 붙일 자리: 가장 큰 조각 안에서 경계와 가장 먼 점 (눈으로 보는 '한가운데')."""
    from shapely.ops import polylabel
    part = max(getattr(g, "geoms", [g]), key=lambda x: x.area)
    try:
        return polylabel(part, tolerance=max(part.length / 2000, 0.00002))
    except Exception:
        return part.representative_point()


def geojson(bounds: tuple[float, float, float, float], zoom: int, get=None) -> dict:
    """보이는 범위의 리 경계 FeatureCollection. 각 리에 이름과 이름 붙일 자리(label: [경도, 위도])."""
    from shapely.geometry import shape
    if zoom < MIN_ZOOM:
        raise RiError("리 경계는 지도를 더 확대하면 보입니다.")
    if get is None:
        from .vworld import VWorldError, _get, load_key
        key, domain = load_key()
        if not key:
            raise RiError("브이월드 API 키가 없습니다. 설정에서 넣어 주세요.")

        def get(params):
            try:
                return _get({**params, "key": key, "domain": domain})
            except VWorldError as e:
                raise RiError(str(e)) from e
    w, s, e, n = bounds
    xs = range(math.floor(w / CELL), math.floor(e / CELL) + 1)
    ys = range(math.floor(s / CELL), math.floor(n / CELL) + 1)
    if len(xs) * len(ys) > MAX_CELLS:
        raise RiError("리 경계: 범위가 너무 넓습니다. 지도를 더 확대해 주세요.")
    seen: dict[str, dict] = {}
    for cx in xs:
        for cy in ys:
            for f in _cell(cx, cy, get):
                seen.setdefault(f["code"], f)
    _fill_gaps((w, s, e, n), seen, get)
    feats = []
    for f in seen.values():
        g = shape(f["geometry"])
        if g.is_empty:
            continue
        p = _center(g)
        feats.append({"type": "Feature", "geometry": f["geometry"],
                      "properties": {"code": f["code"], "name": f["name"], "full": f["full"], "label": [round(p.x, 6), round(p.y, 6)]}})
    # 경계선: 이웃 리와 맞닿은 선이 두 번 그려지면 점선이 겹쳐 실선처럼 보이므로 합쳐서 한 줄로
    from shapely.geometry import mapping
    from shapely.ops import linemerge, unary_union
    shapes = [shape(f["geometry"]) for f in feats]
    lines = unary_union([g.boundary for g in shapes]) if shapes else None
    if lines is not None and not lines.is_empty:
        try:
            lines = linemerge(lines)
        except Exception:
            pass
    return {"type": "FeatureCollection", "features": feats,
            "lines": mapping(lines) if lines is not None and not lines.is_empty else None}
