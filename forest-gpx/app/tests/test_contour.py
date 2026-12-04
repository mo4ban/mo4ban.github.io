"""등고선: 가짜 표고 타일(동쪽으로 갈수록 높아지는 경사면)로 지도용 GeoJSON·DXF 등고선 확인."""
import io

import numpy as np
import pytest
from PIL import Image

from boundary_mark import contour as C
from boundary_mark import parcelinfo as P


@pytest.fixture(autouse=True)
def no_vworld(tmp_path, monkeypatch):
    """기본: 브이월드 등고선 없음 (키 없음과 같음) → 추정 등고선."""
    def nokey(params):
        raise C.TileError(400, "브이월드 키가 없습니다")
    monkeypatch.setattr(C, "_vw_get", nokey)
    monkeypatch.setattr(C, "CACHE", tmp_path / "tiles")
    monkeypatch.setenv("TOPO_DB", str(tmp_path / "topo.sqlite"))  # 수치지형도 없음
    C._FAIL["until"] = 0


def slope_tile(z, x, y):
    """표고 = 100 + 경도 기준 동쪽으로 1km 에 약 100m (Terrarium 인코딩)."""
    px = (np.arange(256) + 0.5) / 256 + x
    lon = C._lon(px, z)
    h = 100 + (lon - 127.0) * 8800.0  # 경도 0.01° ≈ 880m → 88m
    h = np.tile(h, (256, 1))
    v = h + 32768
    r = np.floor(v / 256)
    g = np.floor(v - r * 256)
    b = np.round((v - r * 256 - g) * 256)
    img = np.stack([r, g, b], axis=-1).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(img, "RGB").save(buf, "PNG")
    return buf.getvalue()


def test_decode_roundtrip():
    h = C._decode(slope_tile(14, 13981, 6300))
    assert h.shape == (256, 256) and abs(h[0, 1] - h[0, 0]) < 2


def test_geojson_levels():
    g = C.geojson((127.000, 38.000, 127.005, 38.004), 16, get_tile=slope_tile)
    assert g["interval"] == 5
    levels = [f["properties"]["elev"] for f in g["features"]]
    assert levels == sorted(levels) and 95 <= levels[0] <= 110 and 140 <= levels[-1] <= 145
    assert all(np.diff(levels) == 5)
    assert [f["properties"]["index"] for f in g["features"] if f["properties"]["elev"] % 25 == 0] == [True] * sum(1 for v in levels if v % 25 == 0)
    assert C.map_interval(13) == 50 and C.map_interval(14) == 20 and C.map_interval(17) == 5


def test_too_wide():
    with pytest.raises(C.ContourError, match="넓습니다"):
        C.geojson((126.0, 37.0, 128.0, 38.5), 14, get_tile=slope_tile)
    with pytest.raises(C.ContourError, match="확대"):
        C.geojson((127.0, 38.0, 127.1, 38.1), 10, get_tile=slope_tile)


SQ = {"type": "Polygon", "coordinates": [[[127.001, 38.001], [127.003, 38.001], [127.003, 38.003], [127.001, 38.003], [127.001, 38.001]]]}


def test_dxf_with_contours():
    import ezdxf
    data, epsg, n = P.export_dxf([{"pnu": "1", "jibun": "산12", "geometry": SQ}], 100, lambda b, e: [], contour=5, get_tile=slope_tile)
    msp = ezdxf.read(io.StringIO(data.decode("utf-8"))).modelspace()
    main = msp.query('LWPOLYLINE[layer=="등고선_추정"]')
    idx = msp.query('LWPOLYLINE[layer=="계곡선_추정"]')
    assert not msp.query('LWPOLYLINE[layer=="등고선"]')
    assert len(main) >= 3 and len(idx) >= 1
    assert all(e.dxf.elevation % 25 == 0 for e in idx) and all(e.dxf.elevation % 5 == 0 and e.dxf.elevation % 25 for e in main)
    texts = [e.dxf.text for e in msp.query('TEXT[layer=="등고선표고"]')]
    assert {t for t in texts if not t.startswith(("※", " "))} == {f"{e.dxf.elevation:g}" for e in idx}
    assert [t for t in texts if t.startswith("※")] == ["※ 등고선(추정) 전체: " + C.APPROX_NOTE.split(" 출처:")[0]]
    assert any("SRTM" in t for t in texts) and any(C.FINE_NOTE in t for t in texts)
    # 범위(선택 필지 + 100m) 안으로 잘렸다
    from shapely.geometry import LineString, shape
    from shapely.ops import transform

    from boundary_mark.crs import transformer
    t = transformer(4326, epsg)
    area = transform(lambda x, y, z=None: t.transform(x, y), shape(SQ)).buffer(100.5)
    assert all(area.contains(LineString(e.get_points("xy"))) for e in list(main) + list(idx))


def test_dxf_without_contours_and_bad_interval():
    import ezdxf
    data, _, _ = P.export_dxf([{"pnu": "1", "geometry": SQ}], 0, lambda b, e: [], contour=0, get_tile=lambda *a: 1 / 0)
    msp = ezdxf.read(io.StringIO(data.decode("utf-8"))).modelspace()
    assert not msp.query('LWPOLYLINE[layer=="등고선_추정"]')
    from boundary_mark.vworld import VWorldError
    with pytest.raises(VWorldError, match="등고선 간격"):
        P.export_dxf([{"pnu": "1", "geometry": SQ}], 0, lambda b, e: [], contour=7)


def test_contour_endpoint(monkeypatch):
    from fastapi.testclient import TestClient

    from boundary_mark import server
    monkeypatch.setattr(C, "_get_tile", slope_tile)
    c = TestClient(server.app)
    r = c.get("/api/contour", params={"w": 127.0, "s": 38.0, "e": 127.005, "n": 38.004, "z": 15})
    assert r.status_code == 200 and r.json()["interval"] == 10 and r.json()["features"]
    assert r.json()["approx"] is True and "정확하지 않을 수 있습니다" in r.json()["note"] and "SRTM" in r.json()["attribution"]
    assert c.get("/api/contour", params={"w": 127.0, "s": 38.0, "e": 127.1, "n": 38.1, "z": 9}).status_code == 400


CAPS = """<?xml version="1.0"?><wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs"><FeatureTypeList>
<FeatureType><Name>lp_pa_cbnd_bubun</Name><Title>연속지적도</Title></FeatureType>
<FeatureType><Name>lt_l_contour</Name><Title>등고선</Title></FeatureType></FeatureTypeList></wfs:WFS_Capabilities>"""
SCHEMA = """<xsd:schema xmlns:xsd="http://www.w3.org/2001/XMLSchema"><xsd:complexType><xsd:sequence>
<xsd:element name="gid" type="xsd:int"/><xsd:element name="ag_geom" type="gml:MultiLineStringPropertyType"/>
<xsd:element name="cont_val" type="xsd:double"/></xsd:sequence></xsd:complexType></xsd:schema>"""


def fake_vw(lines_for_bbox):
    calls = []

    def get(params):
        calls.append(params)
        if params["request"] == "GetCapabilities":
            return CAPS.encode("utf-8")
        if params["request"] == "DescribeFeatureType":
            return SCHEMA.encode("utf-8")
        import json
        feats = [{"type": "Feature", "properties": {"gid": i, "cont_val": lv},
                  "geometry": {"type": "MultiLineString", "coordinates": [[list(C._merc(*p)) for p in pts]]}}
                 for i, (lv, pts) in enumerate(lines_for_bbox)]
        return json.dumps({"type": "FeatureCollection", "features": feats}).encode()
    get.calls = calls
    return get


def test_vworld_layer_found_and_cached(tmp_path):
    get = fake_vw([])
    f = C.vw_layer(get, cache=tmp_path / "c.json")
    assert f == {"layer": "lt_l_contour", "title": "등고선", "field": "cont_val"}
    assert C.vw_layer(lambda p: 1 / 0, cache=tmp_path / "c.json") == f  # 오늘은 다시 묻지 않음


def test_vworld_lines_preferred():
    ls = [(100.0, [(127.001, 38.001), (127.004, 38.003)]), (105.0, [(127.001, 38.0015), (127.004, 38.0035)]),
          (110.0, [(127.001, 38.002), (127.004, 38.004)])]
    g = C.geojson((127.0, 38.0, 127.005, 38.005), 15, get_tile=lambda *a: 1 / 0, vw_get=fake_vw(ls))
    assert g["source"] == "vworld" and g["approx"] is False and g["note"] == ""
    assert [f["properties"]["elev"] for f in g["features"]] == [100.0, 110.0]  # 10m 간격만
    c = g["features"][0]["geometry"]["coordinates"][0][0]
    assert c == pytest.approx([127.001, 38.001], abs=1e-6)


def test_vworld_empty_falls_back_to_dem():
    g = C.geojson((127.0, 38.0, 127.005, 38.004), 16, get_tile=slope_tile, vw_get=fake_vw([]))
    assert g["source"] == "dem" and g["approx"] is True and g["features"]


def test_dxf_vworld_note():
    import ezdxf
    ls = [(100.0, [(127.0005, 38.002), (127.0035, 38.002)])]
    info = {}
    data, _, _ = P.export_dxf([{"pnu": "1", "geometry": SQ}], 0, lambda b, e: [], contour=5, get_tile=lambda *a: 1 / 0,
                              info=info, vw_get=fake_vw(ls))
    msp = ezdxf.read(io.StringIO(data.decode("utf-8"))).modelspace()
    assert info["contour_source"] == "vworld"
    assert "※ 등고선: 브이월드 자료" in [e.dxf.text for e in msp.query("TEXT")]
    assert len(msp.query('LWPOLYLINE[layer=="계곡선"]')) == 1


def test_fit_zoom_keeps_tile_limit():
    wide = (127.0, 37.9, 127.25, 38.05)  # 넓은 화면 + 둘레
    z = C._fit_zoom(wide, 14)
    assert z < 14
    x0, y0 = C._tile_xy(wide[0], wide[3], z)
    x1, y1 = C._tile_xy(wide[2], wide[1], z)
    assert (int(x1) - int(x0) + 1) * (int(y1) - int(y0) + 1) <= C.MAX_TILES
    assert C._fit_zoom((127.0, 38.0, 127.01, 38.01), 14) == 14
