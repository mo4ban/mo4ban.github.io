"""산림기능구분도 넣기·찾기·갱신 확인 (pyshp 로 만든 작은 시험 SHP, cp949, EPSG:5186)."""
import io
import zipfile

import pytest
import shapefile

from boundary_mark import forestfn as F
from boundary_mark.crs import transformer

PRJ_5186 = ('PROJCS["Korea_2000_Korea_Central_Belt_2010",GEOGCS["GCS_Korea_2000",DATUM["D_Korea_2000",SPHEROID["GRS_1980",6378137.0,298.257222101]],'
            'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],PARAMETER["False_Easting",200000.0],'
            'PARAMETER["False_Northing",600000.0],PARAMETER["Central_Meridian",127.0],PARAMETER["Scale_Factor",1.0],PARAMETER["Latitude_Of_Origin",38.0],UNIT["Meter",1.0]]')


def make_zip(path, x0, y0, nested=False):
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYGON, encoding="cp949")
    w.field("OBJECTID", "N", 10)
    w.field("FRFNC_NM", "C", 40)   # 주기능
    w.field("SUB_FNC", "C", 40)    # 부기능
    w.field("AREA_HA", "N", 12, 4)
    # 왼쪽 70m: 수원함양림, 오른쪽 30m: 산지재해방지림 (100m × 100m 필지 기준)
    w.poly([[[x0 - 500, y0 - 500], [x0 - 500, y0 + 500], [x0 + 70, y0 + 500], [x0 + 70, y0 - 500], [x0 - 500, y0 - 500]]])
    w.record(1, "수원함양림", "산지재해방지림", 1.0)
    w.poly([[[x0 + 70, y0 - 500], [x0 + 70, y0 + 500], [x0 + 600, y0 + 500], [x0 + 600, y0 - 500], [x0 + 70, y0 - 500]]])
    w.record(2, "산지재해방지림", "", 1.0)
    w.poly([[[x0 + 5000, y0], [x0 + 5000, y0 + 10], [x0 + 5010, y0 + 10], [x0 + 5000, y0]]])
    w.record(3, "목재생산림", "", 0.1)
    w.close()
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        for ext, b in ((".shp", shp), (".shx", shx), (".dbf", dbf)):
            z.writestr("TB_FGDI_CNMP_42" + ext, b.getvalue())
        z.writestr("TB_FGDI_CNMP_42.prj", PRJ_5186)
        z.writestr("TB_FGDI_CNMP_42.cpg", "CP949")
    if nested:
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("강원.zip", inner.getvalue())
    else:
        path.write_bytes(inner.getvalue())
    return path


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = tmp_path / "ff.sqlite"
    monkeypatch.setenv("FORESTFN_DB", str(p))
    F._reset_cache()
    yield p
    F._reset_cache()


def parcel(x0, y0):
    back = transformer(5186, 4326)
    pts = [back.transform(x, y) for x, y in ((x0, y0), (x0 + 100, y0), (x0 + 100, y0 + 100), (x0, y0 + 100), (x0, y0))]
    return {"type": "Polygon", "coordinates": [pts]}


@pytest.mark.parametrize("nested", [False, True])
def test_import_and_lookup(tmp_path, db, nested):
    x0, y0 = 250000.0, 560000.0
    seen = []
    st = F.import_file(make_zip(tmp_path / "TB_FGDI_CNMP.zip", x0, y0, nested), progress=lambda f, msg=None: seen.append(f))
    assert st["ready"] and st["count"] == 3 and st["epsg"] == 5186 and seen[-1] == 1.0
    assert st["fields"][0]["main"] == "FRFNC_NM" and st["fields"][0]["sub"] == "SUB_FNC"
    r = F.lookup(parcel(x0, y0))
    assert r == [{"main": "수원함양림", "sub": "산지재해방지림", "pct": 70}, {"main": "산지재해방지림", "sub": "", "pct": 30}]
    assert F.lookup_ex(parcel(x0, y0))[1] is False
    assert F.lookup_ex(parcel(x0 + 1000, y0)) == ([], False)   # 겹치는 건 없지만 둘레에 자료 있음 → '해당 없음'
    assert F.lookup_ex(parcel(x0 - 3000, y0)) == ([], True)    # 1km 안에 도형 하나 없음 → '자료 없는 지역'


def test_no_data(db):
    assert F.lookup(parcel(250000, 560000)) is None
    assert F.status()["ready"] is False


def test_bad_zip(tmp_path, db):
    p = tmp_path / "x.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("readme.txt", "x")
    with pytest.raises(F.ForestFnError, match="SHP"):
        F.import_file(p)


def test_page_dates_and_update(tmp_path, db):
    html = "<table><tr><th>등록일</th><td>2021-03-02</td></tr><tr><th>수정일</th><td>2025.11.20</td></tr></table>"
    assert F.page_dates(html) == ["2021-03-02", "2025-11-20"]
    F.import_file(make_zip(tmp_path / "a.zip", 250000, 560000))
    st = F.status()
    r = F.check_update(lambda url: html.replace("2025.11.20", "2099.01.01"))
    assert r["ok"] and r["latest"] == "2099-01-01" and r["newer"] and r["file_date"] == st["file_date"]
    assert F.check_update(lambda url: html)["newer"] is False
    assert F.check_update(lambda url: "<p>없음</p>")["ok"] is False


def test_detail_includes_forest_fn(tmp_path, db):
    from boundary_mark import parcelinfo as P
    from tests.test_parcelinfo import fake
    x0, y0 = 250000.0, 560000.0
    F.import_file(make_zip(tmp_path / "a.zip", x0, y0))
    P._cache.clear()
    d = P.detail("4278025326200120000", 127.0, 38.0, parcel(x0, y0), fake())
    assert d["forest_fn"][0]["main"] == "수원함양림"


def test_import_endpoint(tmp_path, db, monkeypatch):
    import time

    from fastapi.testclient import TestClient

    from boundary_mark import server
    monkeypatch.setattr(server.Path, "home", classmethod(lambda cls: tmp_path))
    c = TestClient(server.app)
    z = make_zip(tmp_path / "TB_FGDI_CNMP.zip", 250000, 560000).read_bytes()
    assert c.post("/api/forestfn/import", files={"file": ("x.txt", b"x")}).status_code == 400
    assert c.post("/api/forestfn/import", files={"file": ("TB_FGDI_CNMP.zip", z)}).json()["started"]
    for _ in range(100):
        st = c.get("/api/forestfn/status").json()
        if not st["building"]:
            break
        time.sleep(0.05)
    assert st["ready"] and st["count"] == 3 and st["error"] == "" and st["source"] == "TB_FGDI_CNMP.zip"


PRJ_5179 = ('PROJCS["Korea_2000_Korea_Unified_Coordinate_System",GEOGCS["GCS_Korea_2000",DATUM["D_Korea_2000",SPHEROID["GRS_1980",6378137.0,298.257222101]],'
            'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],PARAMETER["False_Easting",1000000.0],'
            'PARAMETER["False_Northing",2000000.0],PARAMETER["Central_Meridian",127.5],PARAMETER["Scale_Factor",0.9996],PARAMETER["Latitude_Of_Origin",38.0],UNIT["Meter",1.0]]')


def test_real_layout(tmp_path, db):
    """실제 브이월드 TB_FGDI_CNMP (2022-08-22): UTM-K(5179), MAIN_FNCTN/SUB_FNCTN, '림' 없는 이름, .cpg 없음, .shp.xml 수정일."""
    x0, y0 = transformer(4326, 5179).transform(127.30, 38.15)
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYGON, encoding="cp949")
    for f in ("SYS_ID_NO", "MNT_PRD_GR", "QWT_CLT_GR"):
        w.field(f, "N", 18)
    w.field("MAIN_FNCTN", "C", 20)
    w.field("SUB_FNCTN", "C", 20)
    w.field("HECTARES", "N", 19, 3)
    w.poly([[[x0 - 500, y0 - 500], [x0 - 500, y0 + 500], [x0 + 70, y0 + 500], [x0 + 70, y0 - 500], [x0 - 500, y0 - 500]]])
    w.record(1, 3, 2, "산림재해방지", "목재생산", 57.0)
    w.poly([[[x0 + 70, y0 - 500], [x0 + 70, y0 + 500], [x0 + 600, y0 + 500], [x0 + 600, y0 - 500], [x0 + 70, y0 - 500]]])
    w.record(2, 2, 2, "자연환경보전", "산림휴양", 53.0)
    w.close()
    z = tmp_path / "TB_FGDI_CNMP.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for ext, b in ((".shp", shp), (".shx", shx), (".dbf", dbf)):
            zf.writestr("TB_FGDI_CNMP" + ext, b.getvalue())
        zf.writestr("TB_FGDI_CNMP.prj", PRJ_5179)
        zf.writestr("TB_FGDI_CNMP.shp.xml", "<metadata><Esri><CreaDate>20220225</CreaDate><ModDate>20220822</ModDate></Esri></metadata>")
    st = F.import_file(z)
    assert st["epsg"] == 5179 and st["file_date"] == "2022-08-22" and st["count"] == 2
    assert st["fields"][0]["main"] == "MAIN_FNCTN" and st["fields"][0]["sub"] == "SUB_FNCTN"
    back = transformer(5179, 4326)
    pts = [back.transform(x, y) for x, y in ((x0, y0), (x0 + 100, y0), (x0 + 100, y0 + 100), (x0, y0 + 100), (x0, y0))]
    r = F.lookup({"type": "Polygon", "coordinates": [pts]})
    assert r == [{"main": "산지재해방지림", "sub": "목재생산림", "pct": 70}, {"main": "자연환경보전림", "sub": "산림휴양림", "pct": 30}]
    assert not list(tmp_path.glob("forestfn_*"))  # 푼 파일은 지운다


def test_norm_fn():
    assert [F.norm_fn(v) for v in ("목재생산", "산림재해방지", "수원함양림", "", None, "0")] == ["목재생산림", "산지재해방지림", "수원함양림", "", "", ""]
