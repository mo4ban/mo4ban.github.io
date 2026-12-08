"""산림청 지도 정보조회(features.do) — 가짜 응답으로 필지 안 비율·주제도별 속성 읽기"""
import json

import pytest
from shapely.geometry import box

from boundary_mark import fgis_info as I
from boundary_mark.crs import transformer

X0, Y0 = 996300.0, 2016000.0  # 잠곡리 근처 (EPSG:5179)


def sm(poly, hole=None):
    """shapely → SuperMap 도형 꼴 (parts·partTopo·points)"""
    rings = [list(poly.exterior.coords)] + ([list(hole.exterior.coords)] if hole is not None else [])
    return {"parts": [len(r) for r in rings], "partTopo": [1] + ([-1] if hole is not None else []),
            "points": [{"x": x, "y": y} for r in rings for x, y in r], "type": "REGION", "id": 1}


def parcel_geo(x0, y0, w, h):
    t = transformer(I.EPSG, 4326)
    pts = [t.transform(x, y) for x, y in ((x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h), (x0, y0))]
    return {"type": "Polygon", "coordinates": [pts]}


def fake(theme_attrs):
    """서쪽 70m 는 도형 A, 동쪽은 도형 B (필지 100m × 100m)"""
    a = box(X0 - 500, Y0 - 500, X0 + 70, Y0 + 500)
    b = box(X0 + 70, Y0 - 500, X0 + 600, Y0 + 500)
    calls = []

    def post(body):
        calls.append(body)
        assert body["operation"] == "INTEGRATED_FOREST_MAP_INFO_SEARCH"
        g = body["geometry"]
        assert g["type"] == "POINT" and g["parts"] == [1]
        x = g["points"][0]["x"]
        attrs = theme_attrs[body["themeCode"]]
        shp, at = (a, attrs[0]) if x < X0 + 70 else (b, attrs[1])
        return {"result": {"features": [{"attributes": at, "geometry": sm(shp), "id": 1}], "totalCount": 1}, "success": True}
    return post, calls


def test_function_parcel_split():
    post, calls = fake({"FOREST_FUNCTION_MAP": [{"pf": "05", "eecf": "100.11", "rhf": "32.33"}, {"pf": "04"}]})
    r = I.functions(parcel_geo(X0, Y0, 100, 100), post)
    assert [(x["main"], x["pct"]) for x in r] == [("산림휴양림", 70), ("목재생산림", 30)]
    assert r[0]["scores"]["자연환경보전"] == "100.11"
    assert len(calls) == 2  # 도형 둘이면 두 번만 묻는다


def test_function_same_main_merged():
    """같은 주기능이 점수만 다른 도형 여러 개로 오면 한 줄로 (산림휴양림 79%·14%·7% 처럼 나뉘지 않게)"""
    post, _ = fake({"FOREST_FUNCTION_MAP": [{"pf": "05", "rhf": "30"}, {"pf": "05", "rhf": "40"}]})
    r = I.functions(parcel_geo(X0, Y0, 100, 100), post)
    assert [(x["main"], x["pct"]) for x in r] == [("산림휴양림", 100)]


def test_stand_attributes():
    st = {"koftrNm": "자작나무", "frtpNm": "활엽수림", "agclsNm": "1영급", "dmclsNm": "치수", "dnstNm": "소", "updateYear": "2024"}
    post, _ = fake({"FOREST_STAND_MAP": [st, dict(st, koftrNm="소나무", frtpNm="침엽수림")]})
    r = I.stands(parcel_geo(X0 + 20, Y0, 100, 100), post)
    assert r[0] == {"수종": "자작나무", "임상": "활엽수림", "영급": "1영급", "경급": "치수", "밀도": "소", "갱신": "2024", "pct": 50}
    assert r[1]["수종"] == "소나무"


def test_supermap_multipart_with_hole():
    outer, hole, other = box(0, 0, 100, 100), box(40, 40, 60, 60), box(200, 0, 250, 50)
    g = sm(outer, hole)
    g2 = sm(other)
    merged = {"parts": g["parts"][:1] + g2["parts"] + g["parts"][1:], "partTopo": [1, 1, -1],
              "points": g["points"][:5] + g2["points"] + g["points"][5:]}
    shp = I.to_shape(merged)
    # 실제 응답 꼴: [바깥, 바깥, 구멍] — 구멍은 그 구멍을 품은 바깥(첫째)에 붙는다
    assert shp.is_valid and abs(shp.area - (10000 - 400 + 2500)) < 1e-6


def test_failure_raises_and_bad_answer():
    with pytest.raises(I.FgisInfoError):
        I.ask(I.STAND, X0, Y0, lambda b: {"success": False})
    assert I.functions(None) is None


def test_body_shape_matches_site():
    b = I.body_for(I.FUNCTION, 1.5, 2.5)
    assert json.loads(json.dumps(b)) == {"themeCode": "FOREST_FUNCTION_MAP", "geometry": {"id": 0, "style": None, "parts": [1],
                                         "points": [{"x": 1.5, "y": 2.5}], "type": "POINT", "prjCoordSys": {"epsgCode": None}},
                                         "operation": "INTEGRATED_FOREST_MAP_INFO_SEARCH"}


def test_no_data_parcel_stops_after_two_misses():
    """나무지도 자료가 없는 곳(북쪽 끝 등): 도형 없는 답이 연달아 오면 여덟 번 다 묻지 않고 그만 (필지 조회가 느리던 원인)"""
    calls = []

    def post(body):
        calls.append(body)
        return {"result": {"features": [], "totalCount": 0}, "success": True}
    r = I.parcel(I.STAND, parcel_geo(X0, Y0, 100, 100), post)
    assert len(calls) == I.MAX_MISS and r == []
