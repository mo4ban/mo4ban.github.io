import base64
import io
import json
import urllib.parse

import pytest
from PIL import Image

from boundary_mark import fgis as G
from boundary_mark.crs import transformer

LEFT, TOP = 1.3868861496770205e7, 4666869.2351654265  # 실제 산림청 지도 범위 (layers.json)
A, B = (61, 145, 64), (52, 101, 164)                   # 수원함양 / 목재생산 색 (시험용)


@pytest.fixture(autouse=True)
def fresh():
    G._state.clear()
    yield
    G._state.clear()


def icon(c):
    im = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    for x in range(2, 14):
        for y in range(2, 14):
            im.putpixel((x, y), (*c, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def fake_server(split_x, legend_in="legend", fail=False):
    """split_x(지도 좌표) 서쪽은 A색, 동쪽은 B색인 가짜 산림청 지도."""
    calls = []

    def fetch(url):
        calls.append(url)
        if fail:
            raise G.FgisError("산림청 지도 서버에 연결하지 못했습니다: 막힘")
        if url.endswith("TB_FGDI_CNMP.json"):
            return json.dumps({"name": "TB_FGDI_CNMP", "prjCoordSys": {"epsgCode": 3857}}).encode()
        if url.endswith("/layers.json"):
            lay = [{"queryable": False, "name": "TB_FGDI_CNMP", "bounds": {"left": LEFT, "top": TOP, "right": 1.46e7, "bottom": 3.9e6}}]
            if legend_in == "layers":
                lay[0]["theme"] = {"items": [{"caption": "수원함양", "style": {"fillForeColor": {"red": A[0], "green": A[1], "blue": A[2]}}},
                                             {"unique": "목재생산", "style": {"fillForeColor": {"red": B[0], "green": B[1], "blue": B[2]}}}]}
            return json.dumps(lay).encode()
        if "/legend.json" in url:
            if legend_in != "legend":
                raise G.FgisError("산림청 지도 서버 응답 404: 없음")
            return json.dumps({"layerLegends": [{"layerName": "TB_FGDI_CNMP", "legends": [
                {"label": "수원함양", "imageData": icon(A), "contentType": "png"},
                {"label": "목재생산", "imageData": icon(B), "contentType": "png"}]}]}).encode()
        if "/tileImage.png?" not in url:
            raise G.FgisError("산림청 지도 서버 응답 404: 없음")
        q = dict(urllib.parse.parse_qsl(url.split("?", 1)[1]))
        res = 0.0254 / (96 * float(q["scale"]))
        x, y = int(q["x"]), int(q["y"])
        im = Image.new("RGBA", (256, 256))
        for c in range(256):
            wx = LEFT + (x * 256 + c + 0.5) * res
            col = (*A, 255) if wx < split_x else (*B, 255)
            for r in range(256):
                im.putpixel((c, r), col)
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()
    return fetch, calls


def parcel_at(lon, lat, d=0.001):
    return {"type": "Polygon", "coordinates": [[[lon - d, lat - d], [lon + d, lat - d], [lon + d, lat + d], [lon - d, lat + d], [lon - d, lat - d]]]}


@pytest.mark.parametrize("where", ["legend", "layers"])
def test_lookup_reads_tile_colors(where):
    lon, lat = 127.33, 38.16
    t = transformer(4326, 3857)
    x0, _ = t.transform(lon - 0.001, lat)
    x1, _ = t.transform(lon + 0.001, lat)
    split = x0 + (x1 - x0) * 0.7  # 필지 서쪽 70% 가 수원함양
    fetch, calls = fake_server(split, where)
    r = G.lookup(parcel_at(lon, lat), fetch)
    assert [x["main"] for x in r] == ["수원함양림", "목재생산림"]
    assert abs(r[0]["pct"] - 70) <= 2 and abs(r[1]["pct"] - 30) <= 2
    n = len(calls)
    G.lookup(parcel_at(lon, lat), fetch)
    assert len(calls) == n  # 지도 정보·타일은 기억해 둔 것을 쓴다
    # 타일 주소가 산림청 지도 화면과 같은 꼴 (14단계 scale 값이 화면 주소와 같아야 함)
    assert abs(0.0254 / (96 * G.MERC0 / 2 ** 14) - 0.00002769163996099252) < 1e-15


def test_no_legend_is_reported():
    fetch, _ = fake_server(0, "none")
    with pytest.raises(G.FgisError, match="범례"):
        G.lookup(parcel_at(127.33, 38.16), fetch)


def test_backoff_after_failure():
    fetch, calls = fake_server(0, fail=True)
    with pytest.raises(G.FgisError):
        G.lookup(parcel_at(127.33, 38.16), fetch)
    assert G.lookup(parcel_at(127.33, 38.16), fetch) is None  # 잠시 다시 묻지 않는다
    assert len(calls) == 1


def test_test_report():
    fetch, _ = fake_server(0, fail=True)
    rep = G.test(fetch=fetch)
    assert rep["ok"] is False and any(s.startswith("실패") for s in rep["steps"])
    fetch, _ = fake_server(1e9)  # 전부 수원함양
    rep = G.test(fetch=fetch)
    assert rep["ok"] and rep["result"][0]["main"] == "수원함양림" and any("범례" in s for s in rep["steps"])


def test_no_legend_calibrates_from_pc_file(tmp_path, monkeypatch):
    """산림청이 범례를 막아 두면 PC 산림기능구분도의 기능을 아는 자리 색으로 짝을 만들고 저장해 둔다"""
    from boundary_mark import forestfn as F
    from tests.test_forestfn import make_zip
    monkeypatch.setenv("FORESTFN_DB", str(tmp_path / "ff.sqlite"))
    F._reset_cache()
    x0, y0 = 250000.0, 560000.0  # 수원함양림 (x0-500 ~ x0+70), 산지재해방지림 (x0+70 ~ x0+600)
    F.import_file(make_zip(tmp_path / "TB_FGDI_CNMP.zip", x0, y0))
    split = transformer(5186, 3857).transform(x0 + 70, y0)[0]  # 산림청 지도도 같은 자리에서 색이 바뀜
    fetch, _ = fake_server(split, "none")
    lon, lat = transformer(5186, 4326).transform(x0 - 300, y0)
    r = G.lookup(parcel_at(lon, lat, 0.0005), fetch)
    assert r[0]["main"] == "수원함양림" and r[0]["pct"] == 100
    saved = json.loads((tmp_path / "fgis_legend.json").read_text("utf-8"))
    assert dict((n, tuple(c)) for n, c in saved["legend"]) == {"수원함양림": A, "산지재해방지림": B}
    # 다음에는 파일 없이도 저장된 짝을 쓴다
    G._state.clear()
    monkeypatch.setenv("FORESTFN_DB", str(tmp_path / "none.sqlite"))
    F._reset_cache()
    lon2, lat2 = transformer(5186, 4326).transform(x0 + 300, y0)
    assert G.lookup(parcel_at(lon2, lat2, 0.0005), fetch)[0]["main"] == "산지재해방지림"
    F._reset_cache()


def test_calibrate_all_six_with_some_mismatch(tmp_path, monkeypatch):
    """기능 6개가 섞인 구분도 + 몇 곳은 산림청 지도와 다른 곳(자료 연도 차이) → 6색 모두 다수결로 짝"""
    import io as _io
    import shapefile
    from boundary_mark import forestfn as F
    from tests.test_forestfn import PRJ_5186
    names = list(F.NAMES)
    cols = [(52, 101, 164), (95, 245, 0), (255, 77, 196), (0, 64, 255), (255, 170, 0), (160, 32, 240)]
    x0, y0, W = 200000.0, 560000.0, 1000.0
    n = 48
    shp, shx, dbf = _io.BytesIO(), _io.BytesIO(), _io.BytesIO()
    w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYGON, encoding="cp949")
    w.field("MAIN_FNCTN", "C", 40)
    truth = []
    for i in range(n):
        x = x0 + i * W
        w.poly([[[x, y0], [x, y0 + W], [x + W, y0 + W], [x + W, y0], [x, y0]]])
        w.record(names[i % 6])
        c = cols[i % 6]
        if i in (6, 13):           # 두 곳은 지도 색이 다름 (목재생산림·수원함양림 자리)
            c = cols[(i + 1) % 6]
        truth.append(c)
    w.close()
    z = tmp_path / "TB_FGDI_CNMP.zip"
    import zipfile as _zf
    with _zf.ZipFile(z, "w") as zz:
        for ext, b in ((".shp", shp), (".shx", shx), (".dbf", dbf)):
            zz.writestr("TB_FGDI_CNMP_42" + ext, b.getvalue())
        zz.writestr("TB_FGDI_CNMP_42.prj", PRJ_5186)
    monkeypatch.setenv("FORESTFN_DB", str(tmp_path / "ff.sqlite"))
    F._reset_cache()
    F.import_file(z)
    t = transformer(5186, 3857)
    edges = [t.transform(x0 + i * W, y0 + W / 2)[0] for i in range(n + 1)]

    def fetch(url):
        if url.endswith("TB_FGDI_CNMP.json"):
            return json.dumps({"prjCoordSys": {"epsgCode": 3857}}).encode()
        if url.endswith("/layers.json"):
            return json.dumps([{"name": "TB_FGDI_CNMP", "bounds": {"left": LEFT, "top": TOP}}]).encode()
        if "/legend.json" in url:
            raise G.FgisError("산림청 지도 서버 응답 404: 없음")
        q = dict(urllib.parse.parse_qsl(url.split("?", 1)[1]))
        res = 0.0254 / (96 * float(q["scale"]))
        x = int(q["x"])
        im = Image.new("RGBA", (256, 256))
        for c in range(256):
            wx = LEFT + (x * 256 + c + 0.5) * res
            k = next((i for i in range(n) if edges[i] <= wx < edges[i + 1]), None)
            col = (*truth[k], 255) if k is not None else (0, 0, 0, 0)
            for r in range(256):
                im.putpixel((c, r), col)
        b = _io.BytesIO()
        im.save(b, "PNG")
        return b.getvalue()
    inf = G.info(fetch)
    assert dict(inf["legend"]) == dict(zip(names, cols))
    F._reset_cache()


def test_probe_reports_open_doors():
    """다른 입구 시험: WMS 점 조회가 기능 속성을 주면 ★ 로 표시, 막힌 곳은 '안 됨'"""
    def fetch(url):
        if url.endswith("/layers.json"):
            return json.dumps([{"name": "TB_FGDI_CNMP", "subLayers": {"layers": [{"name": "TB_FGDI_CNMP@fdms"}]}}]).encode()
        if "REQUEST=GetCapabilities" in url and "wms111" in url:
            return b"<WMT_MS_Capabilities><Layer><Name>TB_FGDI_CNMP</Name><Layer><Name>0.0</Name></Layer></Layer></WMT_MS_Capabilities>"
        if "REQUEST=GetFeatureInfo" in url and "text%2Fplain" in url:
            return "MAIN_FNCTN = 수원함양림; SUB_FNCTN = 산지재해방지림".encode()
        raise G.FgisError("산림청 지도 서버 응답 404: 없음")
    out = G.probe(127.33, 38.16, fetch)
    assert out[0] == "레이어 이름: TB_FGDI_CNMP, TB_FGDI_CNMP@fdms"
    assert any(s.startswith("WMS 1.1.1 목록: 됨") for s in out)
    assert any("★ 기능 속성 있음" in s and "수원함양림" in s for s in out)
    assert any(s.startswith("UTFGrid") and "안 됨" in s for s in out)
