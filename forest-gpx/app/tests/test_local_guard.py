"""PC 프로그램(로컬 서버)은 이 프로그램 화면에서 온 요청만 받음 — 다른 웹사이트의 몰래 요청·DNS 리바인딩 막기"""
from fastapi.testclient import TestClient

from boundary_mark import forest_server as fs
from boundary_mark import server


def test_other_site_and_rebinding_blocked(monkeypatch):
    sent = []
    monkeypatch.setattr(fs, "_call", lambda *a, **k: sent.append(a) or {"ok": True})
    c = TestClient(server.app)
    body = '{"username":"x","display_name":"x","password":"abc12345","role":"admin"}'
    # 다른 웹사이트가 text/plain 으로 몰래 보냄 → Origin 에서 막힘
    r = c.post("/api/site/admin/users", content=body, headers={"Origin": "https://evil.example", "Content-Type": "text/plain"})
    assert r.status_code == 403
    # Origin 이 없어도 text/plain 은 안 받음
    assert c.post("/api/site/admin/users", content=body, headers={"Content-Type": "text/plain"}).status_code == 415
    # 공격자 도메인을 127.0.0.1 로 바꾼 경우 (Host 가 다름) → 읽기도 막힘
    assert c.get("/api/ping", headers={"Host": "evil.example:8765"}).status_code == 403
    assert not sent
    # 이 프로그램 화면 (127.0.0.1·localhost·t1~t4.localhost) 은 그대로
    ok = {"Origin": "http://127.0.0.1:8765", "Host": "127.0.0.1:8765"}
    assert c.post("/api/site/workers", json={"name": "a", "phone": "01012345678"}, headers=ok).status_code == 200
    assert c.get("/api/ping", headers={"Host": "t2.localhost:8765"}).status_code == 200
    assert len(sent) == 1
