"""폰 웹 전체 메뉴 (조회만) — /api/m/..."""
import io
import time
from pathlib import Path

import pytest

from conftest import login


def _design_bytes() -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "원가계산서"
    ws.append(["공사명", "2026 시험 숲가꾸기사업"])
    ws.append([])
    ws.append(["비목", "", "구분", "금액", "구성비", "비고"])
    rows = [("순공사원가", "재료비", "재료비", 1_000_000), ("", "노무비", "직접노무비", 5_000_000),
            ("", "", "간접노무비", 500_000), ("", "", "노무비계", 5_500_000), ("", "경비", "산재보험료", 200_000),
            ("", "", "고용보험료", 50_000), ("", "", "기타경비", 250_000), ("", "", "경비계", 500_000),
            ("", "", "순공사원가계", 7_000_000), ("일반관리비", "", "일반관리비", 420_000), ("이윤", "", "이윤", 580_000),
            ("총원가", "", "총원가", 8_000_000), ("부가가치세", "", "부가가치세", 800_000), ("도급액", "", "도급액", 8_800_000)]
    for a, b, c, amt in rows:
        ws.append([a, b, c, amt, "", ""])
    ws2 = wb.create_sheet("필지조서")
    ws2.append(["소재지", "지번", "지목", "지적면적(㎡)", "사업면적(ha)", "소유자"])
    ws2.append(["시험리", "산12-3", "임", 12000, 0.55, "홍길동"])
    ws2.append(["", "산13", "임", 9000, 0.7, "철원군"])
    ws2.append(["", "산99", "임", 5000, 0.10, "김철수"])
    ws2.append(["합계", "", "", 26000, 1.35, ""])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _project(c, h, **kw):
    body = {"name": "시험 사업", "year": 2026, **kw}
    r = c.post("/api/projects", json=body, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _upload(c, h, pid, name, data, kind):
    r = c.post(f"/api/projects/{pid}/files", headers=h, data={"kind": kind}, files={"file": (name, data)})
    assert r.status_code == 200, r.text
    return r.json()


def _wait_done(c, h, pid):
    for _ in range(100):
        r = c.get(f"/api/m/analysis/{pid}", headers=h)
        assert r.status_code == 200, r.text
        j = r.json()
        if j["state"] in ("done", "failed"):
            return j
        time.sleep(0.05)
    raise AssertionError("설계서 읽기가 끝나지 않음")


def test_analysis_needs_login(env):
    c, _ = env
    assert c.get("/api/m/analysis/x").status_code == 401


def test_analysis_without_design_file(env):
    c, _ = env
    h = login(c)
    pid = _project(c, h)
    r = c.get(f"/api/m/analysis/{pid}", headers=h)
    assert r.status_code == 404 and "설계서" in r.json()["detail"]


def test_analysis_reads_design_and_computes_profit(env):
    c, _ = env
    h = login(c)
    pid = _project(c, h, links={"bid": {"amount": "7920000"}})
    _upload(c, h, pid, "설계서.xlsx", _design_bytes(), "설계서")
    j = _wait_done(c, h, pid)
    assert j["state"] == "done", j
    book = j["design"]["book"]
    assert book["project"] == "2026 시험 숲가꾸기사업" and book["contract"] == 8_800_000
    assert [p["jibun"] for p in book["parcels"]] == ["산12-3", "산13", "산99"]
    assert book["parcels"][0]["owner"] == "홍길동"
    assert j["award_amount"] == 7_920_000  # 사업에 연결된 낙찰금액을 기본으로
    r = c.post(f"/api/m/analysis/{pid}/analyze", headers=h,
               json={"award_amount": 7_920_000, "use": {"material": 90, "labor": 80, "expense": 100, "overhead": 0, "profit": 0}})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["supply_applied"] == 7_200_000 and res["spend"] == 5_220_000 and res["profit"] == 1_980_000
    ex = c.get(f"/api/m/analysis/{pid}/extras", headers=h).json()
    assert {"works", "equipment", "notes"} <= set(ex)
    assert c.get(f"/api/m/analysis/{pid}/photos", headers=h).json() == {"photos": []}
    pr = c.get("/api/m/presets", headers=h).json()
    assert "보통" in pr["presets"] and pr["fallback"]


def test_analysis_rereads_when_design_changes(env):
    c, _ = env
    h = login(c)
    pid = _project(c, h)
    f = _upload(c, h, pid, "설계서.xlsx", _design_bytes(), "설계서")
    assert _wait_done(c, h, pid)["state"] == "done"
    c.delete(f"/api/projects/{pid}/files/{f['id']}", headers=h)
    assert c.get(f"/api/m/analysis/{pid}", headers=h).status_code == 404


def test_analysis_photo_name_cannot_escape(env):
    c, _ = env
    h = login(c)
    pid = _project(c, h)
    _upload(c, h, pid, "설계서.xlsx", _design_bytes(), "설계서")
    _wait_done(c, h, pid)
    r = c.get(f"/api/m/analysis/{pid}/photo/..%2F..%2Fapp.db", headers=h)
    assert r.status_code == 404


# =========================== 필지 ===========================
@pytest.fixture()
def fake_vworld(monkeypatch):
    """브이월드·산림청 대신 (바깥에 나가지 않음)"""
    from app import suite
    suite.ensure()
    import forest_suite.parcelinfo as pi
    import forest_suite.tiles as tl
    calls = []
    geom = {"type": "Polygon", "coordinates": [[[127.3, 38.2], [127.31, 38.2], [127.31, 38.21], [127.3, 38.2]]]}
    monkeypatch.setattr(pi, "basic_search", lambda q: {"pnu": "4278025021100240003", "jibun": "산24-3", "addr": "신철원리 산24-3",
                                                      "geometry": geom, "point": [127.305, 38.205], "loaded": False} if "24-3" in q else None)
    monkeypatch.setattr(pi, "basic_point", lambda lon, lat: None)
    monkeypatch.setattr(pi, "detail", lambda pnu, lon, lat, g=None: {"pnu": pnu, "loaded": True, "area": {"m2": 43306, "ha": 4.3306},
                                                                     "forest_need": {"fn": True}, "failed": []})
    monkeypatch.setattr(pi, "forest", lambda pnu, g=None, jimok="": {"forest_fn": [{"main": "목재생산림", "pct": 100}], "forest_pending": False})

    def tile(z, x, y, labels=False):
        calls.append((z, x, y, labels))
        return b"\x89PNG-fake", "image/png"
    monkeypatch.setattr(tl, "cadastral_tile", tile)
    return calls


def test_parcel_search_needs_login(env):
    c, _ = env
    assert c.get("/api/m/parcel/search", params={"q": "산24-3"}).status_code == 401


def test_parcel_search_and_detail(env, fake_vworld):
    c, _ = env
    h = login(c)
    r = c.get("/api/m/parcel/search", params={"q": "신철원리 산24-3"}, headers=h)
    assert r.status_code == 200 and r.json()["jibun"] == "산24-3"
    assert c.get("/api/m/parcel/search", params={"q": "없는곳 1"}, headers=h).status_code == 404
    assert c.get("/api/m/parcel/at", params={"lon": 127.3, "lat": 38.2}, headers=h).status_code == 404
    d = c.post("/api/m/parcel/detail", json={"pnu": "4278025021100240003", "lon": 127.305, "lat": 38.205}, headers=h).json()
    assert d["area"]["ha"] == 4.3306 and "forest_need" not in d
    f = c.post("/api/m/parcel/forest", json={"pnu": "4278025021100240003"}, headers=h).json()
    assert f["forest_fn"][0]["main"] == "목재생산림"


def test_tiles_need_tile_key(env, fake_vworld):
    c, _ = env
    assert c.get("/api/m/tiles/cadastral/16/55000/25000").status_code == 401
    assert c.get("/api/m/tiles/cadastral/16/55000/25000", params={"k": "틀린열쇠"}).status_code == 401
    h = login(c)
    k = c.get("/api/m/tilekey", headers=h).json()["k"]
    assert len(k) >= 32
    r = c.get("/api/m/tiles/cadastral/16/55000/25000", params={"k": k, "labels": 1})
    assert r.status_code == 200 and r.content == b"\x89PNG-fake" and r.headers["content-type"] == "image/png"
    assert fake_vworld == [(16, 55000, 25000, True)]
    assert c.get("/api/m/tiles/fgis/nope/16/1/1", params={"k": k}).status_code == 404


def test_tile_key_expires(env, monkeypatch):
    c, _ = env
    h = login(c)
    from app import mweb
    k = c.get("/api/m/tilekey", headers=h).json()["k"]
    monkeypatch.setattr(mweb.time, "time", lambda: 10 ** 12)
    assert c.get("/api/m/tiles/cadastral/16/1/1", params={"k": k}).status_code == 401


def test_vworld_key_shared_with_worker_map(env):
    c, tmp = env
    from app import config, suite
    (config.STATE_DIR / "vworld.key").write_text("ABCD-1234\nexample.com\n", "utf-8")
    h = login(c)
    c.get("/api/m/tilekey", headers=h)
    import os
    from pathlib import Path
    assert (Path(os.environ["FOREST_CONF"]) / "vworld.key").read_text("utf-8") == "ABCD-1234\nexample.com\n"


# =========================== PC 에서 그린 것 (보기만) ===========================
def _fc(n=1):
    return {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"fx_type": "line", "color": "#ff0000"},
                                                      "geometry": {"type": "LineString", "coordinates": [[127.3, 38.2], [127.31, 38.21]]}}] * n}


def test_sketch_put_list_get(env):
    c, _ = env
    h = login(c)
    assert c.get("/api/m/sketches", headers=h).json() == {"sketches": []}
    r = c.put("/api/m/sketches", headers=h, json={"name": "신철원리 작업로", "geojson": _fc()})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    # 같은 이름으로 다시 올리면 바꿔 씀
    sid2 = c.put("/api/m/sketches", headers=h, json={"name": "신철원리 작업로", "geojson": _fc(2)}).json()["id"]
    assert sid2 == sid
    ls = c.get("/api/m/sketches", headers=h).json()["sketches"]
    assert [x["name"] for x in ls] == ["신철원리 작업로"] and ls[0]["features"] == 2 and ls[0]["by"]
    got = c.get(f"/api/m/sketches/{sid}", headers=h).json()
    assert len(got["features"]) == 2
    assert c.delete(f"/api/m/sketches/{sid}", headers=h).status_code == 200
    assert c.get(f"/api/m/sketches/{sid}", headers=h).status_code == 404


def test_sketch_rejects_bad_input(env):
    c, _ = env
    h = login(c)
    assert c.put("/api/m/sketches", headers=h, json={"name": "", "geojson": _fc()}).status_code == 422
    assert c.put("/api/m/sketches", headers=h, json={"name": "x", "geojson": {"type": "Point"}}).status_code == 400
    assert c.get("/api/m/sketches/..%2Fapp", headers=h).status_code == 404
    assert c.get("/api/m/sketches").status_code == 401


def test_admin_drawing_tile_with_tile_key(env):
    from test_drawings import PNG, new_drawing, put_tiles
    c, _ = env
    h = login(c)
    pid = _project(c, h)
    did = new_drawing(c, h, pid)
    assert put_tiles(c, h, did).status_code == 200
    assert c.get(f"/api/m/drawings/{did}/t/19/1/2.png", params={"v": 1}).status_code == 401
    k = c.get("/api/m/tilekey", headers=h).json()["k"]
    r = c.get(f"/api/m/drawings/{did}/t/19/1/2.png", params={"v": 1, "k": k})
    assert r.status_code == 200 and r.content == PNG
    assert c.get(f"/api/m/drawings/{did}/t/19/1/3.png", params={"v": 1, "k": k}).status_code == 404


# =========================== 입찰 ===========================
def test_bids_search_uses_g2b_site(env, monkeypatch):
    from app import suite
    suite.ensure()
    import forest_suite.g2b_site as gs
    got = {}

    def fake(q, days, region, industry, kinds, org):
        got.update(q=q, days=days, region=region, kinds=kinds)
        return {"bids": [{"bid_no": "R26BK1", "bid_ord": "000", "name": "철원 숲가꾸기", "close": "2026/12/30 11:00", "award": None}],
                "steps": [], "region": None}
    monkeypatch.setattr(gs, "search", fake)
    c, _ = env
    assert c.get("/api/m/bids", params={"q": "숲가꾸기"}).status_code == 401
    h = login(c)
    r = c.get("/api/m/bids", params={"q": "숲가꾸기", "days": 30, "region": "강원특별자치도 철원군"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["bids"][0]["name"] == "철원 숲가꾸기"
    assert got == {"q": "숲가꾸기", "days": 30, "region": "강원특별자치도 철원군", "kinds": ("cnstwk", "servc")}
    assert c.get("/api/m/bids", params={"kind": "물품"}, headers=h).status_code == 400
    assert c.get("/api/m/bids", params={"days": 999}, headers=h).status_code == 422


def test_bids_site_error_without_key(env, monkeypatch):
    from app import suite
    suite.ensure()
    import forest_suite.g2b_site as gs
    import forest_suite.koneps as kn

    def boom(*a, **k):
        raise gs.SiteError("나라장터 응답 없음")
    monkeypatch.setattr(gs, "search", boom)
    monkeypatch.setattr(kn, "load_key", lambda: None)
    c, _ = env
    h = login(c)
    r = c.get("/api/m/bids", params={"q": "숲"}, headers=h)
    assert r.status_code == 502 and "나라장터" in r.json()["detail"]


def test_regions(env):
    c, _ = env
    h = login(c)
    rs = c.get("/api/m/regions", headers=h).json()
    assert any(x["name"] == "강원특별자치도 철원군" for x in rs)


def test_phone_page_allows_blob_images(env):
    """사업분석 사진·파일은 로그인 토큰으로 받아 blob 으로 보여 줌 → /m 에서만 blob: 그림 허용"""
    c, _ = env
    assert "blob:" in c.get("/m/").headers["Content-Security-Policy"]
    assert "blob:" not in c.get("/api/health").headers["Content-Security-Policy"]


def test_phone_draws_sketch_shapes_with_pc_code(env):
    """PC 통합조회 화살표·진입로 표지를 폰에서도 같은 모양으로: PC 그림 코드(drawshapes.js)를 그대로 씀"""
    c, _ = env
    repo = Path(__file__).resolve().parents[2]
    pc = (repo / "app" / "web" / "drawshapes.js").read_bytes()
    assert (repo / "server" / "app" / "m" / "drawshapes.js").read_bytes() == pc, "app/web/drawshapes.js 를 server/app/m 으로 다시 복사"
    assert c.get("/m/drawshapes.js").status_code == 200
    html = c.get("/m/").text
    assert html.index("/m/drawshapes.js") < html.index("/m/mparcels.js")
