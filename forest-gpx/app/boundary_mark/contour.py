"""등고선: 브이월드 등고선을 먼저 쓰고, 없으면 공개 표고 타일로 PC 에서 그린 '추정' 등고선.

- 브이월드: WFS 목록(GetCapabilities)에서 제목에 '등고선'이 든 레이어와 높이 칸을 찾아 쓴다 (하루 한 번 확인, PC 에 기억).
- 없거나 그 범위에 선이 없으면: AWS Terrain Tiles(Terrarium PNG, 키 없음). 한국은 약 30m 격자라 정확하지 않을 수 있다고 표시.
- 지도: 보이는 범위의 등고선을 GeoJSON 으로 (간격은 지도 확대 단계에 따라).
- DXF: 범위(선택 필지 + 반경) 안의 등고선을 TM 좌표로 잘라 '등고선'·'계곡선' 레이어에 넣는다 (선마다 표고 = 높이값).
"""
from __future__ import annotations

import datetime as dt
import io
import json
import math
import re
import urllib.parse
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from .tiles import CACHE, TileError, _cached, _fetch

URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
MAX_ZOOM = 14          # 원자료가 30m 라 그 이상은 늘린 그림
MAX_TILES = 64
DEM_PARALLEL = 8    # 표고 타일 동시에 받는 수
INTERVALS = (5, 10, 20, 50)
DEM_SOURCE = "Terrain Tiles (Mapzen·AWS 공개자료), 원자료 NASA SRTM 2000년 촬영, 약 30m 격자"
APPROX_NOTE = ("브이월드 등고선이 없는 곳이라 30m 표고자료로 계산한 추정 등고선입니다. 정확하지 않을 수 있습니다 "
               "(높이 오차 보통 5~12m, 선 위치 오차 수십 m). 출처: " + DEM_SOURCE)
FINE_NOTE = "5m 간격은 자료 오차보다 촘촘해 선 하나하나의 위치는 믿기 어렵습니다. 지형 모양만 참고하세요."
VW_WFS = "https://api.vworld.kr/req/wfs"
VW_MAX_PAGES = 10
ELEV_HINT = re.compile(r"ELEV|HEIGHT|HGT|ALT|CONT|ZVAL|Z_VAL|VAL|높이|표고|등고", re.I)
ID_HINT = re.compile(r"^(OBJECTID|FID|GID|ID|SEQ|UFID|SHAPE.*|.*_ID|.*_NO|.*_CD|.*CODE.*)$", re.I)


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
    from concurrent.futures import ThreadPoolExecutor

    def one(xy):
        try:
            return _decode(get_tile(z, xy[0], xy[1]))
        except TileError as er:
            raise ContourError(f"표고 자료를 받지 못했습니다: {er}") from er
    keys = [(x, y) for y in ty for x in tx]
    with ThreadPoolExecutor(min(DEM_PARALLEL, len(keys))) as ex:  # 처음 가 보는 곳: 표고 타일을 하나씩 받으면 몇 초 걸림
        got = dict(zip(keys, ex.map(one, keys)))
    size = got[keys[0]].shape[0]
    rows = [np.hstack([got[(x, y)] for x in tx]) for y in ty]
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
        segs = [seg.tolist() for seg in gen.lines(lv) if len(seg) >= 2]
        if segs:
            out.append((lv, segs))
        lv += interval
    return out


# ---------- 브이월드 등고선 ----------
def _vw_get(params: dict) -> bytes:
    from .tiles import _vw_key
    key, domain = _vw_key()
    q = urllib.parse.urlencode({**params, "key": key, "domain": domain})
    return _fetch(f"{VW_WFS}?{q}", headers={"Referer": domain}, timeout=30)[0]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def vw_layer(vw_get=None, cache: Path | None = None) -> dict | None:
    """브이월드 WFS 에서 등고선 레이어 {layer, field, title} 찾기. 없으면 None. 하루 한 번만 묻는다."""
    cache = cache or (CACHE.parent / "vworld_contour.json")
    today = dt.date.today().isoformat()
    try:
        c = json.loads(cache.read_text(encoding="utf-8"))
        if c.get("checked") == today:
            return c.get("found")
    except (OSError, ValueError):
        pass
    vw_get = vw_get or _vw_get
    root = ET.fromstring(vw_get({"service": "WFS", "version": "1.1.0", "request": "GetCapabilities"}))
    found = None
    for ft in root.iter():
        if _local(ft.tag) != "FeatureType":
            continue
        name = title = ""
        for ch in ft:
            if _local(ch.tag) == "Name":
                name = (ch.text or "").strip()
            elif _local(ch.tag) == "Title":
                title = (ch.text or "").strip()
        if "등고선" in title or re.search(r"contour", name + title, re.I):
            found = {"layer": name, "title": title}
            break
    if found:
        sch = ET.fromstring(vw_get({"service": "WFS", "version": "1.1.0", "request": "DescribeFeatureType", "typename": found["layer"]}))
        nums = []
        for el in sch.iter():
            if _local(el.tag) == "element" and el.get("name") and re.search(r"(double|decimal|float|int|long|short)", el.get("type", ""), re.I):
                nums.append(el.get("name"))
        pick = next((n for n in nums if ELEV_HINT.search(n) and not ID_HINT.match(n)), None) or next((n for n in nums if not ID_HINT.match(n)), None)
        found["field"] = pick
        if not pick:
            found = None
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"checked": today, "found": found}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return found


def _merc(lon, lat):
    x = lon * 20037508.34 / 180
    y = math.log(math.tan((90 + lat) * math.pi / 360)) * 6378137.0
    return x, y


def _unmerc(x, y):
    return x / 20037508.34 * 180, math.degrees(2 * math.atan(math.exp(y / 6378137.0)) - math.pi / 2)


def vw_lines(bounds, interval: float, vw_get=None, layer: dict | None = None):
    """브이월드 등고선 [(표고, [선…])]. 레이어가 없거나 범위에 선이 없으면 None."""
    vw_get = vw_get or _vw_get
    layer = layer or vw_layer(vw_get)
    if not layer:
        return None
    w, s, e, n = bounds
    x0, y0 = _merc(w, s)
    x1, y1 = _merc(e, n)
    by: dict[float, list] = {}
    got = 0
    for page in range(VW_MAX_PAGES):
        raw = vw_get({"service": "WFS", "version": "1.1.0", "request": "GetFeature", "typename": layer["layer"],
                      "bbox": f"{x0},{y0},{x1},{y1}", "srsname": "EPSG:900913", "output": "application/json",
                      "maxfeatures": 1000, "startindex": page * 1000})
        fc = json.loads(raw.decode("utf-8"))
        feats = fc.get("features") or []
        for f in feats:
            try:
                lv = float((f.get("properties") or {}).get(layer["field"]))
            except (TypeError, ValueError):
                continue
            g = f.get("geometry") or {}
            parts = [g["coordinates"]] if g.get("type") == "LineString" else g.get("coordinates", []) if g.get("type") == "MultiLineString" else []
            for part in parts:
                pts = [_unmerc(p[0], p[1]) if abs(p[0]) > 180 else (p[0], p[1]) for p in part]
                if len(pts) >= 2:
                    by.setdefault(lv, []).append(pts)
        got += len(feats)
        if len(feats) < 1000:
            break
    else:
        return None  # 너무 많음 → 범위를 줄이거나 추정 등고선
    if not got:
        return None
    return [(lv, segs) for lv, segs in sorted(by.items()) if abs(lv / interval - round(lv / interval)) < 1e-6]


_FAIL = {"until": 0.0}


def best_lines(bounds, interval: float, z: int = MAX_ZOOM, get_tile=None, vw_get=None):
    """(선들, 출처 'vworld'|'dem'). 브이월드를 먼저, 안 되면 추정."""
    v = None
    if vw_get is not None or time.time() >= _FAIL["until"]:
        try:
            v = vw_lines(bounds, interval, vw_get)
        except Exception:  # 키 없음·접속 안 됨·형식 다름 → 추정 등고선으로 (10분 동안은 다시 묻지 않음)
            _FAIL["until"] = time.time() + 600
    if v is not None:
        return v, "vworld"
    return lines(bounds, interval, z, get_tile), "dem"


def is_index(level: float, interval: float) -> bool:
    """계곡선 (주곡선 5개마다 굵은 선)."""
    return round(level / interval) % 5 == 0


def map_interval(zoom: int) -> int:
    return 5 if zoom >= 16 else 10 if zoom >= 15 else 20 if zoom >= 14 else 50


def _fit_zoom(bounds, z: int) -> int:
    """표고 타일이 MAX_TILES 를 넘지 않는 가장 큰 줌 (넓은 화면·둘레까지 받을 때). 두 단계까지만 낮춘다."""
    w, s, e, n = bounds
    floor = max(8, z - 2)
    while z > floor:
        x0, y0 = _tile_xy(w, n, z)
        x1, y1 = _tile_xy(e, s, z)
        if (int(x1) - int(x0) + 1) * (int(y1) - int(y0) + 1) <= MAX_TILES:
            break
        z -= 1
    return z


def geojson(bounds, zoom: int, get_tile=None, vw_get=None) -> dict:
    """지도에 그릴 등고선 (보이는 범위). 수치지형도 → 브이월드 → 추정 순서, 조각마다 출처를 붙인다."""
    from shapely.geometry import box
    from shapely.ops import transform

    from .crs import transformer
    if zoom < 12:
        raise ContourError("등고선은 지도를 더 확대하면 보입니다.")
    iv = map_interval(zoom)
    to = transformer(4326, 5179)
    back = transformer(5179, 4326)
    area = transform(lambda x, y, z=None: to.transform(x, y), box(*bounds).segmentize((bounds[2] - bounds[0]) / 8))
    px = 156543.0 * math.cos(math.radians((bounds[1] + bounds[3]) / 2)) / 2 ** zoom  # 화면 1화소 = 몇 m
    chunks = compose(area, 5179, iv, get_tile, vw_get, simplify=px * 1.0, use_topo=zoom >= 13, dem_zoom=_fit_zoom(bounds, min(MAX_ZOOM, zoom)))
    feats = []
    for ch in chunks:
        for lv, parts in ch["lines"]:
            coords = []
            for ln in parts:  # 한 번에 바꾸고 소수 6자리(약 0.1m)로 줄여 보내는 양을 줄인다
                xy = np.asarray(ln.coords)
                lo_, la_ = back.transform(xy[:, 0], xy[:, 1])
                coords.append(np.round(np.column_stack([lo_, la_]), 6).tolist())
            feats.append({"type": "Feature", "properties": {"elev": lv, "index": is_index(lv, iv), "src": ch["src"]},
                          "geometry": {"type": "MultiLineString", "coordinates": coords}})
    srcs = [ch["src"] for ch in chunks]
    approx = "dem" in srcs
    labels = [ch["label"] for ch in chunks]
    return {"type": "FeatureCollection", "interval": iv, "features": feats, "source": "+".join(dict.fromkeys(srcs)) or "none",
            "approx": approx, "sources": labels, "topo_only": bool(srcs) and set(srcs) == {"topo"},
            "note": (APPROX_NOTE + (" " + FINE_NOTE if iv <= 5 else "")) if approx else "",
            "attribution": "등고선: " + " / ".join(dict.fromkeys(labels))}


def compose(area, epsg: int, interval: float, get_tile=None, vw_get=None, simplify: float = 0.0, use_topo: bool = True,
            dem_zoom: int = MAX_ZOOM) -> list[dict]:
    """범위(TM, epsg) 안 등고선 조각들 [{src: topo|vworld|dem, label, lines: [(표고, [LineString…])], points: [(x, y, 표고)]}].
    넣어 둔 수치지형도를 먼저 쓰고, 그 밖의 곳만 브이월드·추정으로 채운다."""
    from . import topo
    chunks = []
    rest = area
    if use_topo:
        f = topo.find(area, epsg, interval, simplify)
        if f:
            for part in f["parts"]:
                chunks.append({"src": "topo", "label": topo.label(part), "lines": part["lines"], "points": part["points"],
                               "cover": part["cover"]})
            rest = f["rest"]
    if rest is not None and not rest.is_empty:
        lines_, src = tm_lines(rest, epsg, interval, get_tile, vw_get, dem_zoom, simplify)
        if lines_:
            chunks.append({"src": src, "label": "브이월드" if src == "vworld" else "추정(" + DEM_SOURCE + ")",
                           "lines": lines_, "points": [], "cover": rest})
    return chunks


def tm_lines(area, epsg: int, interval: float, get_tile=None, vw_get=None, dem_zoom: int = MAX_ZOOM, simplify: float = 0.0):
    """TM 좌표 범위(shapely 도형) 안의 등고선 → ([(표고, LineString…)], 출처) (범위로 잘라서)."""
    from shapely.geometry import LineString, MultiLineString
    from shapely.ops import transform

    from .crs import transformer
    back = transformer(epsg, 4326)
    fwd = transformer(4326, epsg)
    g = area.buffer(30)  # 가장자리 선이 끊기지 않게 조금 넓게 받아서 자른다
    ll = transform(lambda x, y, zz=None: back.transform(x, y), g.envelope)
    out = []
    found, src = best_lines(ll.bounds, interval, dem_zoom, get_tile, vw_get)
    for lv, segs in found:
        ml = MultiLineString([np.column_stack(fwd.transform(*np.asarray(s).T)) for s in segs])
        cut = ml.intersection(area)
        parts = [cut] if isinstance(cut, LineString) else list(getattr(cut, "geoms", []))
        tol = max(0.3, simplify)  # 지도용은 화면 1화소만큼 줄여 점 수를 크게 줄인다
        parts = [p.simplify(tol) for p in parts if isinstance(p, LineString) and p.length > max(1, tol * 2)]
        if parts:
            out.append((lv, parts))
    return out, src

