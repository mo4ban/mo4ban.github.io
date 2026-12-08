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
# 나무지도 = 산림청 화면이 부르는 TB_FGDI_IM5000 (2026-12-07 PC 화면 Network 로 확인). 산림기능(map-fdms)과 다른 서비스.
# 비슷한 이름 TB_FGIS_C5_IM5000 은 빈 그림
STAND_BASE = "https://map.forest.go.kr/gis1/iserver/services/map-TB_FGDI_IM5000/rest/maps/TB_FGDI_IM5000"
# 대축척 임상도는 북쪽 끝(철원·화천 북부 등 북위 약 38.15° 이북)에 자료가 없음 — 산림청 화면에서도 비어 있음 (2026-12-08 확인).
# 그 빈 곳은 산림청 화면의 '임상별(소축척)' 지도로 채우고 빗금을 그어 구별한다.
SMALL_BASE = "https://map.forest.go.kr/gis1/iserver/services/map-TB_FGDI_IM400/rest/maps/TB_FGDI_IM400"
EDGE = 4           # 빈 곳을 넓힐 때 작은 네모 크기(화소)
FILL_BLOCK = 16    # 대축척 그림에서 이 크기(화소) 네모가 통째로 비었을 때만 소축척으로 채움 (도로 같은 작은 틈은 그대로)
HATCH = 8          # 소축척으로 채운 곳의 빗금 간격(화소) — 256 의 약수라 이웃 칸과 빗금이 이어짐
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
    """나무지도 지도 주소 (산림청 화면이 부르는 주소 그대로) — 범위를 읽을 수 있는지 한 번 확인"""
    if "stand_base" not in _state:
        bounds(STAND_BASE, fetch)
        _state["stand_base"] = STAND_BASE
    return STAND_BASE


# ---------- 타일 ----------
def _tile_url(x: int, y: int, z: int, epsg: int, base: str = BASE) -> str:
    res = MERC0 / 2 ** z
    q = {"transparent": "true", "cacheEnabled": "true", "width": TILE, "height": TILE, "x": x, "y": y,
         "scale": repr(0.0254 / (96 * res)), "redirect": "false", "prjCoordSys": json.dumps({"epsgCode": epsg}),
         "overlapDisplayed": "false"}
    return base + "/tileImage.png?" + urllib.parse.urlencode(q)


RAW_KEEP = 3000   # 받은 산림청 타일(PNG 원본)을 메모리에 이만큼 (이웃 칸이 같은 타일을 또 씀)
BLANK_KEEP = 600  # 빈 그림을 준 산림청 타일은 10분 동안 다시 묻지 않음
UP_MAX = 6        # 산림청 지도 서버에 동시에 묻는 수 (한꺼번에 수십 개를 보내면 뒤쪽이 시간 초과로 비었음)
_up = threading.BoundedSemaphore(UP_MAX)


def _sub_url(x: int, y: int, z: int, epsg: int, base: str, fetch=None) -> str:
    """산림청 타일 주소. 번호가 음수인 칸(지도 범위 위·왼쪽 밖 — 범위 맨 위가 실제 자료보다 낮게 잡힌 북쪽 끝 지역)은
    타일로는 안 나와서 그 칸 범위를 그려 달라고 함 (image.png, 같은 256 화소)"""
    if x >= 0 and y >= 0:
        return _tile_url(x, y, z, epsg, base)
    left, top = bounds(base, fetch)
    ts = TILE * MERC0 / 2 ** z
    x0, y1 = left + x * ts, top - y * ts
    vb = {"leftBottom": {"x": x0, "y": y1 - ts}, "rightTop": {"x": x0 + ts, "y": y1}}
    q = {"viewBounds": json.dumps(vb), "width": TILE, "height": TILE, "transparent": "true", "redirect": "false",
         "prjCoordSys": json.dumps({"epsgCode": epsg})}
    return base + "/image.png?" + urllib.parse.urlencode(q)


def _get_sub(x: int, y: int, z: int, epsg: int, fetch, base: str) -> bytes:
    url = _sub_url(x, y, z, epsg, base, fetch)
    with _up:
        return _http(url, fetch=fetch)


def _tile(x: int, y: int, z: int, epsg: int, fetch=None, base: str = BASE):
    """산림청 타일 하나. 같은 타일을 여러 칸이 동시에 원하면 한 번만 받고 나눠 씀"""
    from PIL import Image
    key = (base, x, y, z)
    cache = _state.setdefault("tiles", {})
    raw = cache.get(key)
    if raw is None and time.time() - _state.get("blank", {}).get(key, 0) < BLANK_KEEP:
        return Image.new("RGBA", (TILE, TILE))
    if raw is None:
        with _lock:
            fl = _state.setdefault("inflight", {})
            ev = fl.get(key)
            mine = ev is None
            if mine:
                ev = fl[key] = threading.Event()
        if mine:
            try:
                raw = _get_sub(x, y, z, epsg, fetch, base)
                Image.open(io.BytesIO(raw)).verify()
                if _blank(raw):  # 빈 그림은 오래 기억하지 않음 (산림청이 바쁠 때 빈 그림을 주기도 함 → 다음에 다시 받게)
                    if base == STAND_BASE:  # 다만 나무지도는 잠깐(BLANK_KEEP) 기억 — 대축척 자료가 없는 북쪽에서 칸마다 또 묻지 않게
                        with _lock:
                            bl = _state.setdefault("blank", {})
                            if len(bl) > RAW_KEEP:
                                bl.clear()
                            bl[key] = time.time()
                    return Image.open(io.BytesIO(raw)).convert("RGBA")
                with _lock:
                    cache[key] = raw
                    while len(cache) > RAW_KEEP:
                        cache.pop(next(iter(cache)))
            except FgisError:
                raise
            except Exception as e:
                raise FgisError("산림청 지도 그림을 읽지 못했습니다: " + _short(raw)) from e
            finally:
                with _lock:
                    _state.get("inflight", {}).pop(key, None)
                ev.set()
        else:
            ev.wait(60)
            raw = cache.get(key)
            if raw is None:  # 먼저 받던 쪽이 실패 → 직접 한 번
                raw = _get_sub(x, y, z, epsg, fetch, base)
    try:
        return Image.open(io.BytesIO(raw)).convert("RGBA")
    except Exception as e:
        raise FgisError("산림청 지도 그림을 읽지 못했습니다: " + _short(raw)) from e


def _blank(raw: bytes) -> bool:
    from PIL import Image
    try:
        return Image.open(io.BytesIO(raw)).convert("RGBA").getextrema()[3][1] == 0
    except Exception:  # noqa: BLE001
        return False


def _short(raw) -> str:
    """오류 답에서 사람이 읽을 부분만 (HTML 이면 제목만)"""
    t = (raw or b"")[:600].decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw or "")
    m = re.search(r"<title>(.*?)</title>", t, re.I | re.S)
    if m:
        return m.group(1).strip()[:80]
    return re.sub(r"<[^>]+>", " ", t).strip()[:80]


# ---------- 다 받은 겹쳐 보기 그림은 PC 에 30일 보관 (같은 현장을 다시 보면 바로) ----------
DISK_DAYS = 30


def _disk_path(kind: str, z: int, x: int, y: int):
    from .paths import CONF
    # 산림기능은 예전 보관분(fgis_tiles2)을 그대로 씀. 나무지도만 소축척 채우기(1.8.8) 때문에 새 폴더
    return CONF / ("fgis_tiles3" if kind == "stand" else "fgis_tiles2") / kind / str(z) / str(x) / f"{y}.png"


def _disk_get(kind: str, z: int, x: int, y: int) -> bytes | None:
    try:
        p = _disk_path(kind, z, x, y)
        if p.exists() and time.time() - p.stat().st_mtime < DISK_DAYS * 86400:
            return p.read_bytes()
    except OSError:
        pass
    return None


def _disk_put(kind: str, z: int, x: int, y: int, data: bytes) -> None:
    try:
        p = _disk_path(kind, z, x, y)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)
    except OSError:
        pass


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
    if kind not in ("fn", "stand"):
        raise FgisError("모르는 지도입니다: " + kind)
    if z < OVERLAY_MIN_Z:
        return _empty(), True
    if fetch is None:
        got = _disk_get(kind, z, x, y)
        if got:
            return got, True
    if fetch is None and not strict and time.time() < _state.get("fail_until", 0):
        raise FgisError("산림청 지도 서버에 연결하지 못해 잠시 쉽니다")
    try:
        base = BASE if kind == "fn" else stand_base(fetch)
        left, top = bounds(base, fetch)
    except FgisError:
        if fetch is None and not strict:
            _state["fail_until"] = time.time() + BACKOFF
        raise
    out, err = _compose(base, left, top, z, x, y, fetch)
    if kind == "stand" and err is None:
        try:
            out = _fill_small(out, z, x, y, fetch)
        except FgisError as e:
            err = e
    if err and strict:
        raise err
    buf = io.BytesIO()
    out.save(buf, "PNG")
    # 다 받았어도 완전히 빈 그림은 PC 에 보관하지 않음 (예전에 빈 그림이 30일 동안 남아 화면 위쪽이 계속 비었음)
    if err is None and fetch is None and out.getextrema()[3][1] > 0:
        _disk_put(kind, z, x, y, buf.getvalue())
    return buf.getvalue(), err is None


def _compose(base: str, left: float, top: float, z: int, x: int, y: int, fetch):
    """웹 타일 z/x/y 자리에 걸친 산림청 타일(최대 2×2)을 붙여 잘라 줌 → (그림, 마지막 오류 또는 None)"""
    from concurrent.futures import ThreadPoolExecutor

    from PIL import Image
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
    return big.crop((ox, oy, ox + TILE, oy + TILE)), err


def _empty_blocks(im) -> list[tuple[int, int, int]]:
    """대축척 자료가 없는 곳 (왼쪽 위 x, y, 크기). 통째로 투명한 FILL_BLOCK 네모에서 시작해,
    맞닿은 작은(EDGE) 빈 네모까지 넓힘 — 자료 경계에 남던 얇은 빈 띠를 메움 (안쪽 도로 같은 작은 틈은 그대로)"""
    a = im.getchannel("A")
    e = EDGE
    n = TILE // e
    empty = [[a.crop((i * e, j * e, i * e + e, j * e + e)).getextrema()[1] == 0 for j in range(n)] for i in range(n)]
    k = FILL_BLOCK // e
    on = {(i, j) for i in range(n) for j in range(n)
          if all(empty[i // k * k + di][j // k * k + dj] for di in range(k) for dj in range(k))}
    for _ in range(FILL_BLOCK // e):
        grow = {(i + di, j + dj) for i, j in on for di in (-1, 0, 1) for dj in (-1, 0, 1)
                if 0 <= i + di < n and 0 <= j + dj < n and empty[i + di][j + dj]}
        if grow <= on:
            break
        on |= grow
    return [(i * e, j * e, e) for i, j in sorted(on)]


def _fill_small(out, z: int, x: int, y: int, fetch):
    """대축척 나무지도가 빈 네모를 소축척 임상도로 채우고 빗금 (빈 곳이 없으면 소축척은 묻지 않음)"""
    from PIL import Image, ImageChops, ImageDraw
    holes = _empty_blocks(out)
    if not holes:
        return out
    left, top = bounds(SMALL_BASE, fetch)
    small, err = _compose(SMALL_BASE, left, top, z, x, y, fetch)
    if err:
        raise err
    if small.getextrema()[3][1] == 0:   # 바다 등 소축척도 빈 곳
        return out
    hatch = Image.new("RGBA", (TILE, TILE))
    d = ImageDraw.Draw(hatch)
    for k in range(-TILE, TILE, HATCH):  # 왼쪽 아래 → 오른쪽 위 빗금 (지도 칸끼리 이어지게 칸 위치로 맞춤)
        d.line([(k, TILE), (k + TILE, 0)], fill=(255, 255, 255, 255), width=1)
    small_a = small.getchannel("A")
    mask = Image.new("L", (TILE, TILE))
    for bx, by, sz in holes:
        mask.paste(small_a.crop((bx, by, bx + sz, by + sz)), (bx, by))
    lined = Image.composite(hatch, small, ImageChops.multiply(hatch.getchannel("A"), mask))  # 채운 곳에만 빗금
    res = out.copy()
    res.paste(lined, (0, 0), mask)
    return res


STAND_ALPHA = 0.6   # 나무지도 색칠은 이만큼만 진하게 (위성 사진이 비쳐 보이게). 나무 이름 글자는 그대로 진하게


def crisp_labels(data: bytes, fill_alpha: float = STAND_ALPHA) -> bytes:
    """산림청 나무지도 그림의 나무 이름(검은 글자 + 흰 테두리, 산림청이 17단계부터 그려 줌)은 진하게 두고
    나머지 색칠만 fill_alpha 로 옅게. (예전엔 화면에서 통째로 0.6 → 위성 사진 위에서 글자가 흐려 안 읽혔음)"""
    from PIL import Image, ImageChops, ImageFilter
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    r, g, b, a = im.split()
    faded = a.point(lambda v: int(v * fill_alpha))
    hi = ImageChops.lighter(ImageChops.lighter(r, g), b)
    black = ImageChops.multiply(hi.point(lambda v: 255 if v <= 24 else 0), a.point(lambda v: 255 if v > 0 else 0))
    if black.getextrema()[1] == 0:
        im.putalpha(faded)
    else:
        lo = ImageChops.darker(ImageChops.darker(r, g), b)
        halo = ImageChops.multiply(black.filter(ImageFilter.MaxFilter(5)), lo.point(lambda v: 255 if v >= 245 else 0))
        im.putalpha(Image.composite(a, faded, ImageChops.lighter(black, halo)))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


# ---------- 범례 ----------
# 산림기능구분도: 산림청 지도 화면 범례 (범례 파일이 막혀 있어 화면에서 옮김, 2024-03-27 갱신)
FN_LEGEND = [("수원함양", "#0040FF"), ("산지재해방지", "#FF4DC4"), ("자연환경보전", "#F22F00"),
             ("목재생산", "#5FF500"), ("산림휴양", "#FFDD00"), ("생활환경보전", "#26FFFF")]

# 나무지도(대축척 임상도): 산림청 지도 화면 범례 (범례 파일을 못 받을 때 씀, 사용자 화면에서 옮김)
STAND_LEGEND = [("기타침엽수", "#815E29"), ("소나무", "#A59168"), ("잣나무", "#C69A87"), ("낙엽송", "#BF9677"),
                ("리기다소나무", "#926B2C"), ("곰솔", "#AD8701"), ("전나무", "#B06F00"), ("편백나무", "#B15B00"),
                ("삼나무", "#995100"), ("가문비나무", "#8A4212"), ("비자나무", "#C67D00"), ("은행나무", "#D6B300"),
                ("기타활엽수", "#C6EB61"), ("상수리나무", "#DEF829"), ("신갈나무", "#C1DC07"), ("굴참나무", "#95A905"),
                ("기타참나무류", "#CFF942"), ("오리나무", "#E6F300"), ("고로쇠나무", "#E6E910"), ("자작나무", "#E6D500"),
                ("박달나무", "#E6C800"), ("밤나무", "#AFE007"), ("물푸레나무", "#89AF05"), ("서어나무", "#648103"),
                ("때죽나무", "#4E6402"), ("호두나무", "#DAED9A"), ("백합나무", "#B5E633"), ("포플러", "#9EB502"),
                ("벚나무", "#83BC22"), ("느티나무", "#9BBA3D"), ("층층나무", "#76A920"), ("아까시나무", "#009537"),
                ("기타상록활엽수", "#21668B"), ("가시나무", "#B3E1AC"), ("구실잣밤나무", "#B3DE69"), ("녹나무", "#B3DC10"),
                ("굴거리나무", "#66B821"), ("황칠나무", "#66BD6C"), ("사스레피나무", "#66C2A5"), ("후박나무", "#00999B"),
                ("새덕이", "#009270"), ("침활혼효림", "#9BC029"), ("죽림", "#D9B673"), ("미립목지", "#CCCCCC"),
                ("제지", "#E4B19B"), ("관목덤불", "#ECF9C7"), ("비산림", "#FFFFC1")]

# 소축척 임상도(임상별): 산림청 지도 화면 범례 그림(legend/TB_FGDI_IM400.png)에서 옮김 (범례 파일·층 정보가 막혀 있음)
SMALL_LEGEND = [("경작지", "#DBCD00"), ("낙엽송림", "#00FF00"), ("리기다소나무", "#002A00"), ("목장", "#EBF1DF"),
                ("벌채적지", "#E3D88A"), ("소나무 인공림", "#A59169"), ("소나무림", "#A59168"), ("수체", "#BED2FF"),
                ("이립목지", "#CCCCCC"), ("잣나무림", "#F8E6C6"), ("제지", "#FFCC9F"), ("죽림", "#F8F0CA"),
                ("참나무림", "#CFF943"), ("침활혼효림", "#9BC029"), ("해당없음", "#702107"), ("활엽수 인공림", "#C6EB62"),
                ("활엽수림", "#00DA00"), ("황폐지", "#E0D47E"), ("기타", "#A69992")]
SMALL_FILL = {"items": [list(x) for x in SMALL_LEGEND], "src": "산림청 소축척 임상도 (임상별, 2017-07-18 갱신)",
              "note": "빗금 친 곳은 대축척 나무지도 자료가 없어 소축척 임상도로 채웠습니다"}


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
    if isinstance(label, str) and label.strip():
        col = None
        if isinstance(node.get("imageData"), str):   # legend.json: 작은 범례 그림
            col = _icon_color(node["imageData"])
        st = node.get("style")
        if not col and isinstance(st, dict):          # layers.json 주제도 항목: style.fillForeColor {red, green, blue}
            c = st.get("fillForeColor") or st.get("lineColor")
            if isinstance(c, dict) and all(k in c for k in ("red", "green", "blue")):
                col = f"#{int(c['red']):02X}{int(c['green']):02X}{int(c['blue']):02X}"
        if col and label.strip() not in [n for n, _ in out]:
            out.append((label.strip(), col))
    for v in node.values():
        if isinstance(v, (list, dict)):
            _walk_legend(v, out)


def legend(kind: str, fetch=None) -> dict:
    """{items:[[이름, 색]], src} — 나무지도는 산림청 지도 범례 파일에서 (막혀 있으면 화면 범례 STAND_LEGEND)"""
    if kind == "fn":
        return {"items": [list(x) for x in FN_LEGEND], "src": "산림청 지도 화면 범례 (2024-03-27 갱신)"}
    if kind != "stand":
        raise FgisError("모르는 지도입니다: " + kind)
    got = _stand_legend(fetch)
    return {**got, "fill": SMALL_FILL}


def _stand_legend(fetch=None) -> dict:
    if "stand_legend" in _state:
        return _state["stand_legend"]
    base = stand_base(fetch)
    out: list = []
    errs = []
    # 범례 파일(legend.json)이 없는 서버도 있음 → 지도 층 정보(layers.json)의 주제도 색 항목에서
    for path in ("/legend.json", "/layers.json", "/layers.json?returnVisibleOnly=false"):
        try:
            _walk_legend(_json(_http(base + path, fetch=fetch)), out)
        except FgisError as e:
            errs.append(path.split("?")[0].strip("/") + " " + _short(str(e)))
        if out:
            break
    if out:
        got = {"items": [list(x) for x in out], "src": "산림청 나무지도 범례"}
        _state["stand_legend"] = got
        return got
    # 산림청 범례 파일이 막혀 있으면 지도 화면 범례(미리 옮겨 둔 것)
    return {"items": [list(x) for x in STAND_LEGEND], "src": "산림청 지도 화면 범례", "note": ", ".join(errs)[:120]}


VIEW_TILES = 36     # 범례 고를 때 볼 지도 칸 수 (넘으면 한 단계 작은 축척으로)


def legend_in_view(kind: str, bounds: tuple[float, float, float, float], z: int, get=None) -> dict:
    """화면(경위도 bounds = 서,남,동,북) 안에 실제로 보이는 범례 항목만 — 인쇄 범례용.
    PC 에 보관된 지도 그림의 색을 세어 범례 색과 맞춤 (보관 안 된 칸은 건너뜀, 산림청에 새로 묻지 않음)"""
    from PIL import Image
    if kind not in ("fn", "stand"):
        raise FgisError("모르는 지도입니다: " + kind)
    get = get or (lambda zz, xx, yy: _disk_get(kind, zz, xx, yy))
    w, s, e, n = bounds
    z = max(OVERLAY_MIN_Z, min(18, int(z)))

    def rng(zz):
        k = 2 ** zz
        tx = lambda lon: int((lon + 180) / 360 * k)  # noqa: E731
        ty = lambda lat: int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * k)  # noqa: E731
        return range(tx(w), tx(e) + 1), range(ty(n), ty(s) + 1)
    xs, ys = rng(z)
    while len(xs) * len(ys) > VIEW_TILES and z > OVERLAY_MIN_Z:
        z -= 1
        xs, ys = rng(z)
    main = FN_LEGEND if kind == "fn" else [tuple(x) for x in legend("stand").get("items", [])] or STAND_LEGEND
    groups = [("main", main)] + ([("fill", SMALL_LEGEND)] if kind == "stand" else [])
    pal = [(g, name, tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))) for g, items in groups for name, c in items]
    count: dict = {}
    total = 0
    seen = 0
    for x in xs:
        for y in ys:
            raw = get(z, x, y)
            if not raw:
                continue
            seen += 1
            im = Image.open(io.BytesIO(raw)).convert("RGBA")
            for cnt, (r, g, b, a) in im.getcolors(65536) or []:
                if a < 200:
                    continue
                total += cnt
                best, bd = None, 40
                for key, name, (pr, pg, pb) in pal:
                    d = abs(r - pr) + abs(g - pg) + abs(b - pb)
                    if d < bd:
                        best, bd = (key, name), d
                if best:
                    count[best] = count.get(best, 0) + cnt
    least = max(30, total * 0.002)
    out = {g: [[name, c] for name, c in items if count.get((g, name), 0) >= least] for g, items in groups}
    return {"items": out["main"], "fill": out.get("fill", []), "tiles": seen, "z": z}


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
