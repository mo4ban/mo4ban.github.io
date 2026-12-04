"""리(법정리) 경계·이름 — 브이월드 2D 데이터 API 의 LT_C_ADRI_INFO 레이어.

지도에서 보이는 범위를 0.05° 칸으로 나눠 칸마다 한 번 받아 PC 에 30일 저장해 두고 다시 쓴다.
"""
from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path

LAYER = "LT_C_ADRI_INFO"
CELL = 0.05          # 약 5km 칸
MAX_CELLS = 36       # 이보다 넓으면 더 확대해 달라고 한다
CACHE_DAYS = 30
MIN_ZOOM = 11


class RiError(RuntimeError):
    pass


def _cache_dir() -> Path:
    return Path(os.environ.get("RI_CACHE") or Path.home() / ".boundary_mark" / "ri")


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


def _fetch_cell(cx: int, cy: int, get) -> list[dict]:
    """칸 하나의 리 [{code, name, full, geometry(GeoJSON, 경위도)}]."""
    from shapely.geometry import mapping, shape
    w, s = cx * CELL, cy * CELL
    box = f"BOX({w:.4f},{s:.4f},{w + CELL:.4f},{s + CELL:.4f})"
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


def _cell(cx: int, cy: int, get) -> list[dict]:
    p = _cache_dir() / f"{cx}_{cy}.json"
    if p.exists() and time.time() - p.stat().st_mtime < CACHE_DAYS * 86400:
        try:
            return json.loads(p.read_text("utf-8"))
        except Exception:
            pass
    feats = _fetch_cell(cx, cy, get)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".part")
        tmp.write_text(json.dumps(feats, ensure_ascii=False), "utf-8")
        os.replace(tmp, p)
    except OSError:
        pass
    return feats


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
