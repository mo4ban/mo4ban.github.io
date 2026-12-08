"""산림청 산림공간정보서비스(map.forest.go.kr) '통합 산림지도 정보조회'로 필지 안 숲 속성을 정확히 읽기.

산림청 화면이 지도를 누를 때 쓰는 주소(features.do)에 같은 꼴로 묻는다:
  POST /forest/gis/supermap/features.do  {"themeCode": 주제도, "geometry": 점(EPSG:5179), "operation": "INTEGRATED_FOREST_MAP_INFO_SEARCH"}
→ 그 점이 들어 있는 도형 하나(속성 + 경계).

필지 안 비율: 필지 안 한 점을 묻고, 돌아온 도형을 필지에서 빼고, 남은 곳 가운데 점을 다시 묻기를 반복 (도형 경계로 면적을 계산).
"""
from __future__ import annotations

import http.cookiejar
import json
import threading
import time
import urllib.error
import urllib.request

HOME = "https://map.forest.go.kr/forest/"
URL = "https://map.forest.go.kr/forest/gis/supermap/features.do"
OPERATION = "INTEGRATED_FOREST_MAP_INFO_SEARCH"
EPSG = 5179
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) forest-suite"
LABEL = "산림청 지도 정보조회"
MAX_ASK = 8        # 필지 하나에 묻는 최대 횟수
MIN_LEFT = 0.02    # 남은 면적이 필지의 2% 아래면 그만
MAX_MISS = 2       # 연달아 이만큼 도형이 없으면 그만
BACKOFF = 600

# 주제도 이름 (산림청 화면 정보조회 창의 체크 항목)
STAND = "FOREST_STAND_MAP"   # 나무지도(대축척 임상도)
FUNCTION = "FOREST_FUNCTION_MAP"  # 산림기능구분도
# 산림기능 주기능 번호(pf) — 산림청 화면 범례 순서. 잠곡리 산138 자리 pf 05 = 지도 노랑(산림휴양)으로 확인
PF = {"01": "수원함양림", "02": "산지재해방지림", "03": "자연환경보전림", "04": "목재생산림", "05": "산림휴양림", "06": "생활환경보전림"}
# 기능별 평가 점수 칸 (응답 그대로, 참고용)
SCORE = {"wrcf": "수원함양", "fdmf": "산지재해방지", "eecf": "자연환경보전", "frcf": "목재생산", "rhf": "산림휴양", "uef": "생활환경보전"}

_lock = threading.Lock()
_state: dict = {}


class FgisInfoError(RuntimeError):
    pass


def _opener():
    with _lock:
        if "opener" not in _state:
            _state["opener"] = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            _state["warm"] = False
        return _state["opener"]


def _default_post(body: dict) -> dict:
    """산림청 화면과 같은 머리글로 묻는다. 처음 한 번은 첫 화면을 열어 접속 쿠키를 받는다."""
    op = _opener()
    head = {"User-Agent": UA, "Referer": HOME, "Origin": "https://map.forest.go.kr", "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01"}
    for attempt in (0, 1):
        try:
            if not _state.get("warm"):
                op.open(urllib.request.Request(HOME, headers={"User-Agent": UA}), timeout=10).read()
                _state["warm"] = True
            req = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST",
                                         headers=dict(head, **{"Content-Type": "application/json; charset=UTF-8"}))
            with op.open(req, timeout=10) as r:
                raw = r.read()
            try:
                return json.loads(raw.decode("utf-8-sig"))
            except ValueError:
                if attempt == 0:  # 접속이 끊겨 첫 화면(HTML)이 왔을 수 있음 → 쿠키 다시 받기
                    _state["warm"] = False
                    continue
                raise FgisInfoError("산림청 지도 정보조회가 알 수 없는 답을 했습니다: " + raw[:150].decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if attempt == 0 and e.code in (401, 403, 440):
                _state["warm"] = False
                continue
            raise FgisInfoError(f"산림청 지도 정보조회 응답 {e.code}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise FgisInfoError(f"산림청 지도 정보조회에 연결하지 못했습니다: {getattr(e, 'reason', e)}") from e
    raise FgisInfoError("산림청 지도 정보조회 실패")


def body_for(theme: str, x: float, y: float) -> dict:
    """산림청 화면이 보내는 것과 같은 꼴 (EPSG:5179 점)."""
    return {"themeCode": theme,
            "geometry": {"id": 0, "style": None, "parts": [1], "points": [{"x": x, "y": y}],
                         "type": "POINT", "prjCoordSys": {"epsgCode": None}},
            "operation": OPERATION}


def to_shape(g: dict):
    """SuperMap 도형(parts·partTopo·points) → shapely. partTopo 1 = 바깥, -1 = 구멍."""
    from shapely.geometry import MultiPolygon, Polygon
    pts = [(p["x"], p["y"]) for p in g.get("points") or []]
    parts = g.get("parts") or [len(pts)]
    topo = g.get("partTopo") or [1] * len(parts)
    rings, i = [], 0
    for n, tp in zip(parts, topo + [1] * (len(parts) - len(topo))):
        ring = pts[i:i + n]
        i += n
        if len(ring) >= 3:
            rings.append((tp, ring))
    outers = [[r, []] for tp, r in rings if tp >= 0] or [[rings[0][1], []]]
    for tp, ring in rings:
        if tp < 0:  # 구멍은 그 구멍을 품은 바깥 고리에 붙인다
            inside = next((o for o in outers if Polygon(o[0]).contains(Polygon(ring).representative_point())), outers[-1])
            inside[1].append(ring)
    shp = [Polygon(o, h) for o, h in outers]
    out = shp[0] if len(shp) == 1 else MultiPolygon(shp)
    return out if out.is_valid else out.buffer(0)


def ask(theme: str, x: float, y: float, post=None) -> list[tuple[dict, object]]:
    """한 점 → [(속성, 도형)]"""
    r = (post or _default_post)(body_for(theme, x, y))
    if not isinstance(r, dict) or r.get("success") is False:
        raise FgisInfoError("산림청 지도 정보조회 실패: " + json.dumps(r, ensure_ascii=False)[:150])
    out = []
    for f in ((r.get("result") or {}).get("features") or []):
        try:
            out.append((f.get("attributes") or {}, to_shape(f.get("geometry") or {})))
        except Exception:
            out.append((f.get("attributes") or {}, None))
    return out


def parcel(theme: str, geometry: dict | None, post=None) -> list[dict] | None:
    """필지(경위도 GeoJSON) 안 주제도 도형들 → [{attrs, pct}] (면적 큰 순). 연결이 안 되면 잠시 쉬고 None."""
    if not geometry:
        return None
    if post is None and time.time() < _state.get("fail_until", 0):
        return None
    from shapely.geometry import shape
    from shapely.ops import transform

    from .crs import transformer
    t = transformer(4326, EPSG)
    g = transform(lambda x, y, z=None: t.transform(x, y), shape(geometry))
    if not g.is_valid:
        g = g.buffer(0)
    total = g.area or 1
    left = g
    got: dict = {}  # 속성 묶음 → 면적
    seen_shapes = []
    miss = 0
    try:
        for _ in range(MAX_ASK):
            if miss >= MAX_MISS:  # 연달아 도형이 없으면 그 필지엔 자료가 없는 것 (나무지도가 없는 북쪽 끝 등) → 그만
                break
            if left.is_empty or left.area / total < MIN_LEFT:
                break
            piece = max(getattr(left, "geoms", [left]), key=lambda p: p.area)
            pt = piece.representative_point()
            feats = ask(theme, pt.x, pt.y, post)
            hit = None
            for attrs, shp in feats:
                if shp is not None and shp.buffer(0.5).contains(pt):
                    hit = (attrs, shp)
                    break
            if hit is None and feats:
                hit = feats[0]
            if hit is None or hit[1] is None:  # 그 점에 도형 없음 (숲 아님 등) → 그 둘레만 빼고 계속
                left = left.difference(pt.buffer(max(5.0, (piece.area ** 0.5) / 4)))
                miss += 1
                continue
            miss = 0
            attrs, shp = hit
            if any(shp.equals(s) for s in seen_shapes):  # 같은 도형이 또 오면 더 묻지 않음
                left = left.difference(pt.buffer(5.0))
                continue
            seen_shapes.append(shp)
            a = shp.intersection(g).area
            key = json.dumps(attrs, ensure_ascii=False, sort_keys=True)
            got[key] = got.get(key, 0) + a
            left = left.difference(shp.buffer(0.5))
    except FgisInfoError:
        if post is None:
            _state["fail_until"] = time.time() + BACKOFF
        raise
    out = [{"attrs": json.loads(k), "pct": round(a / total * 100)} for k, a in sorted(got.items(), key=lambda kv: -kv[1])]
    return [o for o in out if o["pct"] >= 1] or out[:1]


def stand_text(a: dict) -> dict:
    """나무지도 속성 → 보기 좋은 이름"""
    return {"수종": a.get("koftrNm", ""), "임상": a.get("frtpNm", ""), "영급": a.get("agclsNm", ""),
            "경급": a.get("dmclsNm", ""), "밀도": a.get("dnstNm", ""), "갱신": a.get("updateYear", "")}


def stands(geometry: dict | None, post=None) -> list[dict] | None:
    """필지 안 나무지도 → [{수종, 임상, 영급, 경급, 밀도, 갱신, pct}]"""
    r = parcel(STAND, geometry, post)
    if r is None:
        return None
    return [dict(stand_text(x["attrs"]), pct=x["pct"]) for x in r]


def functions(geometry: dict | None, post=None) -> list[dict] | None:
    """필지 안 산림기능 → [{main, sub, pct, scores}] (forestfn.lookup 과 같은 모양, 부기능은 응답에 없어 비움)"""
    r = parcel(FUNCTION, geometry, post)
    if r is None:
        return None
    out = []
    for x in r:
        a = x["attrs"]
        code = str(a.get("pf") or "").zfill(2)
        main = PF.get(code, f"기능코드 {code}" if a.get("pf") else "")
        if not main:
            continue
        sc = {v: a[k] for k, v in SCORE.items() if a.get(k) not in (None, "")}
        same = next((o for o in out if o["main"] == main), None)
        if same:  # 같은 기능이 도형 여러 개로 오면(점수만 다름) 하나로 합침
            same["pct"] += x["pct"]
        else:
            out.append({"main": main, "sub": "", "pct": x["pct"], "scores": sc})
    return sorted(out, key=lambda o: -o["pct"])
