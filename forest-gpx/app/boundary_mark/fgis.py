"""산림청 산림공간정보서비스(map.forest.go.kr) 지도 서버에 산림기능구분도를 묻기.

브이월드 전국 파일(TB_FGDI_CNMP)에서 빠진 접경지역 등은 산림청 지도에는 나온다.
그 지도 서버(SuperMap iServer)의 같은 이름 레이어에 '필지와 겹치는 도형'을 물어 주기능·부기능을 얻는다.
PC 에 넣어 둔 파일에 자료가 없을 때만 쓴다.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

BASE = "https://map.forest.go.kr/gis1/iserver/services/map-fdms/rest/maps/TB_FGDI_CNMP"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) forest-suite"
HEAD = {"User-Agent": UA, "Referer": "https://map.forest.go.kr/forest/", "Accept": "application/json"}
LABEL = "산림청 지도"
BACKOFF = 600  # 연결이 안 되면 10분 동안은 다시 묻지 않는다 (필지 누를 때마다 기다리지 않게)
_state: dict = {}
_lock = threading.Lock()


class FgisError(RuntimeError):
    pass


def _http(url: str, body: dict | None = None, timeout: float = 10, fetch=None) -> bytes:
    if fetch:
        return fetch(url, body)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    h = dict(HEAD)
    if data is not None:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise FgisError(f"산림청 지도 서버 응답 {e.code}: {e.read()[:200].decode('utf-8', 'replace')}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise FgisError(f"산림청 지도 서버에 연결하지 못했습니다: {getattr(e, 'reason', e)}") from e


def _json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except Exception as e:
        raise FgisError("산림청 지도 서버가 알 수 없는 답을 했습니다: " + raw[:200].decode("utf-8", "replace")) from e


def _names(node, out=None) -> list[str]:
    """layers.json 어디에 있든 'name' 값을 모두 모은다 (서버마다 감싸는 모양이 다르다)."""
    out = [] if out is None else out
    if isinstance(node, list):
        for x in node:
            _names(x, out)
    elif isinstance(node, dict):
        for k in ("name", "caption"):
            v = node.get(k)
            if isinstance(v, str) and v and v not in out:
                out.append(v)
        for v in node.values():
            if isinstance(v, (list, dict)):
                _names(v, out)
    return out


def _candidates(names: list[str]) -> list[str]:
    """물어볼 레이어 이름 후보 (자료 레이어 '이름@데이터원본' 먼저, 구분도 이름이 든 것 먼저)."""
    at = [n for n in names if "@" in n]
    rest = [n for n in names if "@" not in n]
    key = lambda n: (0 if ("FGDI" in n.upper() or "CNMP" in n.upper()) else 1)  # noqa: E731
    out = sorted(at, key=key) + sorted(rest, key=key)
    for n in ("TB_FGDI_CNMP", "TB_FGDI_CNMP@FDMS", "TB_FGDI_CNMP@fdms"):
        if n not in out:
            out.append(n)
    return out


def info(fetch=None) -> dict:
    """{epsg, layers(후보), raw} — 지도 좌표계와 물어볼 레이어 이름 후보 (한 번 알아내면 기억)."""
    with _lock:
        if "info" in _state:
            return _state["info"]
    m = _json(_http(BASE + ".json", fetch=fetch))
    pcs = m.get("prjCoordSys") or {} if isinstance(m, dict) else {}
    epsg = int(pcs.get("epsgCode") or 0) or 5179
    raw = b""
    names: list[str] = []
    try:
        raw = _http(BASE + "/layers.json", fetch=fetch)
        names = _names(_json(raw))
    except FgisError:
        pass
    got = {"epsg": epsg, "layers": _candidates(names), "raw": raw[:600].decode("utf-8", "replace")}
    with _lock:
        _state["info"] = got
    return got


def _region(geom) -> dict:
    """shapely (Multi)Polygon → SuperMap REGION."""
    pts, parts = [], []
    for pg in getattr(geom, "geoms", [geom]):
        for ring in [pg.exterior, *pg.interiors]:
            cs = list(ring.coords)
            pts += [{"x": x, "y": y} for x, y in cs]
            parts.append(len(cs))
    return {"type": "REGION", "parts": parts, "points": pts, "id": 0}


def _shape(g: dict):
    """SuperMap REGION → shapely. 고리마다 겹침을 뒤집어(XOR) 구멍까지 맞춘다."""
    from shapely.geometry import Polygon
    pts = [(p["x"], p["y"]) for p in g.get("points") or []]
    parts = g.get("parts") or [len(pts)]
    out = None
    i = 0
    for n in parts:
        ring = pts[i:i + n]
        i += n
        if len(ring) < 3:
            continue
        pg = Polygon(ring).buffer(0)
        out = pg if out is None else out.symmetric_difference(pg)
    return out


def query(geom_tm, fetch=None) -> list[tuple[str, str, object]]:
    """지도 좌표계 도형과 겹치는 [(주기능, 부기능, shapely 도형)]."""
    from .forestfn import _pick_fields, norm_fn
    inf = info(fetch)
    names = ([_state["layer"]] if _state.get("layer") else []) + [n for n in inf["layers"] if n != _state.get("layer")]
    res, errs = None, []
    for name in names[:8]:  # 이름 후보를 차례로 — 처음 된 이름은 기억해 둔다
        body = {"queryMode": "SpatialQuery", "spatialQueryMode": "INTERSECT", "geometry": _region(geom_tm),
                "queryParameters": {"queryParams": [{"name": name}], "startRecord": 0, "expectCount": 200,
                                    "queryOption": "ATTRIBUTEANDGEOMETRY"}}
        try:
            r = _json(_http(BASE + "/queryResults.json?returnContent=true", body, fetch=fetch))
        except FgisError as e:
            errs.append(f"{name}: {e}")
            continue
        if isinstance(r, dict) and r.get("error"):
            errs.append(f"{name}: " + json.dumps(r["error"], ensure_ascii=False)[:150])
            continue
        res = r
        _state["layer"] = name
        break
    if res is None:
        raise FgisError("산림청 지도 서버에 물어볼 레이어 이름이 맞지 않습니다. " + " | ".join(errs[:3])
                        + (" | 레이어 목록 원문: " + inf["raw"][:300] if inf.get("raw") else ""))
    out = []
    for rs in (res.get("recordsets") or []) if isinstance(res, dict) else []:
        feats = rs.get("features") or []
        if not feats:
            continue
        fields = feats[0].get("fieldNames") or rs.get("fields") or []
        caps = rs.get("fieldCaptions") or fields
        rows = [f.get("fieldValues") or [] for f in feats]
        mi, si = _pick_fields([f"{a}|{b}" for a, b in zip(fields, caps)], rows[:200])
        if mi is None:
            raise FgisError("산림청 지도 자료에서 주기능 칸을 찾지 못했습니다. 칸 이름: " + ", ".join(map(str, fields)))
        for f, vals in zip(feats, rows):
            g = _shape(f.get("geometry") or {})
            if g is None or g.is_empty:
                continue
            out.append((norm_fn(vals[mi] if mi < len(vals) else ""), norm_fn(vals[si]) if si is not None and si < len(vals) else "", g))
    return out


def lookup(geometry: dict | None, fetch=None) -> list[dict] | None:
    """필지 경계(경위도 GeoJSON) → [{main, sub, pct}] (forestfn.lookup 과 같은 모양). 연결이 안 되면 None."""
    if not geometry:
        return None
    if time.time() < _state.get("fail_until", 0):
        return None
    from shapely.geometry import shape
    from shapely.ops import transform

    from .crs import transformer
    try:
        inf = info(fetch)
        t = transformer(4326, inf["epsg"])
        g = transform(lambda x, y, z=None: t.transform(x, y), shape(geometry))
        if not g.is_valid:
            g = g.buffer(0)
        found = query(g, fetch)
    except FgisError:
        _state["fail_until"] = time.time() + BACKOFF
        raise
    area: dict = {}
    for main, sub, z in found:
        if not main:
            continue
        a = z.intersection(g).area if z.intersects(g) else 0
        if a > 0:
            area[(main, sub)] = area.get((main, sub), 0) + a
    tot = g.area or 1
    out = [{"main": m, "sub": s, "pct": round(a / tot * 100)} for (m, s), a in sorted(area.items(), key=lambda kv: -kv[1])]
    return [o for o in out if o["pct"] >= 1] or out[:1]


def test(lon: float = 127.33, lat: float = 38.16, fetch=None) -> dict:
    """설정의 '산림청 지도 연결 시험' — 어디서 막히는지 그대로 보여 준다 (철원 갈말 북쪽, 파일에 없는 곳)."""
    _state.pop("fail_until", None)
    with _lock:
        _state.pop("info", None)
    rep: dict = {"ok": False, "steps": []}
    try:
        inf = info(fetch)
        rep["steps"].append(f"지도 정보: 좌표계 EPSG {inf['epsg']}, 레이어 후보 {', '.join(inf['layers'][:5])}")
        d = 0.002
        geo = {"type": "Polygon", "coordinates": [[[lon - d, lat - d], [lon + d, lat - d], [lon + d, lat + d], [lon - d, lat + d], [lon - d, lat - d]]]}
        r = lookup(geo, fetch)
        rep["steps"].append("조회 결과: " + (", ".join(f"{x['main']} {x['pct']}%" + (f" (부: {x['sub']})" if x["sub"] else "") for x in r) if r else "겹치는 도형 없음"))
        rep["ok"] = bool(r)
        rep["result"] = r
        if _state.get("layer"):
            rep["steps"].append("쓴 레이어: " + _state["layer"])
    except Exception as e:
        rep["steps"].append("실패: " + str(e))
    return rep
