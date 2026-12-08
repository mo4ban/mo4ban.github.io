"""지도 타일 중계: 브이월드(일반·위성·지적)와 구글 위성(Map Tiles API).

화면(지도)은 이 PC 의 내부 서버에 타일을 달라고 하고, 내부 서버가 키를 붙여 받아 온다.
- 키가 화면 코드에 드러나지 않는다.
- 브이월드 키에 등록한 도메인을 Referer/ domain 으로 붙여 준다.
- 브이월드 타일은 PC 에 30일 보관해 같은 곳을 다시 볼 때 빠르다. (구글 타일은 약관상 응답의 캐시 기간만 브라우저가 보관)
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from .paths import CONF

CACHE = CONF / "tiles"
CACHE_DAYS = 30
GOOGLE_KEYFILE = CONF / "google.key"
VW_LAYERS = {"Base": "png", "Satellite": "jpeg", "Hybrid": "png", "gray": "png", "midnight": "png"}
UA = "forest-suite/1.0"


class TileError(RuntimeError):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


_LOCAL = threading.local()


def _keepalive(url: str, headers: dict, data: bytes | None, timeout: float) -> tuple[bytes, str, dict] | None:
    """같은 지도 서버에 연결을 계속 열어 두고 다시 쓴다 (타일마다 새로 연결·암호화 협상을 하면 느림).
    프록시를 쓰는 PC 면 None → 보통 방식."""
    if any(os.environ.get(k) for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")):
        return None
    import http.client
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https":
        return None
    pool = getattr(_LOCAL, "pool", None)
    if pool is None:
        pool = _LOCAL.pool = {}
    path = u.path + ("?" + u.query if u.query else "")
    for attempt in (0, 1):
        conn = pool.get(u.netloc)
        if conn is None:
            conn = pool[u.netloc] = http.client.HTTPSConnection(u.netloc, timeout=timeout)
        try:
            conn.request("POST" if data else "GET", path, body=data, headers={"User-Agent": UA, **headers})
            r = conn.getresponse()
            body = r.read()
        except (http.client.HTTPException, OSError):
            conn.close()
            pool.pop(u.netloc, None)
            if attempt:
                raise TileError(502, "지도 서버에 연결하지 못했습니다")
            continue  # 서버가 쉬던 연결을 끊었으면 한 번 새로 연결
        if r.status >= 400:
            raise TileError(r.status, f"지도 서버 응답 {r.status}: {body[:300].decode('utf-8', 'replace')}")
        if 300 <= r.status < 400:
            return None  # 다른 주소로 보내면 보통 방식으로 따라감
        return body, r.headers.get("Content-Type", ""), dict(r.headers)
    return None


def _fetch(url: str, headers: dict | None = None, data: bytes | None = None, timeout: float = 20) -> tuple[bytes, str, dict]:
    got = _keepalive(url, headers or {}, data, timeout)
    if got is not None:
        return got
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})}, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", ""), dict(r.headers)
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode("utf-8", "replace")
        raise TileError(e.code, f"지도 서버 응답 {e.code}: {body}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise TileError(502, f"지도 서버에 연결하지 못했습니다: {getattr(e, 'reason', e)}")


def _cached(path: Path, make) -> bytes:
    if path.exists() and time.time() - path.stat().st_mtime < CACHE_DAYS * 86400:
        return path.read_bytes()
    data = make()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError:
        pass
    return data


def _vw_key() -> tuple[str, str]:
    from .vworld import load_key
    key, domain = load_key()
    if not key:
        raise TileError(400, "브이월드 키가 없습니다. 설정에서 넣어 주세요.")
    return key, domain or "http://localhost"


def _image_or_error(data: bytes, ctype: str) -> bytes:
    # 브이월드는 키·도메인 오류를 그림 대신 XML/JSON 글로 돌려준다
    if not ctype.startswith("image/") and not data[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1", b"\xff\xd8\xff\xdb"):
        raise TileError(502, "브이월드 오류: " + data[:200].decode("utf-8", "replace"))
    return data


# ---------- 브이월드 배경지도 (WMTS) ----------
def vworld_tile(layer: str, z: int, y: int, x: int) -> tuple[bytes, str]:
    if layer not in VW_LAYERS:
        raise TileError(404, "없는 지도 종류입니다.")
    ext = VW_LAYERS[layer]
    key, domain = _vw_key()

    def make():
        url = f"https://api.vworld.kr/req/wmts/1.0.0/{key}/{layer}/{z}/{y}/{x}.{ext}"
        data, ctype, _ = _fetch(url, {"Referer": domain})
        return _image_or_error(data, ctype)
    return _cached(vworld_path(layer, z, y, x), make), f"image/{ext}"


def vworld_path(layer: str, z: int, y: int, x: int) -> Path:
    return CACHE / "vworld" / layer / str(z) / str(x) / f"{y}.{VW_LAYERS.get(layer, 'png')}"


def cadastral_path(z: int, x: int, y: int, labels: bool) -> Path:
    return CACHE / "cadastral3" / ("lbl" if labels else "line") / str(z) / str(x) / f"{y}.png"


def saved(path: Path) -> bytes | None:
    """PC 에 보관된 지도 그림 (기한 안). 없으면 None"""
    try:
        if path.exists() and time.time() - path.stat().st_mtime < CACHE_DAYS * 86400:
            return path.read_bytes()
    except OSError:
        pass
    return None


# ---------- 브이월드 연속지적도 (WMS) ----------
def _bbox3857(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    n = 2 ** z
    R = 6378137.0
    size = 2 * math.pi * R / n
    minx = -math.pi * R + x * size
    maxy = math.pi * R - y * size
    return minx, maxy - size, minx + size, maxy


def _strip_fill(png: bytes) -> bytes:
    """브이월드 지적도는 필지마다 반투명 바탕색을 칠해 위성사진이 뿌옇게 된다.
    그림에서 가장 넓게 칠해진 색(바탕)을 투명하게 하고, 경계선과 지번 글자만 남긴다."""
    try:
        import io

        import numpy as np
        from PIL import Image
        im = Image.open(io.BytesIO(png)).convert("RGBA")
        a = np.asarray(im).copy()
        px = a.reshape(-1, 4)
        alpha = px[:, 3]
        # 색 하나를 32비트 정수 하나로 묶어 세면 4칸 줄 비교(np.unique axis=0)보다 수십 배 빠르다
        packed = a.view(np.uint32).reshape(-1)
        vis = packed[alpha > 0]
        if not len(vis):
            return png
        cols, cnt = np.unique(vis, return_counts=True)
        kill = alpha < 200  # 반투명 바탕(지목마다 색이 다를 수 있음). 선·글자는 불투명이라 남는다
        if cnt.max() >= len(packed) * 0.15:  # 가장 넓게 칠한 색(바탕) ±12 도 지운다
            fill = np.frombuffer(cols[cnt.argmax()].tobytes(), dtype=np.uint8).astype(np.int16)
            kill |= (np.abs(px.astype(np.int16) - fill) <= 12).all(axis=1) & (alpha > 0)
        px[kill] = 0
        im = Image.fromarray(a, "RGBA")
        b = io.BytesIO()
        im.save(b, "PNG", compress_level=3)
        return b.getvalue()
    except Exception:
        return png


def cadastral_tile(z: int, x: int, y: int, labels: bool) -> tuple[bytes, str]:
    """지적 경계선(labels=False) 또는 경계선+지번(labels=True). 512px 로 받아 화면에서 또렷하게."""
    key, domain = _vw_key()
    styles = "lp_pa_cbnd_bubun,lp_pa_cbnd_bonbun" if labels else "lp_pa_cbnd_bubun_line,lp_pa_cbnd_bonbun_line"

    def make():
        q = urllib.parse.urlencode({
            "SERVICE": "WMS", "REQUEST": "GetMap", "VERSION": "1.3.0",
            "LAYERS": "lp_pa_cbnd_bubun,lp_pa_cbnd_bonbun", "STYLES": styles,
            "CRS": "EPSG:900913", "BBOX": ",".join(f"{v:.3f}" for v in _bbox3857(z, x, y)),
            "WIDTH": 512, "HEIGHT": 512, "FORMAT": "image/png", "TRANSPARENT": "true",
            "EXCEPTIONS": "text/xml", "key": key, "domain": domain})
        data, ctype, _ = _fetch("https://api.vworld.kr/req/wms?" + q, {"Referer": domain})
        return _strip_fill(_image_or_error(data, ctype))
    return _cached(cadastral_path(z, x, y, labels), make), "image/png"


# ---------- 구글 위성 (Google Maps Platform · Map Tiles API, 2D 타일) ----------
_G = {"session": None, "expiry": 0.0, "lock": threading.Lock()}


def load_google_key() -> str | None:
    k = os.environ.get("GOOGLE_MAPS_KEY")
    if k:
        return k.strip()
    try:
        t = GOOGLE_KEYFILE.read_text(encoding="utf-8").split()
        return t[0] if t else None
    except OSError:
        return None


def save_google_key(key: str) -> None:
    GOOGLE_KEYFILE.parent.mkdir(parents=True, exist_ok=True)
    GOOGLE_KEYFILE.write_text(key.strip() + "\n", encoding="utf-8")
    try:
        os.chmod(GOOGLE_KEYFILE, 0o600)
    except OSError:
        pass
    _G["session"] = None


def _google_session(key: str) -> str:
    with _G["lock"]:
        if _G["session"] and time.time() < _G["expiry"] - 3600:
            return _G["session"]
        body = json.dumps({"mapType": "satellite", "language": "ko-KR", "region": "KR"}).encode()
        data, _, _ = _fetch("https://tile.googleapis.com/v1/createSession?key=" + urllib.parse.quote(key),
                            {"Content-Type": "application/json"}, data=body)
        r = json.loads(data)
        _G["session"] = r["session"]
        try:
            _G["expiry"] = float(r.get("expiry", 0)) or time.time() + 86400
        except (TypeError, ValueError):
            _G["expiry"] = time.time() + 86400
        return _G["session"]


def google_tile(z: int, x: int, y: int) -> tuple[bytes, str, str]:
    key = load_google_key()
    if not key:
        raise TileError(400, "구글 지도 API 키가 없습니다. 설정에서 넣어 주세요.")
    s = _google_session(key)
    try:
        data, ctype, h = _fetch(f"https://tile.googleapis.com/v1/2dtiles/{z}/{x}/{y}?session={s}&key={urllib.parse.quote(key)}")
    except TileError as e:
        if e.status in (400, 401, 403):  # 세션이 끝났으면 한 번 새로
            _G["session"] = None
            s = _google_session(key)
            data, ctype, h = _fetch(f"https://tile.googleapis.com/v1/2dtiles/{z}/{x}/{y}?session={s}&key={urllib.parse.quote(key)}")
        else:
            raise
    return data, ctype or "image/jpeg", h.get("Cache-Control", "max-age=86400")


def google_attribution(z: int, north: float, south: float, east: float, west: float) -> str:
    """화면에 꼭 보여야 하는 구글 저작권 문구 (보이는 범위마다 다름)."""
    key = load_google_key()
    if not key:
        return ""
    s = _google_session(key)
    q = urllib.parse.urlencode({"session": s, "key": key, "zoom": z, "north": north, "south": south, "east": east, "west": west})
    data, _, _ = _fetch("https://tile.googleapis.com/tile/v1/viewport?" + q)
    return json.loads(data).get("copyright", "")


def google_test() -> str:
    key = load_google_key()
    if not key:
        return "구글 키 없음"
    _G["session"] = None
    _google_session(key)
    return "구글 위성 지도 연결 성공"


# ---------- 사용자 XYZ 배경지도 (QGIS 'XYZ Tiles' 와 같은 방식, 키 없음) ----------
BASEMAP_FILE = CONF / "basemaps.json"
DEFAULT_XYZ = [
    {"name": "구글 위성 (XYZ)", "url": "https://mt{s}.google.com/vt/lyrs=s&x={x}&y={y}&z={z}", "maxzoom": 21, "subdomains": "0123"},
    {"name": "구글 위성+지명 (XYZ)", "url": "https://mt{s}.google.com/vt/lyrs=y&x={x}&y={y}&z={z}", "maxzoom": 21, "subdomains": "0123"},
]


def load_basemaps() -> list[dict]:
    try:
        data = json.loads(BASEMAP_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else DEFAULT_XYZ
    except Exception:
        return [dict(b) for b in DEFAULT_XYZ]


def save_basemaps(items: list[dict]) -> list[dict]:
    clean = []
    for b in items:
        name, url = str(b.get("name", "")).strip(), str(b.get("url", "")).strip()
        if not name or not url:
            continue
        if not url.startswith(("http://", "https://")) or not all(k in url for k in ("{x}", "{y}", "{z}")):
            raise ValueError(f"'{name}': 주소는 http(s):// 로 시작하고 {{x}}, {{y}}, {{z}} 가 들어 있어야 합니다.")
        mz = int(b.get("maxzoom") or 19)
        clean.append({"name": name[:40], "url": url, "maxzoom": max(1, min(mz, 22)),
                      "subdomains": str(b.get("subdomains") or ("0123" if "{s}" in url else ""))})
    BASEMAP_FILE.parent.mkdir(parents=True, exist_ok=True)
    BASEMAP_FILE.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    return clean
