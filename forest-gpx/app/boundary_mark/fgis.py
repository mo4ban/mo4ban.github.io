"""산림청 산림공간정보서비스(map.forest.go.kr) 지도에서 산림기능구분도 읽기.

브이월드 전국 파일(TB_FGDI_CNMP)에서 빠진 접경지역 등은 산림청 지도에는 나온다.
그 지도 서버(SuperMap iServer)는 도형·속성 조회(queryResults)를 막아 두어서,
지도 화면에 쓰는 그림 타일(tileImage.png)을 받아 필지 안 색깔을 범례 색과 맞춰 주기능을 알아낸다.
PC 에 넣어 둔 파일에 자료가 없을 때만 쓴다.
"""
from __future__ import annotations

import base64
import io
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

BASE = "https://map.forest.go.kr/gis1/iserver/services/map-fdms/rest/maps/TB_FGDI_CNMP"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) forest-suite"
HEAD = {"User-Agent": UA, "Referer": "https://map.forest.go.kr/forest/"}
LABEL = "산림청 지도"
BACKOFF = 600      # 연결이 안 되면 10분 동안은 다시 묻지 않는다 (필지 누를 때마다 기다리지 않게)
TILE = 256
MERC0 = 40075016.68 / 256  # 웹 메르카토르 0단계 1화소 크기(m) — 산림청 지도 화면과 같은 값 (scale 이 똑같아야 저장된 타일을 씀)
COLOR_TOL = 60     # 범례 색과 이 거리 안이면 같은 색으로 본다 (경계의 흐린 화소 걸러냄)
CAL_SAMPLES = 6    # 범례가 없을 때 기능마다 PC 구분도에서 고를 도형 수
CAL_SPOTS = 80     # 그 도형을 고를 구분도 안의 흩어진 자리 수
LEGEND_VER = 2     # 저장한 색 짝 형식 (바뀌면 다시 맞춤)
CAL_MIN = 300      # 그 도형의 가로·세로 최소 크기(m) — 가운데 점이 경계에서 충분히 떨어지게
_state: dict = {}
_lock = threading.Lock()


class FgisError(RuntimeError):
    pass


def _http(url: str, timeout: float = 10, fetch=None) -> bytes:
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


# ---------- 범례 (기능 이름 ↔ 색) ----------
def _rgb(c) -> tuple[int, int, int] | None:
    if isinstance(c, dict) and all(k in c for k in ("red", "green", "blue")):
        return int(c["red"]), int(c["green"]), int(c["blue"])
    return None


def _icon_color(b64: str) -> tuple[int, int, int] | None:
    """범례 그림(작은 네모)의 가장 많은 색 (투명·검은 테두리 빼고)."""
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGBA")
    except Exception:
        return None
    cnt: dict = {}
    for r, g, b, a in im.getdata():
        if a < 128 or max(r, g, b) < 40:
            continue
        cnt[(r, g, b)] = cnt.get((r, g, b), 0) + 1
    return max(cnt, key=cnt.get) if cnt else None


def _walk_legend(node, out: list):
    """legend.json·layers.json 어디에 있든 (이름, 색) 짝을 찾는다."""
    from .forestfn import _is_fn, norm_fn
    if isinstance(node, list):
        for x in node:
            _walk_legend(x, out)
        return
    if not isinstance(node, dict):
        return
    label = next((str(node[k]) for k in ("label", "caption", "unique", "name", "title") if isinstance(node.get(k), str) and _is_fn(node[k])), None)
    if label:
        col = None
        st = node.get("style")
        if isinstance(st, dict):
            col = _rgb(st.get("fillForeColor")) or _rgb(st.get("lineColor"))
        if col is None and isinstance(node.get("imageData"), str):
            col = _icon_color(node["imageData"])
        if col is not None and not any(n == norm_fn(label) for n, _ in out):
            out.append((norm_fn(label), col))
    for v in node.values():
        if isinstance(v, (list, dict)):
            _walk_legend(v, out)


def info(fetch=None) -> dict:
    """{epsg, left, top, legend[(이름, 색)], notes} — 한 번 알아내면 기억."""
    with _lock:
        if "info" in _state:
            return _state["info"]
    m = _json(_http(BASE + ".json", fetch=fetch))
    m = m if isinstance(m, dict) else {}
    epsg = int((m.get("prjCoordSys") or {}).get("epsgCode") or 0) or 3857
    bounds = m.get("bounds") if isinstance(m.get("bounds"), dict) else None
    notes = []
    layers = None
    try:
        layers = _json(_http(BASE + "/layers.json", fetch=fetch))
        if bounds is None and isinstance(layers, list) and layers and isinstance(layers[0].get("bounds"), dict):
            bounds = layers[0]["bounds"]
    except FgisError as e:
        notes.append("레이어 목록: " + str(e))
    if not bounds:
        raise FgisError("산림청 지도 범위(bounds)를 알 수 없습니다.")
    legend: list = []
    for path in ("/legend.json", "/legend.json?bbox=", ""):
        if legend:
            break
        try:
            if path == "":
                _walk_legend(layers, legend)
            else:
                _walk_legend(_json(_http(BASE + path, fetch=fetch)), legend)
        except FgisError as e:
            notes.append(f"범례{path}: {e}")
    if not legend:  # 산림청이 범례를 막아 둠 → 저장해 둔 색 짝, 없으면 PC 산림기능구분도로 색 맞추기
        legend = _saved_legend(epsg)
        if legend:
            notes.append("범례: 전에 맞춰 둔 색 사용")
        else:
            try:
                rep: list = []
                legend = _calibrate(epsg, bounds, fetch, rep)
                _save_legend(epsg, legend)
                notes.append(f"범례: PC 산림기능구분도와 색을 맞춤 ({len(legend)}개) [색별 표: " + " · ".join(rep) + "]")
            except FgisError as e:
                notes.append("범례 색 맞추기: " + str(e))
    got = {"epsg": epsg, "left": float(bounds["left"]), "top": float(bounds["top"]), "legend": legend, "notes": notes}
    with _lock:
        _state["info"] = got
    return got


# ---------- 범례가 없을 때: PC 구분도로 색 맞추기 ----------
def _legend_path() -> Path:
    return Path(os.environ.get("FGIS_LEGEND", CONF / "fgis_legend.json"))


def _saved_legend(epsg: int) -> list:
    try:
        d = json.loads(_legend_path().read_text("utf-8"))
        if int(d.get("epsg", 0)) == epsg and d.get("v") == LEGEND_VER:
            return [(str(n), tuple(int(v) for v in c)) for n, c in d["legend"]]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return []


def _save_legend(epsg: int, legend: list) -> None:
    try:
        p = _legend_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"v": LEGEND_VER, "epsg": epsg, "legend": [[n, list(c)] for n, c in legend],
                                 "made": time.strftime("%Y-%m-%d %H:%M")}, ensure_ascii=False), "utf-8")
    except OSError:
        pass


def _samples(con, lock, unit: float, names) -> dict:
    """구분도 전체에 고르게 흩어진 큰 도형을 기능별로 CAL_SAMPLES 개까지 (앞쪽 한 지역에 몰리지 않게 여러 곳에서 조금씩)."""
    import random
    with lock:
        top = con.execute("SELECT MAX(id) FROM feat").fetchone()[0] or 0
    rnd = random.Random(7)
    starts = sorted({rnd.randint(1, max(top, 1)) for _ in range(CAL_SPOTS)})
    out: dict = {n: [] for n in names}
    for st in starts:
        with lock:
            rows = con.execute("SELECT f.main, f.wkb FROM feat f JOIN idx i ON i.id = f.id WHERE f.id >= ? "
                               "AND i.maxx - i.minx > ? AND i.maxy - i.miny > ? ORDER BY f.id LIMIT 30",
                               (st, CAL_MIN * unit, CAL_MIN * unit)).fetchall()
        for main, blob in rows:
            if main in out and len(out[main]) < CAL_SAMPLES:
                out[main].append(blob)
                break  # 한 곳에서는 하나만 → 여러 지역에서 고르게
        if all(len(v) >= CAL_SAMPLES for v in out.values()):
            break
    for n in names:  # 드문 기능은 따로 더 찾기
        if len(out[n]) < 3:
            with lock:
                rows = con.execute("SELECT f.wkb FROM feat f JOIN idx i ON i.id = f.id WHERE f.main = ? "
                                   "AND i.maxx - i.minx > ? AND i.maxy - i.miny > ? LIMIT ?",
                                   (n, CAL_MIN * unit, CAL_MIN * unit, CAL_SAMPLES)).fetchall()
            out[n] += [r[0] for r in rows][: CAL_SAMPLES - len(out[n])]
    return out


def _calibrate(epsg: int, bounds: dict, fetch=None, report: list | None = None) -> list:
    """PC 에 넣어 둔 산림기능구분도에서 기능을 아는 도형 가운데 자리를 산림청 지도에서 읽어 색 → 기능 짝을 만든다.
    색마다 가장 많이 나온 기능을 고른다 (두 자료의 연도가 달라 몇 곳이 틀려도 다수결)."""
    from shapely import wkb
    from shapely.geometry import box
    from shapely.ops import transform  # noqa: F401

    from . import forestfn
    from .crs import transformer
    con, meta = forestfn._get_con()
    if con is None:
        raise FgisError("산림청 지도가 범례를 주지 않아, 설정에서 산림기능구분도 파일을 먼저 넣어야 색을 맞출 수 있습니다.")
    src = int(meta["epsg"])
    t = transformer(src, epsg)
    unit = 1e-5 if src == 4326 else 1.0  # 경위도 파일이면 m 대신 대략의 도
    inf = {"epsg": epsg, "left": float(bounds["left"]), "top": float(bounds["top"])}
    votes: dict = {}  # 색 → {기능: 표}
    for name, blobs in _samples(con, forestfn._lock, unit, forestfn.NAMES).items():
        for blob in blobs:
            g = wkb.loads(blob)
            inner = g.buffer(-100 * unit)
            pt = (inner if not inner.is_empty else g).representative_point()
            x, y = t.transform(pt.x, pt.y)
            try:
                cnt, _ = colors(box(x - 15, y - 15, x + 15, y + 15), inf, fetch)
            except FgisError:
                continue
            if cnt:
                col = max(cnt, key=cnt.get)
                v = votes.setdefault(col, {})
                v[name] = v.get(name, 0) + 1
    legend = []
    for col, v in sorted(votes.items(), key=lambda kv: -sum(kv[1].values())):
        name, n = max(v.items(), key=lambda kv: kv[1])
        if n * 2 > sum(v.values()) or n >= 2:  # 과반, 또는 2표 이상 1등
            legend.append((name, col))
        if report is not None:
            report.append(f"{col}: " + ", ".join(f"{k} {c}" for k, c in sorted(v.items(), key=lambda kv: -kv[1])))
    if not legend:
        raise FgisError("PC 산림기능구분도 도형 자리에서 산림청 지도 색을 읽지 못했습니다.")
    return legend


# ---------- 타일 ----------
def _tile_url(x: int, y: int, z: int, epsg: int) -> str:
    res = MERC0 / 2 ** z
    q = {"transparent": "true", "cacheEnabled": "true", "width": TILE, "height": TILE, "x": x, "y": y,
         "scale": repr(0.0254 / (96 * res)), "redirect": "false", "prjCoordSys": json.dumps({"epsgCode": epsg}),
         "overlapDisplayed": "false"}
    return BASE + "/tileImage.png?" + urllib.parse.urlencode(q)


def _tile(x: int, y: int, z: int, epsg: int, fetch=None):
    from PIL import Image
    key = (x, y, z)
    cache = _state.setdefault("tiles", {})
    if key not in cache:
        raw = _http(_tile_url(x, y, z, epsg), fetch=fetch)
        try:
            cache[key] = Image.open(io.BytesIO(raw)).convert("RGBA")
        except Exception as e:
            raise FgisError("산림청 지도 그림을 읽지 못했습니다: " + raw[:120].decode("utf-8", "replace")) from e
        if len(cache) > 64:
            cache.pop(next(iter(cache)))
    return cache[key]


def colors(geom, inf: dict, fetch=None) -> tuple[dict, int]:
    """지도 좌표 도형 안 화소 색 개수 {(r,g,b): n}, 필지 화소 수."""
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = geom.bounds
    size = max(x1 - x0, y1 - y0)
    z = 17 if size < 1500 else 16 if size < 3000 else 15  # 필지가 크면 한 단계 낮게 (타일 수 줄이기)
    res = MERC0 / 2 ** z
    ts = TILE * res
    left, top = inf["left"], inf["top"]
    tx0, tx1 = math.floor((x0 - left) / ts), math.floor((x1 - left) / ts)
    ty0, ty1 = math.floor((top - y1) / ts), math.floor((top - y0) / ts)
    if (tx1 - tx0 + 1) * (ty1 - ty0 + 1) > 36:
        raise FgisError("필지가 너무 커서 산림청 지도로 읽지 않습니다.")
    W, H = (tx1 - tx0 + 1) * TILE, (ty1 - ty0 + 1) * TILE
    img = Image.new("RGBA", (W, H))
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            img.paste(_tile(tx, ty, z, inf["epsg"], fetch), ((tx - tx0) * TILE, (ty - ty0) * TILE))
    ox, oy = left + tx0 * ts, top - ty0 * ts  # 붙인 그림 왼쪽 위 = 지도 좌표

    def px(x, y):
        return ((x - ox) / res, (oy - y) / res)
    mask = Image.new("L", (W, H))
    d = ImageDraw.Draw(mask)
    for pg in getattr(geom, "geoms", [geom]):
        d.polygon([px(x, y) for x, y in pg.exterior.coords], fill=255)
        for hole in pg.interiors:
            d.polygon([px(x, y) for x, y in hole.coords], fill=0)
    cnt: dict = {}
    total = 0
    for (r, g, b, a), mk in zip(img.getdata(), mask.getdata()):
        if not mk:
            continue
        total += 1
        if a >= 128:
            cnt[(r, g, b)] = cnt.get((r, g, b), 0) + 1
    if not total:  # 아주 작은 필지: 가운데 화소 하나
        cx, cy = px(*geom.representative_point().coords[0])
        r, g, b, a = img.getpixel((min(W - 1, max(0, int(cx))), min(H - 1, max(0, int(cy)))))
        total = 1
        if a >= 128:
            cnt[(r, g, b)] = 1
    return cnt, total


def _match(col, legend) -> str | None:
    best, bd = None, COLOR_TOL + 1
    for name, c in legend:
        d = math.dist(col, c)
        if d < bd:
            best, bd = name, d
    return best if bd <= COLOR_TOL else None


def lookup(geometry: dict | None, fetch=None) -> list[dict] | None:
    """필지 경계(경위도 GeoJSON) → [{main, sub, pct}] (forestfn.lookup 과 같은 모양, 부기능은 그림에 없어 비움)."""
    if not geometry:
        return None
    if time.time() < _state.get("fail_until", 0):
        return None
    from shapely.geometry import shape
    from shapely.ops import transform

    from .crs import transformer
    try:
        inf = info(fetch)
        if not inf["legend"]:
            raise FgisError("산림청 지도 범례(기능 이름·색)를 찾지 못했습니다. " + " / ".join(inf["notes"])[:300])
        t = transformer(4326, inf["epsg"])
        g = transform(lambda x, y, z=None: t.transform(x, y), shape(geometry))
        cnt, total = colors(g, inf, fetch)
    except FgisError:
        _state["fail_until"] = time.time() + BACKOFF
        raise
    by: dict = {}
    for col, n in cnt.items():
        name = _match(col, inf["legend"])
        if name:
            by[name] = by.get(name, 0) + n
    out = [{"main": k, "sub": "", "pct": round(v / total * 100)} for k, v in sorted(by.items(), key=lambda kv: -kv[1])]
    return [o for o in out if o["pct"] >= 1] or out[:1]


def test(lon: float = 127.33, lat: float = 38.16, fetch=None) -> dict:
    """설정의 '산림청 지도 연결 시험' — 어디서 막히는지 그대로 보여 준다 (철원 갈말 북쪽, 파일에 없는 곳)."""
    from shapely.geometry import box
    from shapely.ops import transform

    from .crs import transformer
    _state.clear()
    try:  # 시험할 때는 저장해 둔 색 짝을 버리고 다시 맞춘다
        _legend_path().unlink()
    except OSError:
        pass
    try:
        from . import parcelinfo
        with parcelinfo._lock:
            parcelinfo._cache.clear()
    except Exception:
        pass
    rep: dict = {"ok": False, "steps": []}
    try:
        inf = info(fetch)
        rep["steps"].append(f"지도 정보: EPSG {inf['epsg']}, 원점 {inf['left']:.0f}, {inf['top']:.0f}")
        rep["steps"].append("범례: " + (", ".join(f"{n} {c}" for n, c in inf["legend"]) or "못 찾음 (" + " / ".join(inf["notes"])[:200] + ")"))
        rep["steps"] += [n for n in inf["notes"] if n.startswith("범례: PC") or n.startswith("범례 색 맞추기")]
        t = transformer(4326, inf["epsg"])
        d = 0.002
        g = transform(lambda x, y, z=None: t.transform(x, y), box(lon - d, lat - d, lon + d, lat + d))
        cnt, total = colors(g, inf, fetch)
        top = sorted(cnt.items(), key=lambda kv: -kv[1])[:5]
        rep["steps"].append(f"그림 읽기: 화소 {total}개, 많은 색 " + ", ".join(f"{c}×{n}" for c, n in top) if top else f"그림 읽기: 화소 {total}개, 색 없음(투명)")
        if inf["legend"]:
            geo = {"type": "Polygon", "coordinates": [[[lon - d, lat - d], [lon + d, lat - d], [lon + d, lat + d], [lon - d, lat + d], [lon - d, lat - d]]]}
            r = lookup(geo, fetch)
            rep["steps"].append("조회 결과: " + (", ".join(f"{x['main']} {x['pct']}%" for x in r) if r else "기능 색 없음"))
            rep["ok"] = bool(r)
            rep["result"] = r
    except Exception as e:
        rep["steps"].append("실패: " + str(e))
    try:
        rep["steps"] += probe(lon, lat, fetch)
    except Exception as e:
        rep["steps"].append("다른 입구 시험 실패: " + str(e))
    return rep


# ---------- 다른 입구 시험 (속성을 바로 주는 길이 열려 있는지) ----------
ROOT = BASE.split("/rest/")[0]           # …/iserver/services/map-fdms
MAP = BASE.rsplit("/", 1)[1]             # TB_FGDI_CNMP
FN_HINT = ("FNCTN", "FNC", "기능", "MAIN", "SUB")


def _short(raw: bytes, n: int = 160) -> str:
    import re
    t = raw[:4000].decode("utf-8", "replace")
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t).strip()[:n]


def _try(fetch, url: str):
    """(성공?, 받은 것 또는 오류 글)"""
    try:
        return True, _http(url, fetch=fetch)
    except FgisError as e:
        return False, str(e)


def _has_fn(raw: bytes) -> bool:
    t = raw[:200000].decode("utf-8", "replace")
    return any(h in t for h in FN_HINT) or any(n in t for n in ("수원함양", "목재생산", "산지재해", "자연환경보전", "산림휴양", "생활환경보전"))


def probe(lon: float, lat: float, fetch=None) -> list[str]:
    """WMS 점 조회 · UTFGrid · WFS 가 열려 있는지 시험해 한 줄씩 보고 (속성을 바로 주면 색으로 짐작할 필요 없음)."""
    import re

    from .crs import transformer
    out: list[str] = []
    x, y = transformer(4326, 3857).transform(lon, lat)
    # 레이어 이름 (layers.json 의 하위 레이어)
    names = []
    ok, raw = _try(fetch, BASE + "/layers.json")
    if ok:
        try:
            def walk(n):
                if isinstance(n, list):
                    for v in n:
                        walk(v)
                elif isinstance(n, dict):
                    if isinstance(n.get("name"), str) and n["name"] not in names:
                        names.append(n["name"])
                    for v in n.values():
                        if isinstance(v, (list, dict)):
                            walk(v)
            walk(json.loads(raw.decode("utf-8-sig")))
        except ValueError:
            pass
    out.append("레이어 이름: " + (", ".join(names[:6]) or "없음"))
    # 1) WMS
    for ver, srs_key in (("1.1.1", "SRS"), ("1.3.0", "CRS")):
        svc = f"{ROOT}/wms{ver.replace('.', '')[:3]}/{MAP}"
        ok, raw = _try(fetch, svc + "?" + urllib.parse.urlencode({"SERVICE": "WMS", "VERSION": ver, "REQUEST": "GetCapabilities"}))
        if not ok:
            out.append(f"WMS {ver} 목록: 안 됨 ({raw[:80]})")
            continue
        lays = re.findall(r"<Name>([^<]+)</Name>", raw.decode("utf-8", "replace"))
        out.append(f"WMS {ver} 목록: 됨, 레이어 {', '.join(lays[:5]) or '없음'}")
        q = ",".join(lays[1:3] or lays[:1] or names[:1] or [MAP])
        d = 50.0
        bbox = f"{x - d},{y - d},{x + d},{y + d}"
        for fmt in ("application/json", "text/plain", "application/vnd.ogc.gml", "text/html"):
            prm = {"SERVICE": "WMS", "VERSION": ver, "REQUEST": "GetFeatureInfo", "LAYERS": q, "QUERY_LAYERS": q,
                   "STYLES": "", srs_key: "EPSG:3857", "BBOX": bbox, "WIDTH": 101, "HEIGHT": 101,
                   "INFO_FORMAT": fmt, "FEATURE_COUNT": 5}
            prm.update({"X": 50, "Y": 50} if ver == "1.1.1" else {"I": 50, "J": 50})
            ok, r2 = _try(fetch, svc + "?" + urllib.parse.urlencode(prm))
            if ok:
                out.append(f"WMS 점 조회 {fmt}: {'★ 기능 속성 있음' if _has_fn(r2) else '응답'} — {_short(r2)}")
                if _has_fn(r2):
                    break
            else:
                out.append(f"WMS 점 조회 {fmt}: 안 됨 ({r2[:60]})")
        break
    # 2) UTFGrid
    res = MERC0 / 2 ** 17
    tx, ty = int((x - LEFT_GUESS) / (TILE * res)), int((TOP_GUESS - y) / (TILE * res))
    for lay in (names[1:2] or []) + [MAP]:
        prm = {"layerName": lay, "utfTileSize": 256, "utfresolution": 4, "x": tx, "y": ty,
               "scale": repr(0.0254 / (96 * res)), "prjCoordSys": json.dumps({"epsgCode": 3857})}
        ok, r3 = _try(fetch, BASE + "/utfgrid.json?" + urllib.parse.urlencode(prm))
        out.append(f"UTFGrid ({lay}): " + ((("★ 기능 속성 있음 — " if _has_fn(r3) else "응답 — ") + _short(r3)) if ok else f"안 됨 ({r3[:60]})"))
        if ok and _has_fn(r3):
            break
    # 3) WFS
    for svc in (f"{ROOT}/wfs100/{MAP}", ROOT.replace("map-", "data-") + "/wfs100"):
        ok, r4 = _try(fetch, svc + "?SERVICE=WFS&VERSION=1.0.0&REQUEST=GetCapabilities")
        out.append(f"WFS 목록 ({svc.rsplit('/', 2)[-2]}): " + (("됨 — " + _short(r4, 120)) if ok else f"안 됨 ({r4[:60]})"))
    return out


LEFT_GUESS, TOP_GUESS = 1.3868861496770205e7, 4666869.2351654265  # 산림청 지도 범위 (layers.json 실제 값)
