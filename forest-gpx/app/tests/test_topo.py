"""수치지형도 등고선: 실제 국토정보플랫폼 파일 구조(도엽 zip 안 N3L_F0010000 SHP, NGI/NDA)를 흉내 낸 작은 자료로 넣기·찾기·DXF."""
import io
import zipfile

import ezdxf
import pytest
import shapefile
from shapely.geometry import Point

from boundary_mark import contour as C
from boundary_mark import parcelinfo as P
from boundary_mark import topo as T
from boundary_mark.crs import transformer

PRJ = ('PROJCS["Korea_2000_Central_Belt_2010",GEOGCS["GCS_Korea 2000",DATUM["D_Korea_2000",SPHEROID["GRS_1980",6378137,298.257222101]],'
       'PRIMEM["Greenwich",0],UNIT["Degree",0.017453292519943295]],PROJECTION["Transverse_Mercator"],PARAMETER["latitude_of_origin",38],'
       'PARAMETER["central_meridian",127],PARAMETER["scale_factor",1],PARAMETER["false_easting",200000],PARAMETER["false_northing",600000],UNIT["Meter",1]]')
X0, Y0 = transformer(4326, 5186).transform(127.35, 38.13)


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TOPO_DB", str(tmp_path / "topo.sqlite"))
    monkeypatch.setattr(C, "_vw_get", lambda p: (_ for _ in ()).throw(C.TileError(400, "키 없음")))
    monkeypatch.setattr(C, "CACHE", tmp_path / "tiles")
    C._FAIL["until"] = 0


def shp_sheet(prefix, x0, y0, size, step, base=100.0, spots=()):
    """도엽 하나: 동서로 뻗은 등고선 (북쪽으로 step m 마다 1m씩 높아짐) + 표고점 + 도엽 범위 레이어."""
    out = {}

    def write(name, kind, fields, rows):
        shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
        w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=kind, encoding="euc-kr")
        for f in fields:
            w.field(*f)
        for geom, rec in rows:
            if kind == shapefile.POINT:
                w.point(*geom)
            else:
                (w.line if kind == shapefile.POLYLINE else w.poly)(geom)
            w.record(*rec)
        w.close()
        for ext, b in ((".shp", shp), (".shx", shx), (".dbf", dbf)):
            out[name + ext] = b.getvalue()
        out[name + ".prj"] = PRJ.encode()
        out[name + ".cpg"] = b"EUC-KR"
    rows = []
    for i in range(0, int(size / step) + 1):
        y = y0 + i * step
        h = base + i
        rows.append(([[[x0, y], [x0 + size, y]]], ["계곡선" if h % 25 == 0 else "주곡선", h, f"U{i}"]))
    write(prefix + "L_F0010000", shapefile.POLYLINE, [("구분", "C", 254), ("등고수치", "N", 16, 4), ("UFID", "C", 254)], rows)
    write(prefix + "P_F0020000", shapefile.POINT, [("수치", "N", 16, 4), ("UFID", "C", 254)], [((x, y), [h, "P"]) for x, y, h in spots])
    write(prefix + "A_G0010000", shapefile.POLYGON, [("명칭", "C", 254)],
          [([[[x0, y0], [x0, y0 + size], [x0 + size, y0 + size], [x0 + size, y0], [x0, y0]]], ["철원군"])])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in out.items():
            z.writestr(k, v)
    return buf.getvalue()


def bundle(path, sheets):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in sheets.items():
            z.writestr(name + ".zip", data)
    return path


def test_import_find_and_priority(tmp_path):
    z5 = bundle(tmp_path / "2MAP5000_SHP_강원_철원군.zip", {"38714045": shp_sheet("N3", X0 - 1000, Y0 - 1000, 2000, 5, spots=[(X0 + 10, Y0 + 10, 222.5)])})
    st = T.import_file(z5)
    assert st["added"] == 1 and st["scales"][0]["scale"] == 5000 and st["scales"][0]["sheets"] == 1
    f = T.find(Point(X0, Y0).buffer(100), 5186, 5)
    assert f["rest"] is None and len(f["parts"]) == 1
    part = f["parts"][0]
    assert part["scale"] == 5000 and part["sheets"] == ["38714045"]
    assert [lv for lv, _ in part["lines"]] == [285.0, 290.0, 295.0, 300.0, 305.0, 310.0, 315.0]  # 5m 간격만
    assert part["points"] and part["points"][0][2] == 222.5
    # 1:1,000 을 일부에 넣으면 그 자리는 1:1,000 이 먼저
    z1 = bundle(tmp_path / "2MAP1000_SHP_강원_철원군.zip", {"387131080": shp_sheet("N1", X0 - 50, Y0 - 50, 100, 1, base=500)})
    T.import_file(z1)
    f = T.find(Point(X0, Y0).buffer(100), 5186, 5)
    assert [p["scale"] for p in f["parts"]] == [1000, 5000]
    assert f["parts"][0]["cover"].area == pytest.approx(100 * 100, rel=0.02)
    # 같은 도엽을 다시 넣으면 바뀐다 (늘어나지 않음)
    T.import_file(z5)
    assert {s["scale"]: s["sheets"] for s in T.status()["scales"]} == {1000: 1, 5000: 1}


def test_outside_sheets_is_rest(tmp_path):
    T.import_file(bundle(tmp_path / "2MAP5000_SHP_x.zip", {"38714045": shp_sheet("N3", X0, Y0, 500, 5)}))
    f = T.find(Point(X0, Y0).buffer(100), 5186, 5)
    assert len(f["parts"]) == 1 and f["rest"] is not None and f["rest"].area == pytest.approx(Point(0, 0).buffer(100).area * 0.75, rel=0.05)


NGI = """<LAYER_START>
$LAYER_ID
1
$END
$LAYER_NAME
"F0010000"
$END
<HEADER>
$GEOMETRIC_METADATA
MASK(LINESTRING,POINT)
DIM(2)
BOUND({x0:.3f}, {y0:.3f}, {x1:.3f}, {y1:.3f})
$END
<END>
<DATA>
$RECORD 7
LINESTRING
3
{x0:.3f} {ya:.3f}
{xm:.3f} {ya:.3f}
{x1:.3f} {ya:.3f}
LINEGATTR(1)
$RECORD 8
LINESTRING
2
{x0:.3f} {yb:.3f}
{x1:.3f} {yb:.3f}
LINEGATTR(1)
<END>
<LAYER_END>
<LAYER_START>
$LAYER_ID
2
$END
$LAYER_NAME
"F0020000"
$END
<HEADER>
$GEOMETRIC_METADATA
MASK(POINT)
DIM(2)
BOUND({x0:.3f}, {y0:.3f}, {x1:.3f}, {y1:.3f})
$END
<END>
<DATA>
$RECORD 3
POINT
{xm:.3f} {ym:.3f}
SYMBOLGATTR(0)
<END>
<LAYER_END>
"""
NDA = """<LAYER_START>
$LAYER_NAME
"F0010000"
$END
<HEADER>
$ASPATIAL_FIELD_DEF
ATTRIB("ID",NUMERIC, 9, 0, TRUE)
ATTRIB("구분",STRING, 256, 0, TRUE)
ATTRIB("등고수치",NUMERIC, 9, 3, TRUE)
ATTRIB("UFID",STRING, 256, 0, TRUE)
$END
<END>
<DATA>
$RECORD 7
7, "주곡선",     26.000, "U7"
$RECORD 8
8, "주곡선",     28.000, "U8"
<END>
<LAYER_END>
<LAYER_START>
$LAYER_NAME
"F0020000"
$END
<HEADER>
$ASPATIAL_FIELD_DEF
ATTRIB("ID",NUMERIC, 9, 0, TRUE)
ATTRIB("수치",NUMERIC, 9, 3, TRUE)
ATTRIB("UFID",STRING, 256, 0, TRUE)
$END
<END>
<DATA>
$RECORD 3
3,     29.680, "P3"
<END>
<LAYER_END>
"""


def test_ngi(tmp_path):
    x0, y0 = X0 - 300, Y0 - 300
    v = dict(x0=x0, y0=y0, x1=x0 + 600, y1=y0 + 600, xm=x0 + 300, ym=y0 + 300, ya=y0 + 250, yb=y0 + 350)
    z = tmp_path / "2MAP2500_NGI.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("3870236G.ngi", NGI.format(**v).encode("cp949"))
        zf.writestr("3870236G.nda", NDA.encode("cp949"))
    st = T.import_file(z)
    assert st["scales"] == [{"scale": 2500, "sheets": 1, "date_from": st["scales"][0]["date_from"], "date_to": st["scales"][0]["date_to"], "lines": 2}]
    f = T.find(Point(X0, Y0).buffer(200), 5186, 2)
    lv = dict(f["parts"][0]["lines"])
    assert sorted(lv) == [26.0, 28.0]
    y26 = lv[26.0][0].coords[0][1]
    assert y26 == pytest.approx(Y0 - 50, abs=0.01)  # 좌표계(중부원점 5186)가 맞게 들어갔다
    assert f["parts"][0]["points"][0][2] == pytest.approx(29.68)


def test_dxf_uses_topo_and_marks_estimate(tmp_path):
    T.import_file(bundle(tmp_path / "2MAP5000_SHP.zip", {"38714045": shp_sheet("N3", X0 - 1000, Y0 - 100, 2000, 5, base=50, spots=[(X0 + 5, Y0 + 5, 61.2)])}))
    lon, lat = transformer(5186, 4326).transform(X0, Y0)
    d = 0.001
    sq = {"type": "Polygon", "coordinates": [[[lon, lat], [lon + d, lat], [lon + d, lat + d], [lon, lat + d], [lon, lat]]]}
    from tests.test_contour import slope_tile
    info = {}
    data, epsg, _ = P.export_dxf([{"pnu": "1", "jibun": "산1", "geometry": sq}], 300, lambda b, e: [], contour=5, get_tile=slope_tile, info=info)
    msp = ezdxf.read(io.StringIO(data.decode("utf-8"))).modelspace()
    assert info["contour_source"] == "topo+dem"  # 도엽 밖(북쪽)은 추정
    assert msp.query('LWPOLYLINE[layer=="등고선"]') and msp.query('LWPOLYLINE[layer=="등고선_추정"]')
    assert msp.query('POINT[layer=="표고점"]') and "61.2" in [e.dxf.text for e in msp.query('TEXT[layer=="표고점"]')]
    notes = [e.dxf.text for e in msp.query("TEXT") if e.dxf.text.startswith("※")]
    assert notes[0].startswith("※ 등고선: 수치지형도 1:5,000") and notes[1].startswith("※ 등고선(추정) 일부")


def test_map_geojson_sources(tmp_path):
    T.import_file(bundle(tmp_path / "2MAP5000_SHP.zip", {"38714045": shp_sheet("N3", X0 - 3000, Y0 - 3000, 6000, 5)}))
    lon, lat = transformer(5186, 4326).transform(X0, Y0)
    g = C.geojson((lon - 0.003, lat - 0.002, lon + 0.003, lat + 0.002), 16, get_tile=lambda *a: 1 / 0)
    assert g["source"] == "topo" and g["topo_only"] and not g["approx"] and g["features"]
    assert all(f["properties"]["src"] == "topo" for f in g["features"]) and "수치지형도 1:5,000" in g["attribution"]


def test_endpoints(tmp_path):
    import time

    from fastapi.testclient import TestClient

    from boundary_mark import server
    c = TestClient(server.app)
    z = bundle(tmp_path / "2MAP5000_SHP_강원.zip", {"38714045": shp_sheet("N3", X0, Y0, 300, 5)})
    with open(z, "rb") as f1:
        r = c.post("/api/topo/import", files=[("files", ("2MAP5000_SHP_강원.zip", f1.read(), "application/zip"))])
    assert r.status_code == 200
    for _ in range(100):
        st = c.get("/api/topo/status").json()
        if not st["building"]:
            break
        time.sleep(0.05)
    assert st["ready"] and st["scales"][0]["sheets"] == 1 and not st["error"]
    assert c.post("/api/topo/import", files=[("files", ("a.txt", b"x", "text/plain"))]).status_code == 400
    assert c.post("/api/topo/clear").json() == {"ok": True}
    assert c.get("/api/topo/status").json()["ready"] is False
