"""통합 프로그램 ↔ NAS 산림사업 서버 (실제 서버를 이 PC 에 띄워 끝까지 시험)"""
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[2] / "server"


@pytest.fixture(scope="module")
def nas(tmp_path_factory):
    uvicorn = pytest.importorskip("uvicorn")
    tmp = tmp_path_factory.mktemp("nas")
    sys.path.insert(0, str(SERVER_DIR))
    saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "app" or k.startswith("app.")}
    try:
        import os
        os.environ["ADMIN_PASSWORD"] = "admin-pass-123"
        from app import config, main  # 서버 쪽 app 패키지
        config.FILES_ROOT, config.STATE_DIR = tmp / "files", tmp / "state"
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        srv = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="warning"))
        th = threading.Thread(target=srv.run, daemon=True)
        th.start()
        for _ in range(100):
            if srv.started:
                break
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}", tmp
        srv.should_exit = True
        th.join(5)
    finally:
        os.environ.pop("ADMIN_PASSWORD", None)
        sys.path.remove(str(SERVER_DIR))
        for k in [k for k in sys.modules if k == "app" or k.startswith("app.")]:
            del sys.modules[k]
        sys.modules.update(saved)


@pytest.fixture()
def fs(tmp_path, monkeypatch):
    from boundary_mark import forest_server
    monkeypatch.setattr(forest_server, "CONF", tmp_path / "forest_server.json")
    return forest_server


def test_login_projects_files(nas, fs):
    url, tmp = nas
    with pytest.raises(fs.ServerError):
        fs.login(url, "admin", "wrong-pass-1")
    st = fs.login(url + "/api/health", "admin", "admin-pass-123")
    assert st["logged_in"] and "admin-pass-123" not in fs.CONF.read_text(encoding="utf-8")
    p = fs.create({"name": "2026년 산불예방숲가꾸기 (신철원 외 1지구)", "year": 2026, "region": "철원군"})
    with pytest.raises(fs.ServerError) as e:
        fs.create({"name": "2026 산불예방 숲가꾸기(신철원외1지구)", "year": 2026})
    assert e.value.status == 409 and e.value.detail["similar"][0]["id"] == p["id"]
    assert fs.match("산불예방숲가꾸기 신철원외1지구")[0]["id"] == p["id"]
    up = fs.upload(p["id"], "경계.gpx", "<gpx/>".encode(), kind="경계", source="경계추출")
    assert (tmp / "files" / p["folder"] / "경계" / "경계.gpx").read_bytes() == b"<gpx/>"
    data, _ = fs.download(p["id"], up["id"])
    assert data == b"<gpx/>"
    p2 = fs.get(p["id"])
    assert p2["files"] == 1
    fs.update(p["id"], {"rev": p2["rev"], "status": "준공"})
    with pytest.raises(fs.ServerError) as e:
        fs.update(p["id"], {"rev": p2["rev"], "memo": "예전 화면"})
    assert e.value.status == 409 and e.value.detail["project"]["status"] == "준공"
    assert [x["id"] for x in fs.projects(year=2026)["items"]] == [p["id"]]
    fs.logout()
    with pytest.raises(fs.ServerError) as e:
        fs.projects()
    assert e.value.status == 401


def test_wrong_server_is_refused(nas, fs, monkeypatch):
    from boundary_mark import nas as nasmod
    monkeypatch.setattr(nasmod, "request", lambda *a, **k: {"ok": True, "version": "1.0.13"})
    with pytest.raises(fs.ServerError) as e:
        fs.login("nas.example.com:5443", "kim", "pw")
    assert "아닙니다" in str(e.value)


def test_save_results_to_project(nas, fs, tmp_path, monkeypatch):
    """경계추출·사업분석 결과를 '이 사업에 저장' → NAS 사업 폴더 + 사업 화면 요약"""
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from boundary_mark import server
    url, tmp = nas
    fs.login(url, "admin", "admin-pass-123")
    p = fs.create({"name": "2026 조림사업 (저장 시험)", "year": 2026})
    out = tmp_path / "job" / "결과"
    out.mkdir(parents=True)
    (out / "저장시험.gpx").write_text("<gpx/>")
    (out / "저장시험.dxf").write_text("dxf")
    (out / "저장시험_점검보고서.html").write_text("<html/>")
    monkeypatch.setitem(server.JOBS, "j1", {"id": "j1", "file": "도면.dwg", "out": str(out),
                                           "report": {"경계": {"사업면적": "8.3ha", "구역 수": 2}, "GPX": "저장시험.gpx", "DXF": "저장시험.dxf"}})
    c = TestClient(server.app)
    r = c.post("/api/biz/save", json={"pid": p["id"], "source": "boundary", "id": "j1"})
    assert r.status_code == 200, r.text
    assert sorted(f["kind"] for f in r.json()["files"]) == ["경계", "경계", "보고서"]
    assert r.json()["project"]["links"]["boundary"]["area"] == "8.3ha"
    assert (tmp / "files" / p["folder"] / "경계" / "저장시험.gpx").exists()
    # 다시 저장해도 같은 이름은 바뀌기만 (늘어나지 않음)
    assert c.post("/api/biz/save", json={"pid": p["id"], "source": "boundary", "id": "j1"}).status_code == 200
    assert len(fs.files(p["id"])) == 3

    # 사업분석: 설계서 원본 + 낙찰 적용 원가분석
    dfol = tmp_path / "design"
    dfol.mkdir()
    (dfol / "설계서.xlsx").write_bytes(b"x")
    book = SimpleNamespace(project="2026 조림사업", contract=123_400_000, total_project=None, site="철원군",
                           parcels=[SimpleNamespace(work_m2=50000), SimpleNamespace(work_m2=30000)])
    monkeypatch.setitem(server.DESIGNS, "d1", {"book": book, "folder": dfol, "file": "설계서.xlsx"})

    def fake_export(d, req):
        f = dfol / ("2026 조림사업" + server.EXPORT_SUFFIX)
        f.write_bytes(b"y")
        return f, {"contract_applied": 110_000_000, "margin_pct": 9.84}
    monkeypatch.setattr(server, "_export_design", fake_export)
    r = c.post("/api/biz/save", json={"pid": p["id"], "source": "design", "id": "d1", "award_amount": 110000000})
    assert r.status_code == 200, r.text
    links = r.json()["project"]["links"]
    assert links["design"]["work_ha"] == 8.0 and links["design"]["margin_pct"] == 9.8
    assert links["boundary"]["area"] == "8.3ha"  # 앞의 요약은 그대로
    kinds = sorted((f["kind"], f["name"]) for f in fs.files(p["id"]))
    assert ("설계서", "설계서.xlsx") in kinds and ("보고서", "2026 조림사업" + server.EXPORT_SUFFIX) in kinds
    assert c.post("/api/biz/save", json={"pid": p["id"], "source": "boundary", "id": "없음"}).status_code == 404


def test_link_parcels_bid_photo(nas, fs):
    from fastapi.testclient import TestClient
    from boundary_mark import server
    url, tmp = nas
    fs.login(url, "admin", "admin-pass-123")
    p = fs.create({"name": "2026 숲가꾸기 (연결 시험)", "year": 2026})
    c = TestClient(server.app)
    sq = {"type": "Polygon", "coordinates": [[[127.3, 38.2], [127.301, 38.2], [127.301, 38.201], [127.3, 38.2]]]}
    parcels = [{"name": "갈말읍 신철원리 산1", "pnu": "1", "jimok": "임야", "area": {"m2": 30000, "ha": "3.0000"},
                "owner": {"kind": "사유림"}, "geometry": sq},
               {"name": "갈말읍 신철원리 산2", "pnu": "2", "jimok": "임야", "area": {"m2": 12000, "ha": "1.2000"},
                "owner": {"kind": "국유림"}, "geometry": sq}]
    r = c.post("/api/biz/save", json={"pid": p["id"], "source": "parcels", "id": "-", "parcels": parcels})
    assert r.status_code == 200, r.text
    lk = r.json()["project"]["links"]["parcels"]
    assert lk["count"] == 2 and lk["area_ha"] == 4.2 and lk["owners"] == {"사유림": 1, "국유림": 1}
    names = sorted(f["name"] for f in fs.files(p["id"]))
    assert any(n.endswith(".xlsx") for n in names) and any(n.endswith(".geojson") for n in names)
    assert not any((server.HOME / "사업저장").glob("*/*"))  # 잠깐 만든 파일은 지움
    assert c.post("/api/biz/save", json={"pid": p["id"], "source": "parcels", "id": "-", "parcels": []}).status_code == 400

    bid = {"bid_no": "R26BK00001", "bid_ord": "000", "name": "2026 숲가꾸기", "org": "철원군", "presmpt": 100000000,
           "award": {"winner": "가나산림", "amount": 88000000, "rate": 88.0, "participants": 37}}
    r = c.post("/api/biz/save", json={"pid": p["id"], "source": "bid", "id": "-", "bid": bid})
    assert r.status_code == 200 and r.json()["files"] == []
    lk = r.json()["project"]["links"]
    assert lk["bid_no"] == "R26BK00001" and lk["bid"]["winner"] == "가나산림" and lk["parcels"]["count"] == 2

    r = c.post("/api/biz/save", json={"pid": p["id"], "source": "photo", "id": "-", "site": {"id": 7, "name": "신철원", "year": 2026}})
    assert r.status_code == 200 and r.json()["project"]["links"]["photo_site"]["id"] == 7
    assert c.post("/api/biz/save", json={"pid": p["id"], "source": "photo", "id": "-", "site": {}}).status_code == 400


def test_create_project_makes_photo_site(nas, fs, monkeypatch):
    """사업을 만들면 같은 이름 준공사진 현장(폴더)도 만들어 연결"""
    from fastapi.testclient import TestClient
    from boundary_mark import junkong, server
    url, _ = nas
    fs.login(url, "admin", "admin-pass-123")
    c = TestClient(server.app)
    monkeypatch.setattr(junkong, "status", lambda: {"logged_in": False})
    r = c.post("/api/biz/projects", json={"name": "2026 사방사업 (준공 시험 1)", "year": 2026})
    assert r.status_code == 200 and "로그인" in r.json()["photo_note"] and not r.json()["links"].get("photo_site")
    made = []
    monkeypatch.setattr(junkong, "status", lambda: {"logged_in": True})
    monkeypatch.setattr(junkong, "create_site", lambda n, y=None: made.append((n, y)) or {"id": 41, "name": n, "year": y})
    pid = r.json()["id"]
    r = c.post(f"/api/biz/projects/{pid}/photo-site")
    assert r.status_code == 200 and r.json()["links"]["photo_site"]["id"] == 41
    r = c.post("/api/biz/projects", json={"name": "2026 사방사업 (준공 시험 2)", "year": 2026})
    assert r.json()["links"]["photo_site"]["name"] == "2026 사방사업 (준공 시험 2)"
    assert made == [("2026 사방사업 (준공 시험 1)", 2026), ("2026 사방사업 (준공 시험 2)", 2026)]
