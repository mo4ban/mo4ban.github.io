"""브이월드 2D 데이터 API — 연속지적도(LP_PA_CBND_BUBUN) 조회.

키는 환경변수 VWORLD_KEY 또는 설정 파일에서 읽고, 화면(브라우저) 코드에는 넣지 않는다.
요청은 항상 EPSG:4326 으로 하고, 받은 필지를 도면 좌표계로 바꿔 대조한다.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.error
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


def load_key() -> tuple[str | None, str]:
    """키: 환경변수 VWORLD_KEY → 사용자 폴더 ~/.boundary_mark/vworld.key (첫 줄 키, 둘째 줄 도메인)."""
    key, domain = os.environ.get("VWORLD_KEY"), os.environ.get("VWORLD_DOMAIN", "")
    if not key:
        f = os.path.join(os.path.expanduser("~"), ".boundary_mark", "vworld.key")
        if os.path.exists(f):
            lines = [l.strip() for l in open(f, encoding="utf-8").read().splitlines()]
            key = lines[0] if lines else None
            domain = domain or (lines[1] if len(lines) > 1 else "")
    return key, domain


def _get(params: dict) -> dict:
    q = urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(f"{URL}?{q}", timeout=30) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise VWorldError(f"브이월드 서버 응답 {e.code}. 국내 인터넷에서 실행했는지, 키·도메인이 맞는지 확인하세요.") from e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise VWorldError(f"브이월드에 연결하지 못했습니다: {e}") from e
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
    k2, d2 = load_key()
    key = key or k2
    domain = domain if domain is not None else d2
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


def geocode(address: str, key: str | None = None, domain: str | None = None) -> tuple[float, float] | None:
    """주소(지번 → 도로명 순)로 위경도를 찾는다. 표제란의 '위치'를 좌표계 판정 근거로 쓰기 위함."""
    k2, d2 = load_key()
    key = key or k2
    domain = domain if domain is not None else d2
    if not key or not address:
        return None
    for typ in ("parcel", "road"):
        q = urllib.parse.urlencode({"service": "address", "request": "getcoord", "version": "2.0", "crs": "epsg:4326",
                                    "address": address, "refine": "true", "simple": "false", "format": "json",
                                    "type": typ, "key": key, "domain": domain or ""})
        try:
            with urllib.request.urlopen(f"https://api.vworld.kr/req/address?{q}", timeout=20) as r:
                data = json.load(r)
        except Exception:
            continue
        resp = data.get("response", {})
        if resp.get("status") == "OK":
            p = resp.get("result", {}).get("point", {})
            try:
                return float(p["x"]), float(p["y"])
            except (KeyError, TypeError, ValueError):
                continue
    return None


def self_test(lon: float = 127.0, lat: float = 37.5) -> str:
    """키·네트워크 점검: 한 점 주변 필지 몇 개를 받아본다."""
    key, domain = load_key()
    if not key:
        return "키 없음: 환경변수 VWORLD_KEY 또는 ~/.boundary_mark/vworld.key 에 키를 넣으세요."
    d = 0.001
    res = _get({"service": "data", "version": "2.0", "request": "GetFeature", "format": "json",
                "errorformat": "json", "size": 5, "data": LAYER,
                "geomFilter": f"BOX({lon - d},{lat - d},{lon + d},{lat + d})", "geometry": "false",
                "attribute": "true", "crs": "EPSG:4326", "key": key, "domain": domain})
    names = [f.get("properties", {}).get("addr", "") for f in res["features"]]
    return f"브이월드 연결 성공: 필지 {len(names)}개 — " + "; ".join(names[:3])
