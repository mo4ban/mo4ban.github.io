"""산림청 산림공간정보서비스(map.forest.go.kr) 지도 그림을 필지정보통합조회 지도에 겹쳐 보이기.

산림기능구분도·나무지도의 값(기능·수종 등)은 fgis_info(산림청 화면의 정보조회)로 정확히 읽는다.
여기서는 그림 타일(tileImage.png)만 받아서 웹 지도 칸에 맞춰 잘라 준다 (색으로 값을 짐작하지 않음).
"""
from __future__ import annotations

import io
import json
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = "https://map.forest.go.kr/gis1/iserver/services/map-fdms/rest/maps"
BASE = ROOT + "/TB_FGDI_CNMP"   # 산림기능구분도
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) forest-suite"
HEAD = {"User-Agent": UA, "Referer": "https://map.forest.go.kr/forest/"}
LABEL = "산림청 지도"
BACKOFF = 60       # 연결이 안 되면 1분 동안은 다시 묻지 않는다 (지도 칸마다 기다리지 않게)
TILE = 256
MERC0 = 40075016.68 / 256  # 웹 메르카토르 0단계 1화소 크기(m) — 산림청 지도 화면과 같은 값 (scale 이 똑같아야 저장된 타일을 씀)
WORLD = 20037508.342789244
OVERLAY_MIN_Z = 11
# 나무지도(대축척 임상도) 지도 이름 — 지도 목록(maps.json)에서 찾고, 목록이 막혀 있으면 아래 이름들을 차례로 시험
STAND_RE = re.compile(r"IM5000|FS_?IM|FRTP|STAND|임상|나무", re.I)
# 산림청 화면이 나무지도를 켤 때 부르는 지도 = TB_FGDI_IM5000 (2026-12-07 PC 화면 Network 로 확인). 비슷한 이름 TB_FGIS_C5_IM5000 은 빈 그림
STAND_MAP = "TB_FGDI_IM5000"
# 나무지도는 산림기능(map-fdms)과 다른 서비스에 있음: 화면이 부르는 주소 그대로
STAND_BASE = "https://map.forest.go.kr/gis1/iserver/services/map-TB_FGDI_IM5000/rest/maps/TB_FGDI_IM5000"
STAND_GUESS = ("TB_FGDI_FS_IM5000", "TB_FGDI_FS_IM5000_A", "FS_IM5000")
_state: dict = {}
_lock = threading.Lock()


class FgisError(RuntimeError):
    pass


def _http(url: str, timeout: float = 20, fetch=None) -> bytes:
    if fetch:
        return fetch(url)
    req = urllib.request.Request(url, headers=HEAD)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise FgisError(f"산림청 지도 서버 응답 {e.code}: {e.read()[:120].decode('utf-8', 'replace')}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise FgisError(f"산림청 지도 서버에 연결하지 못했습니다: {getattr(e, 'reason', e)}") from e


def _json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except Exception as e:
        raise FgisError("산림청 지도 서버가 알 수 없는 답을 했습니다: " + raw[:200].decode("utf-8", "replace")) from e


def bounds(base: str = BASE, fetch=None) -> tuple[float, float]:
    """산림청 지도의 타일 원점(범위 왼쪽 위, EPSG:3857) — 한 번 알아내면 기억."""
    b = _state.setdefault("bounds", {})
    if base not in b:
        prj = "?" + urllib.parse.urlencode({"prjCoordSys": json.dumps({"epsgCode": 3857})})  # 범위를 웹 지도 좌표로 받기
        m = _json(_http(base + ".json" + prj, fetch=fetch))
        bd = m.get("bounds") if isinstance(m, dict) and isinstance(m.get("bounds"), dict) else None
        if not bd:
            lay = _json(_http(base + "/layers.json" + prj, fetch=fetch))
            if isinstance(lay, list) and lay and isinstance(lay[0].get("bounds"), dict):
                bd = lay[0]["bounds"]
        if not bd or "left" not in bd:
            raise FgisError("산림청 지도 범위(bounds)를 알 수 없습니다.")
        b[base] = (float(bd["left"]), float(bd["top"]))
    return b[base]


def stand_base(fetch=None) -> str:
    """나무지도 지도 주소 — 지도 목록에서 이름으로 찾는다."""
    if "stand_base" in _state:
        return _state["stand_base"]
    names: list[str] = []
    try:
        lst = _json(_http(ROOT + ".json", fetch=fetch))
        names = [str(m.get("name") or "") for m in lst if isinstance(m, dict)] if isinstance(lst, list) else []
    except FgisError:
        pass
    _state["map_names"] = names
    cands = [STAND_MAP] + [n for n in names if STAND_RE.search(n) and n != STAND_MAP] + [n for n in STAND_GUESS if n not in names]
    bases = [STAND_BASE] + [ROOT + "/" + urllib.parse.quote(n) for n in cands]
    for base in bases:
        try:
            bounds(base, fetch)
        except FgisError:
            continue
        _state["stand_base"] = base
        return base
    raise FgisError("산림청 나무지도 지도 이름을 찾지 못했습니다." + (" 지도 목록: " + ", ".join(names[:20]) if names else " (지도 목록이 막혀 있음)"))


# ---------- 타일 ----------
def _tile_url(x: int, y: int, z: int, epsg: int, base: str = BASE) -> str:
    res = MERC0 / 2 ** z
    q = {"transparent": "true", "cacheEnabled": "true", "width": TILE, "height": TILE, "x": x, "y": y,
         "scale": repr(0.0254 / (96 * res)), "redirect": "false", "prjCoordSys": json.dumps({"epsgCode": epsg}),
         "overlapDisplayed": "false"}
    return base + "/tileImage.png?" + urllib.parse.urlencode(q)


def _tile(x: int, y: int, z: int, epsg: int, fetch=None, base: str = BASE):
    from PIL import Image
    key = (base, x, y, z)
    cache = _state.setdefault("tiles", {})
    if key not in cache:
        raw = _http(_tile_url(x, y, z, epsg, base), fetch=fetch)
        try:
            cache[key] = Image.open(io.BytesIO(raw)).convert("RGBA")
        except Exception as e:
            raise FgisError("산림청 지도 그림을 읽지 못했습니다: " + raw[:120].decode("utf-8", "replace")) from e
        if len(cache) > 256:
            cache.pop(next(iter(cache)))
    return cache[key]


# ---------- 지도에 겹쳐 보기 (필지정보통합조회 '산림기능'·'나무지도' 버튼) ----------
# 산림청 지도 타일은 원점이 지도 범위 왼쪽 위라 웹 지도 타일 칸과 어긋난다 → 걸치는 산림청 타일(최대 2×2)을 붙여 잘라 준다
def _empty() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGBA", (TILE, TILE)).save(buf, "PNG")
    return buf.getvalue()


def overlay_tile(kind: str, z: int, x: int, y: int, fetch=None, strict: bool = False) -> bytes:
    """웹 지도 타일(z/x/y, EPSG:3857) 자리의 산림청 지도 그림 PNG (투명 배경). 안 되면 빈 그림 (strict 면 오류)."""
    try:
        return overlay_tile_ex(kind, z, x, y, fetch, strict)[0]
    except FgisError:
        if strict or kind not in ("fn", "stand"):
            raise
        return _empty()


def _tile_retry(tx: int, ty: int, z: int, fetch, base: str):
    try:
        return _tile(tx, ty, z, 3857, fetch, base)
    except FgisError:
        return _tile(tx, ty, z, 3857, fetch, base)  # 산림청 서버가 바쁠 때 한 번 더


def overlay_tile_ex(kind: str, z: int, x: int, y: int, fetch=None, strict: bool = False) -> tuple[bytes, bool]:
    """(PNG, 다 받았는지). 일부만 받았으면 False → 화면이 보관하지 않고 다음에 다시 받게 (빈 칸이 계속 남지 않게)."""
    from concurrent.futures import ThreadPoolExecutor

    from PIL import Image
    if kind not in ("fn", "stand"):
        raise FgisError("모르는 지도입니다: " + kind)
    if z < OVERLAY_MIN_Z:
        return _empty(), True
    if fetch is None and not strict and time.time() < _state.get("fail_until", 0):
        raise FgisError("산림청 지도 서버에 연결하지 못해 잠시 쉽니다")
    try:
        base = BASE if kind == "fn" else stand_base(fetch)
        left, top = bounds(base, fetch)
    except FgisError:
        if fetch is None and not strict:
            _state["fail_until"] = time.time() + BACKOFF
        raise
    res = MERC0 / 2 ** z
    ts = TILE * res
    x0, y1 = -WORLD + x * ts, WORLD - y * ts   # 웹 타일 왼쪽 위 (지도 좌표)
    fx, fy = (x0 - left) / ts, (top - y1) / ts  # 산림청 타일 번호 (소수)
    tx0, ty0 = math.floor(fx), math.floor(fy)
    ox, oy = round((fx - tx0) * TILE), round((fy - ty0) * TILE)
    if ox == TILE:
        tx0, ox = tx0 + 1, 0
    if oy == TILE:
        ty0, oy = ty0 + 1, 0
    need = [(i, j) for i in (0, 1) for j in (0, 1) if not ((i and ox == 0) or (j and oy == 0))]
    big = Image.new("RGBA", (TILE * 2, TILE * 2))
    err = None
    with ThreadPoolExecutor(max_workers=len(need)) as ex:  # 걸친 산림청 타일을 한꺼번에
        futs = {ij: ex.submit(_tile_retry, tx0 + ij[0], ty0 + ij[1], z, fetch, base) for ij in need}
    for (i, j), f in futs.items():
        try:
            big.paste(f.result(), (i * TILE, j * TILE))
        except FgisError as e:
            err = e
    if err and strict:
        raise err
    buf = io.BytesIO()
    big.crop((ox, oy, ox + TILE, oy + TILE)).save(buf, "PNG")
    return buf.getvalue(), err is None


# ---------- 범례 ----------
# 산림기능구분도: 산림청 지도 화면 범례 (범례 파일이 막혀 있어 화면에서 옮김, 2024-03-27 갱신)
FN_LEGEND = [("수원함양", "#0040FF"), ("산지재해방지", "#FF4DC4"), ("자연환경보전", "#F22F00"),
             ("목재생산", "#5FF500"), ("산림휴양", "#FFDD00"), ("생활환경보전", "#26FFFF")]


def _icon_color(b64: str) -> str | None:
    """범례 그림(작은 네모)에서 가장 많은 색 (투명·검은 테두리 빼고)"""
    import base64

    from PIL import Image
    try:
        im = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGBA")
    except Exception:
        return None
    cnt: dict = {}
    for r, g, b, a in im.getdata():
        if a >= 128 and max(r, g, b) >= 40:
            cnt[(r, g, b)] = cnt.get((r, g, b), 0) + 1
    if not cnt:
        return None
    r, g, b = max(cnt, key=cnt.get)
    return f"#{r:02X}{g:02X}{b:02X}"


def _walk_legend(node, out: list):
    """legend.json 어디에 있든 (이름, 색)"""
    if isinstance(node, list):
        for v in node:
            _walk_legend(v, out)
        return
    if not isinstance(node, dict):
        return
    label = node.get("label") or node.get("caption") or node.get("unique")
    if isinstance(label, str) and label.strip() and isinstance(node.get("imageData"), str):
        col = _icon_color(node["imageData"])
        if col and label.strip() not in [n for n, _ in out]:
            out.append((label.strip(), col))
    for v in node.values():
        if isinstance(v, (list, dict)):
            _walk_legend(v, out)


def legend(kind: str, fetch=None) -> dict:
    """{items:[[이름, 색]], src} — 나무지도는 산림청 지도 범례 파일에서 (막혀 있으면 빈 목록)"""
    if kind == "fn":
        return {"items": [list(x) for x in FN_LEGEND], "src": "산림청 지도 화면 범례 (2024-03-27 갱신)"}
    if kind != "stand":
        raise FgisError("모르는 지도입니다: " + kind)
    if "stand_legend" in _state:
        return _state["stand_legend"]
    base = stand_base(fetch)
    out: list = []
    errs = []
    for path in ("/legend.json", "/legend.json?bbox="):
        try:
            _walk_legend(_json(_http(base + path, fetch=fetch)), out)
        except FgisError as e:
            errs.append(str(e))
        if out:
            break
    got = {"items": [list(x) for x in out], "src": "산림청 나무지도 범례" if out else "범례를 받지 못함: " + " / ".join(errs)[:200]}
    if out:
        _state["stand_legend"] = got
    return got


def test(lon: float = 127.33, lat: float = 38.16, fetch=None) -> dict:
    """설정의 '산림청 지도 연결 시험' — 어디서 막히는지 그대로 보여 준다 (철원 갈말 북쪽, 파일에 없는 곳)."""
    from PIL import Image

    from .crs import transformer
    _state.clear()
    try:
        from . import parcelinfo
        with parcelinfo._lock:
            parcelinfo._cache.clear()
    except Exception:
        pass
    rep: dict = {"ok": False, "steps": []}
    x, y = transformer(4326, 3857).transform(lon, lat)
    z = 15
    ts = TILE * MERC0 / 2 ** z
    tx, ty = int((x + WORLD) / ts), int((WORLD - y) / ts)
    for name, kind in (("산림기능 지도 그림", "fn"), ("나무지도 지도 그림", "stand")):
        try:
            png = overlay_tile(kind, z, tx, ty, fetch, strict=True)
            n = sum(1 for p in Image.open(io.BytesIO(png)).getdata() if p[3] >= 128)
            where = (_state.get("stand_base") or "").rsplit("/", 1)[-1] if kind == "stand" else "TB_FGDI_CNMP"
            rep["steps"].append(f"{name}: 받음 ({where}, 색 있는 화소 {n}개)")
        except Exception as e:
            rep["steps"].append(f"{name}: 안 됨 ({e})")
    try:
        lg = legend("stand", fetch)
        rep["steps"].append(f"나무지도 범례: {len(lg['items'])}개" if lg["items"] else "나무지도 범례: " + lg["src"])
    except Exception as e:
        rep["steps"].append(f"나무지도 범례: 안 됨 ({e})")
    if fetch is None:  # 산림청 화면의 정보조회(features.do) — 필지 팝업의 산림기능·나무지도 값
        from . import fgis_info
        fx, fy = transformer(4326, fgis_info.EPSG).transform(lon, lat)
        for name, theme in (("산림기능", fgis_info.FUNCTION), ("나무지도", fgis_info.STAND)):
            try:
                got = fgis_info.ask(theme, fx, fy)
                a = got[0][0] if got else {}
                if theme == fgis_info.FUNCTION:
                    txt = fgis_info.PF.get(str(a.get("pf") or "").zfill(2), "") or json.dumps(a, ensure_ascii=False)[:120]
                else:
                    txt = " · ".join(v for v in fgis_info.stand_text(a).values() if v)
                rep["steps"].append(f"정보조회 {name}: " + (txt or "그 자리에 도형 없음 (숲이 아니거나 조사 안 된 곳)"))
                rep["ok"] = True
            except Exception as e:
                rep["steps"].append(f"정보조회 {name}: 안 됨 ({e})")
    return rep
