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
KEEP_RE = re.compile(r"보전산지|임업용|공익용")  # 준보전산지는 '보전산지' 글자가 들어가도 따로 (아래 build)
ZONE_RE = re.compile(r"^(?:제[12]종|제3종)?.*(?:주거|상업|공업|녹지|관리|농림|자연환경보전)지역$")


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


def build(feature: dict, raw: dict, lon: float, lat: float, remote: bool = True) -> dict:
    """remote=False 면 산림청 정보조회(느림, 1~3초)는 하지 않고 forest_pending 표시 → forest() 로 뒤이어"""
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
    seen, zones = [], False
    uses = _fields(raw.get("토지이용계획", {}))
    for r in uses:
        n = r.get("prposAreaDstrcCodeNm", "")
        if n and ZONE_RE.match(n):
            zones = True
        if n and FOREST_RE.search(n) and n not in seen:
            seen.append(n)
    # 산지관리법 제4조: 산지 = 보전산지(임업용·공익용) + 준보전산지(보전산지가 아닌 산지)
    info["forest_guess"] = False
    if "토지이용계획" not in info["failed"] and "임야" in (info["jimok"] or "") and not any(KEEP_RE.search(n) for n in seen):
        seen.append("준보전산지")
        info["forest_guess"] = not zones  # 용도지역까지 빠진 자료(접경지역 등)면 '추정'
    info["forest"] = seen
    if lc:
        info["zone"] = ", ".join(z for z in (lc.get("prposArea1Nm"), lc.get("prposArea2Nm")) if z and z not in ("지정되지않음", "-"))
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
    try:  # PC 에 넣어 둔 산림기능구분도 (없으면 None)
        from .forestfn import lookup_ex
        info["forest_fn"], info["forest_fn_nodata"] = lookup_ex(info["geometry"])
    except Exception as e:
        info["forest_fn"] = None
        info["failed"].append("산림기능")
        info["raw"]["산림기능"] = {"error": str(e)}
    info["stand"] = None
    need = _forest_need(info)
    if remote:
        info.update(_remote_forest(info["geometry"], need))
    else:
        info["forest_pending"] = bool(need["fn"] or need["stand"])
        info["forest_need"] = need
    return info


def _forest_need(info: dict) -> dict:
    """산림청 정보조회로 물어야 할 것: 산림기능(PC 파일이 없거나 그 지역이 빠졌을 때), 나무지도(지목이 임야일 때)"""
    g = bool(info.get("geometry"))
    return {"fn": g and (info.get("forest_fn") is None or bool(info.get("forest_fn_nodata"))),
            "stand": g and "임" in (info.get("jimok") or "")}


def _remote_forest(geometry: dict | None, need: dict) -> dict:
    """산림청 지도 정보조회 — 산림기능·나무지도를 동시에 (차례로 묻던 때보다 절반쯤 빠름)"""
    from . import fgis_info
    out: dict = {"raw": {}}
    jobs = {}
    with ThreadPoolExecutor(2) as ex:
        if need.get("fn"):
            jobs["fn"] = ex.submit(fgis_info.functions, geometry)
        if need.get("stand"):
            jobs["stand"] = ex.submit(fgis_info.stands, geometry)
    if "fn" in jobs:
        try:  # 넣어 둔 파일이 없거나 파일에 빠진 지역(접경지역 등) → 산림청 지도 정보조회(정확한 값)
            r = jobs["fn"].result()
            if r:
                out.update(forest_fn=r, forest_fn_nodata=False, forest_fn_src=fgis_info.LABEL)
        except Exception as e:
            out["raw"]["산림기능(산림청 정보조회)"] = {"error": str(e)}
    if "stand" in jobs:
        try:  # 나무지도(대축척 임상도): 필지 안 수종·영급 등
            out["stand"] = jobs["stand"].result()
        except Exception as e:
            out["raw"]["나무지도(산림청 지도)"] = {"error": str(e)}
    return out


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
    if not info["failed"] and not info.get("forest_fn_nodata"):  # 산림기능을 못 찾은 결과는 기억하지 않음 (다음에 다시 물음)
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


# ---------- 선택 필지 + 반경 안 주변 필지 → DXF ----------
RADII = (0, 100, 500, 1000, 2000, 3000, 4000, 5000)  # 0 = 선택 필지만
DXF_LAYERS = {"선택필지": 2, "주변필지": 8, "지번": 7, "반경": 1}
CONTOUR_LAYERS = {"등고선": 42, "계곡선": 32, "등고선표고": 32, "표고점": 32}  # 갈색 계열 (지형도처럼)


def tm_epsg(lon: float) -> int:
    """경도로 지적 좌표계(GRS80 TM) 고르기: 서부 5185 / 중부 5186 / 동부 5187 / 동해 5188."""
    return 5185 if lon < 126 else 5186 if lon < 128 else 5187 if lon < 130 else 5188


def _polys(g):
    return list(g.geoms) if hasattr(g, "geoms") else [g]


def export_dxf(parcels: list[dict], radius: float, fetch_near=None, contour: int = 0, get_tile=None,
               info: dict | None = None, vw_get=None) -> tuple[bytes, int, int]:
    """(DXF 2007 바이트, 좌표계, 주변 필지 수). parcels = [{pnu, jibun, geometry(경위도 GeoJSON)}].
    contour = 등고선 간격(m), 0 이면 넣지 않음. info 에 등고선 출처('vworld'|'dem')를 적어 준다."""
    import io

    import ezdxf
    from shapely.geometry import shape
    from shapely.ops import transform, unary_union

    from .crs import transformer
    if not parcels:
        raise VWorldError("선택한 필지가 없습니다.")
    if radius not in RADII:
        raise VWorldError("반경은 선택 필지만 또는 " + ", ".join(map(str, RADII[1:])) + "m 중에서 고르세요.")
    from .contour import INTERVALS
    if contour and contour not in INTERVALS:
        raise VWorldError("등고선 간격은 " + ", ".join(map(str, INTERVALS)) + "m 중에서 고르세요.")
    geoms = [shape(p["geometry"]) for p in parcels]
    epsg = tm_epsg(unary_union(geoms).centroid.x)
    t = transformer(4326, epsg)
    sel = [(p, transform(lambda x, y, z=None: t.transform(x, y), g)) for p, g in zip(parcels, geoms)]
    area = unary_union([g for _, g in sel]).buffer(radius)
    if radius == 0:
        fetch_near = lambda bounds, e: []  # noqa: E731  선택 필지만
    if fetch_near is None:
        from .vworld import fetch_parcels
        fetch_near = lambda bounds, e: fetch_parcels(bounds, e)  # noqa: E731
    inside = unary_union([g for _, g in sel])
    near = [q for q in fetch_near(area.bounds, epsg)
            if q.geom.intersects(area) and not inside.contains(q.geom.representative_point())]

    doc = ezdxf.new("R2007", setup=False)
    doc.header["$INSUNITS"] = 6  # m
    for name, color in DXF_LAYERS.items():
        doc.layers.add(name, color=color)
    # 글꼴: 굴림체 (윈도우 gulim.ttc 안의 GulimChe). Standard 도 굴림체로 해 두어 새로 쓰는 글자도 같게
    for name in ("Standard", "굴림체"):
        st = doc.styles.get(name) if name in doc.styles else doc.styles.new(name)
        st.dxf.font = "gulim.ttc"
        st.set_extended_font_data(family="굴림체")
    msp = doc.modelspace()
    th = max(1.0, min(4.0, (radius or 50) / 25))

    def poly(g, layer):
        for pg in _polys(g):
            for ring in [pg.exterior, *pg.interiors]:
                msp.add_lwpolyline(list(ring.coords)[:-1], close=True, dxfattribs={"layer": layer})

    def label(g, text):
        if text:
            pt = g.representative_point()
            msp.add_text(text, height=th, dxfattribs={"layer": "지번", "style": "굴림체"}).set_placement(
                (pt.x, pt.y), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)

    for p, g in sel:
        poly(g, "선택필지")
        label(g, p.get("jibun") or jibun_label(p.get("pnu", ""), ""))
    for q in near:
        poly(q.geom, "주변필지")
        label(q.geom, q.jibun or q.label)
    if radius:
        poly(area, "반경")
    if contour:
        from .contour import APPROX_NOTE, FINE_NOTE, ContourError, compose, is_index
        rng = area if radius else inside
        try:
            chunks = compose(rng, epsg, contour, get_tile, vw_get)
        except ContourError as e:
            raise VWorldError(str(e)) from e
        for name, color in CONTOUR_LAYERS.items():
            doc.layers.add(name, color=color)
        doc.layers.get("계곡선").dxf.lineweight = 35
        if any(ch["src"] == "dem" for ch in chunks):  # 추정 등고선은 따로 (점선) → CAD 에서 끄고 켤 수 있게
            if "DASHED" not in doc.linetypes:
                doc.linetypes.add("DASHED", pattern=[3.0, 2.0, -1.0], description="추정 등고선 - - -")
            for name, color in (("등고선_추정", 42), ("계곡선_추정", 32)):
                doc.layers.add(name, color=color, linetype="DASHED")
            doc.layers.get("계곡선_추정").dxf.lineweight = 35
        for ch in chunks:
            est = "_추정" if ch["src"] == "dem" else ""
            for lv, parts in ch["lines"]:
                idx = is_index(lv, contour)
                for ln in parts:  # 선마다 높이값(elevation) = 표고 → CAD 에서 3D 로도 쓸 수 있게
                    msp.add_lwpolyline(list(ln.coords), dxfattribs={"layer": ("계곡선" if idx else "등고선") + est, "elevation": float(lv)})
                if idx:
                    ln = max(parts, key=lambda q: q.length)
                    pt = ln.interpolate(0.5, normalized=True)
                    msp.add_text(f"{lv:g}", height=th * 0.8, dxfattribs={"layer": "등고선표고", "style": "굴림체"}).set_placement(
                        (pt.x, pt.y), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
            for x, y, ev in ch["points"]:  # 표고점 (수치지형도)
                msp.add_point((x, y, ev), dxfattribs={"layer": "표고점"})
                msp.add_text(f"{ev:g}", height=th * 0.6, dxfattribs={"layer": "표고점", "style": "굴림체"}).set_placement(
                    (x + th * 0.3, y), align=ezdxf.enums.TextEntityAlignment.MIDDLE_LEFT)
        x0, y0, _x1, _y1 = rng.bounds
        notes = []
        for ch in chunks:
            if ch["src"] == "topo":
                notes.append(("※ 등고선: " + ch["label"], 256))
            elif ch["src"] == "vworld":
                notes.append(("※ 등고선: 브이월드 자료", 256))
            else:
                where = "일부(수치지형도를 넣지 않은 곳, '_추정' 레이어)" if len(chunks) > 1 else "전체"
                notes.append((f"※ 등고선(추정) {where}: " + APPROX_NOTE.split(" 출처:")[0], 1))
                notes.append(("   출처: " + APPROX_NOTE.split("출처: ")[1], 1))
                if contour <= 5:
                    notes.append(("   " + FINE_NOTE, 1))
        for i, (note, color) in enumerate(notes):
            msp.add_text(note, height=th, dxfattribs={"layer": "등고선표고", "style": "굴림체", "color": color}).set_placement(
                (x0, y0 - th * (2.5 + 1.6 * i)), align=ezdxf.enums.TextEntityAlignment.LEFT)
        if info is not None:
            info["contour_source"] = "+".join(dict.fromkeys(ch["src"] for ch in chunks)) or "none"
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8"), epsg, len(near)


def dxf_name(parcels: list[dict], epsg: int, radius: int) -> str:
    """'문혜리 산12 반경50미터-5186.dxf' / 여러 필지면 '문혜리 산12 외2필지 반경50미터-5186.dxf'."""
    first = (parcels[0].get("name") or parcels[0].get("jibun") or "필지") if parcels else "필지"
    first = re.sub(r'[\\/:*?"<>|]', "", first).strip() or "필지"
    more = f" 외{len(parcels) - 1}필지" if len(parcels) > 1 else ""
    return f"{first}{more}" + (f" 반경{radius}미터" if radius else "") + f"-{epsg}.dxf"


# ---------- 팝업 정보 → 엑셀 (필지별 한 줄) ----------
XLSX_COLS = ("순번", "필지", "주소", "우편번호", "지목", "면적(㎡)", "면적(ha)", "면적(평)", "면적 출처",
             "산림기능", "산지 구분", "나무지도", "소유구분", "관리기관", "PNU")
OWN_COL = XLSX_COLS.index("소유구분") + 1


FF_NODATA = "구분도 자료 없는 지역"


def stand_line(st) -> str:
    """나무지도 → '자작나무 74% (활엽수림·1영급·치수·소), …'"""
    out = []
    for x in st or []:
        det = "·".join(v for v in (x.get("임상"), x.get("영급"), x.get("경급"), x.get("밀도")) if v)
        out.append(f"{x.get('수종') or '?'}" + (f" {x['pct']}%" if x.get("pct", 100) < 100 else "") + (f" ({det})" if det else ""))
    return ", ".join(out)


def ff_text(list_) -> str:
    """[{main, sub, pct}] → '수원함양림 70% (부: 산지재해방지림), 산지재해방지림 30%'."""
    return ", ".join(f["main"] + (f" {f['pct']}%" if f.get("pct", 100) < 100 else "") + (f" (부: {f['sub']})" if f.get("sub") else "")
                     for f in (list_ or []))


def export_xlsx(parcels: list[dict]) -> bytes:
    """선택 필지 정보를 보기 좋은 표로: 제목 → 요약 → 머리줄 → 필지별 한 줄(줄무늬) → 합계. A4 가로 한 쪽 너비."""
    import datetime as dt
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    if not parcels:
        raise VWorldError("선택한 필지가 없습니다.")
    PINE, PINE_L, STRIPE, RULE, INK2 = "2E5A45", "DDE8DF", "F4F7F2", "C9D0C8", "4C5A52"
    OWN = {"국유": ("DCE8F4", "2D5C8A"), "공유": ("F3EAD3", "8A5E0E"), "사유": ("ECEFEA", "1F2A24")}
    F = "맑은 고딕"
    wb = Workbook()
    ws = wb.active
    ws.title = "필지정보"
    ws.sheet_view.showGridLines = False
    n = len(XLSX_COLS)
    last = get_column_letter(n)
    thin, hair = Side(style="thin", color=RULE), Side(style="hair", color=RULE)
    center, left, right = (Alignment(horizontal=h, vertical="center", wrap_text=True) for h in ("center", "left", "right"))

    # 제목·요약
    ws.merge_cells(f"A1:{last}1")
    ws["A1"] = "필지정보 조회"
    ws["A1"].font = Font(name=F, size=16, bold=True, color=PINE)
    ws["A1"].alignment = Alignment(vertical="center")
    ws.row_dimensions[1].height = 30
    tot = sum(float((p.get("area") or {}).get("m2") or 0) for p in parcels)
    kinds = {}
    for p in parcels:
        k = (p.get("owner") or {}).get("kind") or "미확인"
        kinds[k] = kinds.get(k, 0) + 1
    ws.merge_cells(f"A2:{last}2")
    ws["A2"] = (f"{len(parcels)}필지 · 합계 {tot / 10000:,.4f} ha ({tot:,.0f} ㎡ · {round(tot * 0.3025):,} 평) · "
                + " · ".join(f"{k} {v}" for k, v in kinds.items()) + f"    조회일 {dt.date.today():%Y-%m-%d}")
    ws["A2"].font = Font(name=F, size=10, color=INK2)
    ws.row_dimensions[2].height = 20
    ws.row_dimensions[3].height = 6

    H = 4
    for c, name in enumerate(XLSX_COLS, 1):
        cell = ws.cell(H, c, name)
        cell.font = Font(name=F, size=10, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=PINE)
        cell.alignment = center
        cell.border = Border(left=Side(style="thin", color=PINE), right=Side(style="thin", color=PINE))
    ws.row_dimensions[H].height = 24

    aligns = [center, left, left, center, center, right, right, right, center, left, left, left, center, center, center]
    fmts = [None, None, None, "@", None, "#,##0.##", "0.0000", "#,##0", None, None, None, None, None, None, "@"]
    for i, p in enumerate(parcels, 1):
        a = p.get("area") or {}
        o = p.get("owner") or {}
        own = o.get("kind", "") or ("조회 실패" if "토지소유" in (p.get("failed") or []) else "")
        vals = [i, p.get("name") or p.get("jibun", ""), p.get("addr", ""), p.get("zipcode", ""), p.get("jimok", ""),
                a.get("m2"), float(a["ha"]) if a.get("ha") else None, a.get("pyeong"), a.get("src", ""),
                FF_NODATA if p.get("forest_fn_nodata") else ff_text(p.get("forest_fn")), ", ".join(f + ("(추정)" if f == "준보전산지" and p.get("forest_guess") else "") for f in (p.get("forest") or [])),
                stand_line(p.get("stand")), own, o.get("agency", ""), p.get("pnu", "")]
        r = H + i
        fill = PatternFill("solid", fgColor=STRIPE) if i % 2 == 0 else None
        for c, v in enumerate(vals, 1):
            cell = ws.cell(r, c, v)
            cell.font = Font(name=F, size=10, bold=(c == 2), color=INK2 if c in (1, 9, n) else "1F2A24")
            cell.alignment = aligns[c - 1]
            cell.border = Border(bottom=hair)
            if fmts[c - 1]:
                cell.number_format = fmts[c - 1]
            if fill:
                cell.fill = fill
        oc = ws.cell(r, OWN_COL)
        hit = next((v for k, v in OWN.items() if own.startswith(k)), None)
        if hit:
            oc.fill = PatternFill("solid", fgColor=hit[0])
            oc.font = Font(name=F, size=10, bold=True, color=hit[1])
        elif own == "조회 실패":
            oc.font = Font(name=F, size=10, color="C7362C")
        ws.row_dimensions[r].height = 20

    T = H + len(parcels) + 1
    ws.merge_cells(start_row=T, start_column=1, end_row=T, end_column=5)
    ws.cell(T, 1, "합계")
    for c, v in ((6, round(tot, 2)), (7, round(tot / 10000, 4)), (8, round(tot * 0.3025))):
        ws.cell(T, c, v).number_format = fmts[c - 1]
    for c in range(1, n + 1):
        cell = ws.cell(T, c)
        cell.font = Font(name=F, size=10, bold=True, color=PINE)
        cell.fill = PatternFill("solid", fgColor=PINE_L)
        cell.alignment = center if c == 1 else aligns[c - 1]
        cell.border = Border(top=Side(style="medium", color=PINE), bottom=Side(style="medium", color=PINE))
    ws.row_dimensions[T].height = 24

    for col, w in zip(range(1, n + 1), (6, 15, 40, 9, 7, 12, 10, 10, 11, 30, 20, 30, 10, 12, 22)):
        ws.column_dimensions[get_column_letter(col)].width = w
    ws.freeze_panes = ws.cell(H + 1, 3)
    ws.auto_filter.ref = f"A{H}:{last}{H + len(parcels)}"
    ws.print_title_rows = f"{H}:{H}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.oddFooter.center.text = "&P / &N"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def xlsx_name(parcels: list[dict]) -> str:
    first = (parcels[0].get("name") or parcels[0].get("jibun") or "필지") if parcels else "필지"
    first = re.sub(r'[\\/:*?"<>|]', "", first).strip() or "필지"
    return first + (f" 외{len(parcels) - 1}필지" if len(parcels) > 1 else "") + " 필지정보.xlsx"


# ---------- 빠른 조회(경계만) + 상세(뒤이어) ----------
def basic(feature: dict, lon: float, lat: float) -> dict:
    """점 조회 결과만으로 곧바로 그릴 수 있는 정보. 상세는 detail() 로 따로."""
    props = feature.get("properties", {})
    pnu = props.get("pnu") or feature.get("id", "")
    with _lock:
        hit = _cache.get(pnu)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return dict(hit[1], point=[lon, lat], loaded=True)
    return {"pnu": pnu, "jibun": jibun_label(pnu, props.get("jibun", "")), "addr": props.get("addr", ""),
            "geometry": feature.get("geometry"), "point": [lon, lat], "loaded": False}


def basic_point(lon: float, lat: float, fetch=None) -> dict | None:
    fetch = fetch or _default_fetch()
    f = _feature_at(lon, lat, fetch)
    return basic(f, lon, lat) if f else None


def basic_search(q: str, fetch=None) -> dict | None:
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
    info = basic_point(lon, lat, fetch)
    if info is not None:
        a = items[0].get("address", {})
        info = dict(info, query=q, addr=a.get("parcel") or info.get("addr", ""))
        if not info.get("loaded"):
            info["zipcode"] = a.get("zipcode", "")
    return info


def detail(pnu: str, lon: float, lat: float, geometry: dict | None = None, fetch=None) -> dict:
    with _lock:
        hit = _cache.get(pnu)
    if hit and time.time() - hit[0] < CACHE_SEC:
        return dict(hit[1], point=[lon, lat], loaded=True)
    fetch = fetch or _default_fetch()
    info = build({"id": pnu, "properties": {"pnu": pnu}, "geometry": geometry}, _details(pnu, lon, lat, fetch), lon, lat, remote=False)
    info["loaded"] = True
    if info.get("forest_pending"):  # 산림청 정보조회는 화면이 forest() 로 뒤이어 (면적·소유는 먼저 보여 줌)
        with _lock:
            _partial[pnu] = info
            while len(_partial) > 200:
                _partial.pop(next(iter(_partial)))
    else:
        info.pop("forest_need", None)
        _remember(info)
    return info


_partial: dict[str, dict] = {}  # 산림청 정보조회를 기다리는 상세


def _remember(info: dict) -> None:
    if not info["failed"] and not info.get("forest_fn_nodata"):  # 산림기능을 못 찾은 결과는 기억하지 않음 (다음에 다시 물음)
        with _lock:
            _cache[info["pnu"]] = (time.time(), info)


def forest(pnu: str, geometry: dict | None = None, jimok: str = "") -> dict:
    """상세 뒤이어: 산림기능·나무지도(산림청 지도 정보조회). 화면에 합칠 칸만 돌려줌"""
    with _lock:
        base = _partial.pop(pnu, None)
    need = base.get("forest_need") if base else {"fn": bool(geometry), "stand": bool(geometry) and "임" in (jimok or "")}
    got = _remote_forest((base or {}).get("geometry") or geometry, need)
    keys = ("forest_fn", "forest_fn_nodata", "forest_fn_src", "stand")
    out = {k: got[k] for k in keys if k in got}
    if base:
        merged = dict(base, **out)
        merged["raw"] = dict(base.get("raw") or {}, **got["raw"])
        merged.pop("forest_pending", None)
        merged.pop("forest_need", None)
        _remember(merged)
    out["forest_pending"] = False
    out["errors"] = {k: v["error"] for k, v in got["raw"].items()}
    return out
