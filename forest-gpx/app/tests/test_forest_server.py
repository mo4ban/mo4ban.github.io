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
