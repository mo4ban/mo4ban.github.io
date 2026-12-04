"""필지정보통합조회: 한 필지의 주소·우편번호·면적·지목·소유구분·산지 정보를 브이월드에서 모아 온다.

- 클릭: 연속지적도(LP_PA_CBND_BUBUN) 점 조회 → PNU·경계
- 검색: 브이월드 검색 API(지번 주소) → 좌표 → 점 조회
- 상세(PNU): 토지특성(면적·지목), 토지소유정보(소유구분), 토지이용계획(산지 구분), 역지오코딩(우편번호)
API 하나가 실패해도 나머지는 보여 준다 (raw 에 실패 이유). 키는 서버에만 있다.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from .vworld import LAYER, VWorldError, load_key

DATA = "https://api.vworld.kr/req/data"
SEARCH = "https://api.vworld.kr/req/search"
ADDRESS = "https://api.vworld.kr/req/address"
NED = "https://api.vworld.kr/ned/data/"
CACHE_SEC = 24 * 3600
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()
FOREST_RE = re.compile(r"산지|산림|보안림|임업|자연휴양림|백두대간|수원")


def _http(url: str, params: dict) -> dict:
    q = urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(f"{url}?{q}", timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise VWorldError(f"브이월드 응답 {e.code}") from e
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
        raise VWorldError(f"브이월드에 연결하지 못했습니다: {e}") from e


def _keyparams() -> dict:
    key, domain = load_key()
    if not key:
        raise VWorldError("브이월드 키가 없습니다. 오른쪽 위 설정에서 넣어 주세요.")
    return {"key": key, "domain": domain or ""}


def area_text(m2: float | None) -> dict | None:
    if m2 is None:
        return None
    return {"m2": round(m2, 2), "ha": f"{m2 / 10000:.4f}", "pyeong": round(m2 * 0.3025)}


def owner_kind(posesn: str, jimok: str = "") -> str:
    """소유구분명 → 국유림/공유림/사유림 (임야가 아니면 '…지')."""
    p = (posesn or "").replace(" ", "")
    if not p:
        return ""
    forest = "임" in (jimok or "")
    if p.startswith("국유") or p == "국":
        return "국유림" if forest else "국유지"
    if re.search(r"(시|도|군|구|공)유", p) or "지자체" in p:
        return "공유림" if forest else "공유지"
    return "사유림" if forest else "사유지"


def jibun_label(pnu: str, jibun: str) -> str:
    """'12' + PNU 11번째 자리 2(산) → '산12'. 브이월드 jibun 끝의 지목 글자('12임')는 뺀다."""
    j = re.sub(r"\s*[가-힣]+$", "", (jibun or "").strip()) or (jibun or "").strip()
    san = len(pnu) >= 11 and pnu[10] == "2"
    return ("산" if san and not j.startswith("산") else "") + j


def _fields(data: dict) -> list[dict]:
    """NED 응답 {"xxx": {"field": [...]}} 에서 field 목록."""
    for v in (data or {}).values():
        if isinstance(v, dict) and "field" in v:
            f = v["field"]
            return f if isinstance(f, list) else [f]
    return []


def _ok(resp: dict) -> dict:
    r = (resp or {}).get("response", {})
    st = r.get("status")
    if st == "NOT_FOUND":
        return {}
    if st != "OK":
        err = r.get("error", {})
        raise VWorldError(f"브이월드 오류 {err.get('code', st)}: {err.get('text', '')}".strip())
    return r.get("result", {})


def _feature_at(lon: float, lat: float, fetch) -> dict | None:
    res = _ok(fetch(DATA, {"service": "data", "version": "2.0", "request": "GetFeature", "format": "json",
                           "errorformat": "json", "size": 10, "data": LAYER, "geomFilter": f"POINT({lon} {lat})",
                           "geometry": "true", "attribute": "true", "crs": "EPSG:4326"}))
    feats = (res.get("featureCollection") or {}).get("features") or []
    return feats[0] if feats else None


def _details(pnu: str, lon: float, lat: float, fetch) -> dict:
    calls = {
        "토지특성": lambda: fetch(NED + "getLandCharacteristics", {"pnu": pnu, "format": "json", "numOfRows": 50, "pageNo": 1}),
        "토지소유": lambda: fetch(NED + "getPossessionAttr", {"pnu": pnu, "format": "json", "numOfRows": 50, "pageNo": 1}),
        "토지이용계획": lambda: fetch(NED + "getLandUseAttr", {"pnu": pnu, "cnflcAt": "1", "format": "json", "numOfRows": 100, "pageNo": 1}),
        "주소": lambda: fetch(ADDRESS, {"service": "address", "request": "getAddress", "version": "2.0", "crs": "epsg:4326",
                                      "point": f"{lon},{lat}", "format": "json", "type": "parcel", "zipcode": "true",
                                      "simple": "false"}),
    }
    out = {}
    with ThreadPoolExecutor(4) as ex:
        futs = {k: ex.submit(f) for k, f in calls.items()}
        for k, f in futs.items():
            try:
                out[k] = f.result()
            except Exception as e:  # 한 API가 안 돼도 나머지는 보여 준다
                out[k] = {"error": str(e)}
    return out


def _latest(rows: list[dict], key: str = "stdrYear") -> dict:
    return max(rows, key=lambda r: str(r.get(key) or r.get("stdrYm") or ""), default={})


def build(feature: dict, raw: dict, lon: float, lat: float) -> dict:
    props = feature.get("properties", {})
    pnu = props.get("pnu") or feature.get("id", "")
    info = {"pnu": pnu, "jibun": jibun_label(pnu, props.get("jibun", "")), "addr": props.get("addr", ""),
            "zipcode": "", "area": None, "jimok": "", "owner": None, "forest": [], "geometry": feature.get("geometry"),
            "point": [lon, lat], "failed": [k for k, v in raw.items() if isinstance(v, dict) and "error" in v], "raw": raw}
    lc = _latest(_fields(raw.get("토지특성", {})))
    if lc:
        info["jimok"] = lc.get("lndcgrCodeNm", "")
        try:
            info["area"] = dict(area_text(float(lc["lndpclAr"])), src="공부")
        except (KeyError, TypeError, ValueError):
            pass
    po = _latest(_fields(raw.get("토지소유", {})), "lastUpdtDt")
    if po:
        info["jimok"] = info["jimok"] or po.get("lndcgrCodeNm", "")
        if info["area"] is None and po.get("lndpclAr"):
            try:
                info["area"] = dict(area_text(float(po["lndpclAr"])), src="공부")
            except (TypeError, ValueError):
                pass
        posesn = po.get("posesnSeCodeNm", "")
        agency = po.get("nationInsttSeCodeNm") or po.get("mngInsttNm") or ""
        info["owner"] = {"kind": owner_kind(posesn, info["jimok"]), "raw": posesn,
                         "agency": "" if agency in ("-", "해당없음") else agency,
                         "share": po.get("cnrsPsnCo", "")}
    seen = []
    for r in _fields(raw.get("토지이용계획", {})):
        n = r.get("prposAreaDstrcCodeNm", "")
        if n and FOREST_RE.search(n) and n not in seen:
            seen.append(n)
    info["forest"] = seen
    try:
        addr = raw.get("주소", {})
        res = _ok(addr) if "response" in addr else {}
        items = res if isinstance(res, list) else ([res] if res else [])
        z = next((i.get("zipcode") for i in items if i.get("zipcode")), "")
        info["zipcode"] = z
        if not info["addr"] and items:
            info["addr"] = items[0].get("text", "")
    except VWorldError:
        if "주소" not in info["failed"]:
            info["failed"].append("주소")
    if info["area"] is None and info["geometry"]:
        info["area"] = _geom_area(info["geometry"])
    return info


def _geom_area(geom: dict) -> dict | None:
    try:
        from shapely.geometry import shape
        from shapely.ops import transform
        from .crs import transformer
        t = transformer(4326, 5186)
        g = transform(lambda x, y, z=None: t.transform(x, y), shape(geom))
        return dict(area_text(g.area), src="경계로 계산")
    except Exception:
        return None


def lookup_point(lon: float, lat: float, fetch=None) -> dict | None:
    fetch = fetch or _default_fetch()
    f = _feature_at(lon, lat, fetch)
    if not f:
        return None
    pnu = f.get("properties", {}).get("pnu") or f.get("id", "")
    with _lock:
        hit = _cache.get(pnu)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return dict(hit[1], point=[lon, lat])
    info = build(f, _details(pnu, lon, lat, fetch), lon, lat)
    if not info["failed"]:
        with _lock:
            _cache[pnu] = (time.time(), info)
    return info


def search(q: str, fetch=None) -> dict | None:
    """지번 주소 한 줄 → 그 필지 정보 (못 찾으면 None)."""
    fetch = fetch or _default_fetch()
    q = re.sub(r"\s+", " ", q or "").strip()
    if not q:
        return None
    res = _ok(fetch(SEARCH, {"service": "search", "request": "search", "version": "2.0", "crs": "EPSG:4326",
                             "size": 10, "page": 1, "query": q, "type": "address", "category": "parcel",
                             "format": "json", "errorformat": "json"}))
    items = res.get("items") or []
    if not items:
        return None
    p = items[0].get("point", {})
    try:
        lon, lat = float(p["x"]), float(p["y"])
    except (KeyError, TypeError, ValueError):
        return None
    info = lookup_point(lon, lat, fetch)
    if info is not None:
        a = items[0].get("address", {})
        info = dict(info, query=q, zipcode=info.get("zipcode") or a.get("zipcode", ""),
                    addr=a.get("parcel") or info.get("addr", ""))
    return info


def _default_fetch():
    kp = _keyparams()
    return lambda url, params: _http(url, dict(params, **kp))
