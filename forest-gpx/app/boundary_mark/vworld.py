"""브이월드 2D 데이터 API — 연속지적도(LP_PA_CBND_BUBUN) 조회.

키는 환경변수 VWORLD_KEY 또는 설정 파일에서 읽고, 화면(브라우저) 코드에는 넣지 않는다.
요청은 항상 EPSG:4326 으로 하고, 받은 필지를 도면 좌표계로 바꿔 대조한다.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

from shapely.geometry import shape
from shapely.ops import transform as shp_transform

from .cadastral_check import Parcel
from .crs import transformer
from .extract import normalize_jibun

URL = "https://api.vworld.kr/req/data"
LAYER = "LP_PA_CBND_BUBUN"
TILE_DEG = 0.01  # 약 1km 칸으로 나눠 요청


class VWorldError(RuntimeError):
    pass


def _get(params: dict) -> dict:
    q = urllib.parse.urlencode(params)
    with urllib.request.urlopen(f"{URL}?{q}", timeout=30) as r:
        data = json.load(r)
    resp = data.get("response", {})
    st = resp.get("status")
    if st == "NOT_FOUND":
        return {"features": [], "total_pages": 0}
    if st != "OK":
        err = resp.get("error", {})
        raise VWorldError(f"브이월드 오류 {err.get('code', st)}: {err.get('text', '')}")
    fc = resp["result"]["featureCollection"]
    page = resp.get("page", {})
    return {"features": fc.get("features", []), "total_pages": int(page.get("total", 1))}


def _jibun_label(props: dict) -> tuple[str, str | None]:
    pnu = props.get("pnu", "")
    san = len(pnu) >= 11 and pnu[10] == "2"
    raw = props.get("jibun", "")
    j = normalize_jibun(("산" if san and not raw.startswith("산") else "") + raw)
    return raw, j


def fetch_parcels(bbox_xy: tuple[float, float, float, float], epsg: int, key: str | None = None,
                  domain: str | None = None) -> list[Parcel]:
    key = key or os.environ.get("VWORLD_KEY")
    domain = domain or os.environ.get("VWORLD_DOMAIN", "")
    if not key:
        raise VWorldError("브이월드 API 키가 없습니다 (VWORLD_KEY).")
    fwd = transformer(epsg)
    back = transformer(4326, epsg)
    xs = [bbox_xy[0], bbox_xy[2]]
    ys = [bbox_xy[1], bbox_xy[3]]
    corners = [fwd.transform(x, y) for x in xs for y in ys]
    lon0, lon1 = min(c[0] for c in corners), max(c[0] for c in corners)
    lat0, lat1 = min(c[1] for c in corners), max(c[1] for c in corners)
    seen: dict[str, Parcel] = {}
    lon = lon0
    while lon < lon1:
        lat = lat0
        while lat < lat1:
            box = f"BOX({lon},{lat},{min(lon + TILE_DEG, lon1)},{min(lat + TILE_DEG, lat1)})"
            page = 1
            while True:
                res = _get({"service": "data", "version": "2.0", "request": "GetFeature", "format": "json",
                            "errorformat": "json", "size": 1000, "page": page, "data": LAYER,
                            "geomFilter": box, "geometry": "true", "attribute": "true",
                            "crs": "EPSG:4326", "key": key, "domain": domain})
                for f in res["features"]:
                    props = f.get("properties", {})
                    pnu = props.get("pnu") or f.get("id")
                    if pnu in seen:
                        continue
                    g = shp_transform(lambda x, y, z=None: back.transform(x, y), shape(f["geometry"]))
                    raw, j = _jibun_label(props)
                    seen[pnu] = Parcel(raw, j, g, "브이월드", props.get("addr", ""))
                if page >= res["total_pages"]:
                    break
                page += 1
            lat += TILE_DEG
        lon += TILE_DEG
    return list(seen.values())
