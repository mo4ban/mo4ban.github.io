"""필지정보통합조회 지도의 지번 글자 — 필지마다 한 번만, 화면이 크게 그림.

브이월드 지적도 그림(WMS)에 박힌 지번은 그림 칸마다 다시 찍혀(큰 필지는 여러 번) 확대할수록 작아 보였다.
→ 지적도 그림은 선만 받고, 지번은 연속지적도 자료(LP_PA_CBND_BUBUN)에서 필지마다 '글자 놓을 점'
  (필지 안에서 가장 넓은 곳, polylabel) 하나를 구해 보낸다. 점이 든 칸 하나에만 넣어 겹쳐 나오지 않는다.
칸은 16단계 칸(약 600m) 하나씩, PC 에 보관(지적은 잘 안 바뀜, 30일).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from .tiles import CACHE

LZ = 16
KEEP_DAYS = 30


def path(x: int, y: int) -> Path:
    return CACHE / "jibun1" / str(LZ) / str(x) / f"{y}.json"


def saved(x: int, y: int) -> bytes | None:
    p = path(x, y)
    try:
        if p.exists() and time.time() - p.stat().st_mtime < KEEP_DAYS * 86400:
            return p.read_bytes()
    except OSError:
        pass
    return None


def tile_bounds(x: int, y: int, z: int = LZ) -> tuple[float, float, float, float]:
    n = 2 ** z
    lon0, lon1 = x / n * 360 - 180, (x + 1) / n * 360 - 180
    lat = lambda t: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * t / n))))
    return lon0, lat(y + 1), lon1, lat(y)


def short_jibun(raw: str) -> str:
    """'산1-1 임' → '산1-1임' (지적도처럼 지번 뒤에 지목 한 글자)"""
    return (raw or "").replace(" ", "")


def label_items(features: list[dict], bounds) -> list[list]:
    """[위도, 경도, 지번, 글자 놓을 자리 반지름(m)] — 점이 이 칸 안에 든 필지만"""
    from shapely.geometry import shape
    from shapely.ops import polylabel
    w, s, e, n = bounds
    out, seen = [], set()
    for f in features:
        props = f.get("properties") or {}
        pnu = props.get("pnu") or f.get("id")
        if pnu in seen or not f.get("geometry"):
            continue
        seen.add(pnu)
        try:
            g = shape(f["geometry"])
            if g.is_empty:
                continue
            poly = max(getattr(g, "geoms", [g]), key=lambda p: p.area)
            if not poly.is_valid:
                poly = poly.buffer(0)
                poly = max(getattr(poly, "geoms", [poly]), key=lambda p: p.area)
            # 경도 1도가 위도 1도보다 짧으니 미터 비율로 펴서 구함
            k = math.cos(math.radians(poly.centroid.y))
            from shapely.affinity import scale
            flat = scale(poly, xfact=k, yfact=1.0, origin=(0, 0))
            pt = polylabel(flat, tolerance=2e-6)
            r = flat.exterior.distance(pt) if not flat.interiors else min([flat.exterior.distance(pt)] + [i.distance(pt) for i in flat.interiors])
            lon, lat = pt.x / k, pt.y
        except Exception:
            continue
        if not (w <= lon < e and s <= lat < n):
            continue
        out.append([round(lat, 7), round(lon, 7), short_jibun(props.get("jibun", "")), round(r * 111320, 1)])
    return out


def fetch(x: int, y: int, get=None) -> bytes:
    """칸 하나의 지번 글자 자리 (JSON). get: 시험용 (params → _get 결과)"""
    from . import vworld
    b = tile_bounds(x, y)
    if get is None:
        key, domain = vworld.load_key()
        if not key:
            raise vworld.VWorldError("브이월드 API 키가 없습니다.")
        get = lambda p: vworld._get(dict(p, key=key, domain=domain))
    feats, page = [], 1
    while True:
        res = get({"service": "data", "version": "2.0", "request": "GetFeature", "format": "json", "errorformat": "json",
                   "size": 1000, "page": page, "data": vworld.LAYER, "geomFilter": "BOX({},{},{},{})".format(*b),
                   "geometry": "true", "attribute": "true", "crs": "EPSG:4326"})
        feats += res["features"]
        if page >= res["total_pages"] or page >= 20:
            break
        page += 1
    data = json.dumps({"z": LZ, "items": label_items(feats, b)}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    p = path(x, y)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)
    except OSError:
        pass
    return data
