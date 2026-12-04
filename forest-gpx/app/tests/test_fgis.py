import json

import pytest

from boundary_mark import fgis as G
from boundary_mark.crs import transformer


@pytest.fixture(autouse=True)
def fresh():
    G._state.clear()
    yield
    G._state.clear()


def fake_server(x0, y0, fields=("SMID", "MAIN_FNCTN", "SUB_FNCTN"), fail=False):
    calls = []

    def fetch(url, body):
        calls.append((url, body))
        if fail:
            raise G.FgisError("산림청 지도 서버에 연결하지 못했습니다: 막힘")
        if url.endswith("TB_FGDI_CNMP.json"):
            return json.dumps({"name": "TB_FGDI_CNMP", "prjCoordSys": {"epsgCode": 5179}}).encode()
        if url.endswith("/layers.json"):
            return json.dumps([{"name": "TB_FGDI_CNMP", "subLayers": {"layers": [
                {"name": "TB_FGDI_CNMP@FDMS", "datasetInfo": {"name": "TB_FGDI_CNMP"}}]}}]).encode()
        assert "queryResults" in url and body["queryParameters"]["queryParams"][0]["name"] == "TB_FGDI_CNMP@FDMS"
        assert body["geometry"]["type"] == "REGION"

        def sq(a, b, c, d):
            return {"type": "REGION", "parts": [5], "points": [{"x": a, "y": b}, {"x": c, "y": b}, {"x": c, "y": d}, {"x": a, "y": d}, {"x": a, "y": b}]}
        feats = [{"fieldNames": list(fields), "fieldValues": ["1", "수원함양", "산림재해방지"], "geometry": sq(x0 - 500, y0 - 500, x0 + 70, y0 + 500)},
                 {"fieldNames": list(fields), "fieldValues": ["2", "목재생산", "0"], "geometry": sq(x0 + 70, y0 - 500, x0 + 600, y0 + 500)}]
        return json.dumps({"totalCount": 2, "recordsets": [{"datasetName": "TB_FGDI_CNMP@FDMS", "fields": list(fields), "features": feats}]}).encode()
    return fetch, calls


def parcel(x0, y0):
    back = transformer(5179, 4326)
    pts = [back.transform(x, y) for x, y in ((x0, y0), (x0 + 100, y0), (x0 + 100, y0 + 100), (x0, y0 + 100), (x0, y0))]
    return {"type": "Polygon", "coordinates": [pts]}


def test_lookup_from_server():
    x0, y0 = 985000.0, 2016000.0
    fetch, calls = fake_server(x0, y0)
    r = G.lookup(parcel(x0, y0), fetch)
    assert r == [{"main": "목재생산림", "sub": "", "pct": 30}, {"main": "수원함양림", "sub": "산지재해방지림", "pct": 70}][::-1]
    G.lookup(parcel(x0, y0), fetch)
    assert sum(1 for u, _ in calls if u.endswith("layers.json")) == 1  # 지도 정보는 한 번만


def test_hole_ring():
    from shapely.geometry import Polygon
    g = G._shape({"parts": [5, 5], "points": [{"x": x, "y": y} for x, y in [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0), (2, 2), (4, 2), (4, 4), (2, 4), (2, 2)]]})
    assert g.area == pytest.approx(96)
    assert G._region(Polygon([(0, 0), (1, 0), (1, 1), (0, 0)]))["parts"] == [4]


def test_backoff_after_failure():
    fetch, calls = fake_server(0, 0, fail=True)
    with pytest.raises(G.FgisError):
        G.lookup(parcel(985000, 2016000), fetch)
    assert G.lookup(parcel(985000, 2016000), fetch) is None  # 잠시 다시 묻지 않는다
    assert len(calls) == 1


def test_test_report():
    fetch, _ = fake_server(0, 0, fail=True)
    rep = G.test(fetch=fetch)
    assert rep["ok"] is False and "실패" in rep["steps"][-1]


def test_other_layer_list_shape_and_retry():
    x0, y0 = 985000.0, 2016000.0
    base, _ = fake_server(x0, y0)
    tried = []

    def fetch(url, body):
        if url.endswith("/layers.json"):  # 다른 모양: 안쪽 깊이, 'subLayers' 없이
            return json.dumps({"content": {"items": [{"title": "구분도", "detail": {"name": "TB_FGDI_CNMP@FGIS"}}, {"name": "배경"}]}}).encode()
        if "queryResults" in url:
            name = body["queryParameters"]["queryParams"][0]["name"]
            tried.append(name)
            if name != "TB_FGDI_CNMP@FDMS":
                return json.dumps({"succeed": False, "error": {"code": 400, "errorMsg": "layer not found"}}).encode()
        return base(url, body)
    r = G.lookup(parcel(x0, y0), fetch)
    assert r and r[0]["main"] == "수원함양림"
    assert tried[0] == "TB_FGDI_CNMP@FGIS" and G._state["layer"] == "TB_FGDI_CNMP@FDMS"
