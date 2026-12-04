"""등고선: 공개 표고 타일(AWS Terrain Tiles, Terrarium PNG, 키 없음)을 받아 PC 에서 등고선을 그린다.

- 한국은 원자료가 약 30m 격자(SRTM 등)라 참고용. 5m 보다 촘촘한 간격은 의미가 없다.
- 지도: 보이는 범위의 등고선을 GeoJSON 으로 (간격은 지도 확대 단계에 따라).
- DXF: 범위(선택 필지 + 반경) 안의 등고선을 TM 좌표로 잘라 '등고선'·'계곡선' 레이어에 넣는다 (선마다 표고 = 높이값).
"""
from __future__ import annotations

import io
import math

import numpy as np

from .tiles import CACHE, TileError, _cached, _fetch

URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
MAX_ZOOM = 14          # 원자료가 30m 라 그 이상은 늘린 그림
MAX_TILES = 64
INTERVALS = (5, 10, 20, 50)


class ContourError(RuntimeError):
    pass


def _tile_xy(lon: float, lat: float, z: int) -> tuple[float, float]:
    n = 2 ** z
    lat = max(min(lat, 85.0), -85.0)
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def _lon(x, z):
    return np.asarray(x) / 2 ** z * 360 - 180


def _lat(y, z):
    return np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * np.asarray(y) / 2 ** z))))


def _get_tile(z: int, x: int, y: int) -> bytes:
    path = CACHE / "dem" / str(z) / str(x) / f"{y}.png"
    return _cached(path, lambda: _fetch(URL.format(z=z, x=x, y=y), timeout=20)[0])


def _decode(png: bytes) -> np.ndarray:
    from PIL import Image
    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"), dtype=np.float64)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


def dem(bounds: tuple[float, float, float, float], z: int = MAX_ZOOM, get_tile=None):
    """(경도 1차원, 위도 1차원, 표고 2차원[m]) — bounds = (서, 남, 동, 북) 경위도. 화소 가운데 좌표."""
    get_tile = get_tile or _get_tile
    w, s, e, n = bounds
    x0, y0 = _tile_xy(w, n, z)
    x1, y1 = _tile_xy(e, s, z)
    tx = range(int(x0), int(x1) + 1)
    ty = range(int(y0), int(y1) + 1)
    if len(tx) * len(ty) > MAX_TILES:
        raise ContourError("등고선 범위가 너무 넓습니다. 지도를 더 확대하거나 반경을 줄여 주세요.")
    rows = []
    size = None
    for y in ty:
        row = []
        for x in tx:
            try:
                t = _decode(get_tile(z, x, y))
            except TileError as er:
                raise ContourError(f"표고 자료를 받지 못했습니다: {er}") from er
            size = t.shape[0]
            row.append(t)
        rows.append(np.hstack(row))
    h = np.vstack(rows)
    px = (np.arange(h.shape[1]) + 0.5) / size + tx[0]
    py = (np.arange(h.shape[0]) + 0.5) / size + ty[0]
    # 필요한 범위만 (+ 테두리 2화소)
    cx = (px >= x0 - 2 / size) & (px <= x1 + 2 / size)
    cy = (py >= y0 - 2 / size) & (py <= y1 + 2 / size)
    return _lon(px[cx], z), _lat(py[cy], z), h[np.ix_(cy, cx)]


def _smooth(h: np.ndarray) -> np.ndarray:
    """30m 자료를 늘린 계단 무늬를 줄이는 가벼운 흐림 (3×3 평균 두 번)."""
    for _ in range(2):
        p = np.pad(h, 1, mode="edge")
        h = sum(p[i:i + h.shape[0], j:j + h.shape[1]] for i in range(3) for j in range(3)) / 9
    return h


def lines(bounds, interval: float, z: int = MAX_ZOOM, get_tile=None) -> list[tuple[float, list[list[tuple[float, float]]]]]:
    """[(표고, [선(경위도 점들)…])] — 낮은 곳부터."""
    import contourpy
    if interval <= 0:
        return []
    lon, lat, h = dem(bounds, z, get_tile)
    if h.size < 4:
        return []
    h = _smooth(h)
    lo = math.ceil(float(h.min()) / interval) * interval
    hi = math.floor(float(h.max()) / interval) * interval
    gen = contourpy.contour_generator(lon, lat, h, line_type="Separate")
    out = []
    lv = lo
    while lv <= hi:
        segs = [[(float(x), float(y)) for x, y in seg] for seg in gen.lines(lv) if len(seg) >= 2]
        if segs:
            out.append((lv, segs))
        lv += interval
    return out


def is_index(level: float, interval: float) -> bool:
    """계곡선 (주곡선 5개마다 굵은 선)."""
    return round(level / interval) % 5 == 0


def map_interval(zoom: int) -> int:
    return 5 if zoom >= 16 else 10 if zoom >= 15 else 20 if zoom >= 14 else 50


def geojson(bounds, zoom: int, get_tile=None) -> dict:
    """지도에 그릴 등고선 (보이는 범위)."""
    if zoom < 12:
        raise ContourError("등고선은 지도를 더 확대하면 보입니다.")
    iv = map_interval(zoom)
    feats = []
    for lv, segs in lines(bounds, iv, min(MAX_ZOOM, zoom), get_tile):
        feats.append({"type": "Feature", "properties": {"elev": lv, "index": is_index(lv, iv)},
                      "geometry": {"type": "MultiLineString", "coordinates": [[list(p) for p in s] for s in segs]}})
    return {"type": "FeatureCollection", "interval": iv, "features": feats}


def tm_lines(area, epsg: int, interval: float, get_tile=None):
    """TM 좌표 범위(shapely 도형) 안의 등고선 → [(표고, LineString…)] (범위로 잘라서)."""
    from shapely.geometry import LineString, MultiLineString
    from shapely.ops import transform

    from .crs import transformer
    back = transformer(epsg, 4326)
    fwd = transformer(4326, epsg)
    g = area.buffer(30)  # 가장자리 선이 끊기지 않게 조금 넓게 받아서 자른다
    ll = transform(lambda x, y, zz=None: back.transform(x, y), g.envelope)
    out = []
    for lv, segs in lines(ll.bounds, interval, MAX_ZOOM, get_tile):
        ml = MultiLineString([[fwd.transform(x, y) for x, y in s] for s in segs])
        cut = ml.intersection(area)
        parts = [cut] if isinstance(cut, LineString) else list(getattr(cut, "geoms", []))
        parts = [p.simplify(0.3) for p in parts if isinstance(p, LineString) and p.length > 1]
        if parts:
            out.append((lv, parts))
    return out

