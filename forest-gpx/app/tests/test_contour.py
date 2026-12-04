"""등고선: 가짜 표고 타일(동쪽으로 갈수록 높아지는 경사면)로 지도용 GeoJSON·DXF 등고선 확인."""
import io

import numpy as np
import pytest
from PIL import Image

from boundary_mark import contour as C
from boundary_mark import parcelinfo as P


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
    data, epsg, n = P.export_dxf([{"pnu": "1", "jibun": "산12", "geometry": SQ}], 50, lambda b, e: [], contour=5, get_tile=slope_tile)
    msp = ezdxf.read(io.StringIO(data.decode("utf-8"))).modelspace()
    main = msp.query('LWPOLYLINE[layer=="등고선"]')
    idx = msp.query('LWPOLYLINE[layer=="계곡선"]')
    assert len(main) >= 3 and len(idx) >= 1
    assert all(e.dxf.elevation % 25 == 0 for e in idx) and all(e.dxf.elevation % 5 == 0 and e.dxf.elevation % 25 for e in main)
    assert {e.dxf.text for e in msp.query('TEXT[layer=="등고선표고"]')} == {f"{e.dxf.elevation:g}" for e in idx}
    # 범위(선택 필지 + 50m) 안으로 잘렸다
    from shapely.geometry import LineString, shape
    from shapely.ops import transform

    from boundary_mark.crs import transformer
    t = transformer(4326, epsg)
    area = transform(lambda x, y, z=None: t.transform(x, y), shape(SQ)).buffer(50.5)
    assert all(area.contains(LineString(e.get_points("xy"))) for e in list(main) + list(idx))


def test_dxf_without_contours_and_bad_interval():
    import ezdxf
    data, _, _ = P.export_dxf([{"pnu": "1", "geometry": SQ}], 0, lambda b, e: [], contour=0, get_tile=lambda *a: 1 / 0)
    msp = ezdxf.read(io.StringIO(data.decode("utf-8"))).modelspace()
    assert not msp.query('LWPOLYLINE[layer=="등고선"]')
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
    assert c.get("/api/contour", params={"w": 127.0, "s": 38.0, "e": 127.1, "n": 38.1, "z": 9}).status_code == 400
