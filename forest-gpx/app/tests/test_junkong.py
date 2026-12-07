from boundary_mark import junkong


def test_normalize_url():
    assert junkong.normalize_url("nas.example.com:5443/admin/") == "https://nas.example.com:5443"
    assert junkong.normalize_url("http://10.0.0.5:8765/api/health") == "http://10.0.0.5:8765"


def test_login_saves_token_not_password(tmp_path, monkeypatch):
    monkeypatch.setattr(junkong, "CONF", tmp_path / "junkong.json")
    calls = []

    def fake(method, path, body=None, raw=False, conf=None, url=None):
        calls.append((method, path, url))
        return {"version": "1.0.13"} if path == "/api/health" else {"token": "T", "user": {"username": "kim"}}
    monkeypatch.setattr(junkong, "_call", fake)
    st = junkong.login("nas.example.com:5443", "kim", "secret-pw")
    assert st["logged_in"] and st["url"] == "https://nas.example.com:5443"
    assert "secret-pw" not in (tmp_path / "junkong.json").read_text(encoding="utf-8")
    assert calls[0][1] == "/api/health" and calls[1][1] == "/api/login"


def test_photos_stage_names_and_deleted(monkeypatch):
    monkeypatch.setattr(junkong, "_call", lambda *a, **k: {"photos": [
        {"id": 1, "stage": "BEFORE", "deleted": False}, {"id": 2, "stage": "AFTER", "deleted": True}]})
    rows = junkong.photos(3)
    assert [r["id"] for r in rows] == [1] and rows[0]["stage_name"] == "작업 전"


def test_site_gpx_and_match():
    rows = [{"file_name": "a.jpg", "lat": 38.1, "lon": 127.3, "stage_name": "작업 후", "set_no": 1},
            {"file_name": "b.jpg", "lat": None, "lon": None}]
    g = junkong.site_gpx({"name": "시험 현장"}, rows)
    assert g.count("<wpt") == 1 and "a.jpg" in g
    sites = [{"id": 1, "name": "2026 예방나무주사 동송권역"}, {"id": 2, "name": "2023 통합숲가꾸기 갈말권역"}]
    assert junkong.match_site("2023년 통합숲가꾸기사업(갈말권역)", sites)["id"] == 2
    assert junkong.match_site("전혀 다른 이름", sites) is None


def test_admin_allowlist_and_proxy(monkeypatch):
    """준공사진 관리: 서버의 관리자 주소 중 정해 둔 것만 전달, 직원 계정이면 알아듣게"""
    from fastapi.testclient import TestClient
    from boundary_mark import junkong, server
    assert junkong.admin_allowed("GET", "admin/users")
    assert junkong.admin_allowed("PATCH", "admin/users/3")
    assert junkong.admin_allowed("POST", "admin/photos/12/restore")
    assert junkong.admin_allowed("POST", "me/password")
    assert not junkong.admin_allowed("DELETE", "admin/users/3")
    assert not junkong.admin_allowed("GET", "admin/../sites")
    assert not junkong.admin_allowed("POST", "login")
    calls = []

    def fake(method, path, body=None, **kw):
        calls.append((method, path, body))
        if path == "/api/admin/trash":
            raise junkong.JunkongError(403, "관리자만")
        return {"ok": True}
    monkeypatch.setattr(junkong, "_call", fake)
    c = TestClient(server.app)
    assert c.patch("/api/photo/admin/admin/users/3", json={"active": False}).json() == {"ok": True}
    assert calls[-1] == ("PATCH", "/api/admin/users/3", {"active": False})
    r = c.get("/api/photo/admin/admin/trash")
    assert r.status_code == 403 and "관리자 계정" in r.json()["detail"]
    assert c.post("/api/photo/admin/login", json={}).status_code == 404
