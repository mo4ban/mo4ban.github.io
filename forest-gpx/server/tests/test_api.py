from conftest import login

P = "2026년 산불예방숲가꾸기 (신철원 외 1지구)"


def add_staff(c, h, username="kim", pw="staff-pass-1"):
    r = c.post("/api/admin/users", headers=h,
               json={"username": username, "display_name": "김대리", "password": pw})
    assert r.status_code == 200, r.text
    return login(c, username, pw)


def make(c, h, name=P, **kw):
    r = c.post("/api/projects", headers=h, json={"name": name, "year": 2026, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def test_health_and_login(env):
    c, _ = env
    j = c.get("/api/health").json()
    assert j["ok"] and j["name"] == "산림사업 서버"
    assert c.get("/api/projects").status_code == 401
    for _ in range(5):
        c.post("/api/login", json={"username": "admin", "password": "x"})
    r = c.post("/api/login", json={"username": "admin", "password": "admin-pass-123"})
    assert r.status_code == 401 and "잠겼" in r.json()["detail"]


def test_first_admin_password_file(tmp_path, monkeypatch):
    from app import config, main
    monkeypatch.setattr(config, "STATE_DIR", tmp_path)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    from app.db import Database
    d = Database(tmp_path / "x.db")
    main._bootstrap_admin(d)
    assert "비밀번호:" in (tmp_path / "처음_관리자_비밀번호.txt").read_text("utf-8")


def test_staff_cannot_admin(env):
    c, _ = env
    h = login(c)
    s = add_staff(c, h)
    assert c.get("/api/admin/users", headers=s).status_code == 403
    assert c.post("/api/admin/users", headers=h, json={
        "username": "lee", "display_name": "이", "password": "12345678"}).status_code == 400
    # 중지하면 바로 로그아웃
    uid = [u for u in c.get("/api/admin/users", headers=h).json() if u["username"] == "kim"][0]["id"]
    # 비밀번호가 규칙에 안 맞으면 역할도 안 바뀜 (하나라도 틀리면 아무것도 저장 안 함)
    assert c.patch(f"/api/admin/users/{uid}", headers=h, json={"role": "admin", "password": "1234"}).status_code == 400
    assert [u for u in c.get("/api/admin/users", headers=h).json() if u["id"] == uid][0]["role"] == "staff"
    assert c.patch(f"/api/admin/users/{uid}", headers=h, json={"active": False}).status_code == 200
    assert c.get("/api/me", headers=s).status_code == 401
    me = c.get("/api/me", headers=h).json()["id"]
    assert c.patch(f"/api/admin/users/{me}", headers=h, json={"active": False}).status_code == 400


def test_project_create_list_folder(env):
    c, tmp = env
    h = login(c)
    p = make(c, h, region="철원군 갈말읍", status="진행 중", links={"bid_no": "R26BK0001"})
    assert p["folder"] == "2026/" + P and p["links"]["bid_no"] == "R26BK0001"
    assert (tmp / "files" / "2026" / P).is_dir()
    lst = c.get("/api/projects", headers=h).json()
    assert [i["id"] for i in lst["items"]] == [p["id"]] and lst["rev"] >= 1
    assert c.get("/api/projects", headers=h, params={"q": "신철원외"}).json()["items"]
    assert not c.get("/api/projects", headers=h, params={"q": "화천"}).json()["items"]
    assert c.get("/api/projects/years", headers=h).json() == [{"year": 2026, "projects": 1}]


def test_similar_project_needs_force(env):
    c, _ = env
    h = login(c)
    p = make(c, h)
    r = c.post("/api/projects", headers=h, json={"name": "2026 산불예방 숲가꾸기(신철원외1지구)", "year": 2026})
    assert r.status_code == 409
    assert r.json()["detail"]["similar"][0]["id"] == p["id"]
    # 다른 지구는 다른 사업
    make(c, h, name="2026년 산불예방숲가꾸기 (갈말 2지구)")
    r = c.post("/api/projects", headers=h, json={"name": "2026 산불예방 숲가꾸기(신철원외1지구)",
                                                  "year": 2026, "force": True})
    assert r.status_code == 200 and r.json()["folder"] != p["folder"]
    m = c.get("/api/projects/match", headers=h, params={"name": "산불예방숲가꾸기 신철원 외 1지구"}).json()
    assert m["items"][0]["score"] >= 0.9


def test_unsafe_name_stays_inside(env):
    c, tmp = env
    h = login(c)
    p = make(c, h, name="../../etc/passwd")
    assert "/" not in p["folder"][5:] and ".." not in p["folder"]
    assert (tmp / "files" / p["folder"]).resolve().is_relative_to((tmp / "files").resolve())
    p2 = make(c, h, name="CON", force=True)
    assert p2["folder"] == "2026/_CON"


def test_patch_conflict(env):
    c, _ = env
    h = login(c)
    p = make(c, h)
    a = c.patch(f"/api/projects/{p['id']}", headers=h, json={"rev": p["rev"], "status": "준공"})
    assert a.status_code == 200 and a.json()["status"] == "준공" and a.json()["rev"] > p["rev"]
    # 다른 PC 가 예전 번호로 고치면 막힘
    b = c.patch(f"/api/projects/{p['id']}", headers=h, json={"rev": p["rev"], "memo": "x"})
    assert b.status_code == 409 and b.json()["detail"]["project"]["status"] == "준공"
    assert c.patch(f"/api/projects/{p['id']}", headers=h,
                   json={"rev": a.json()["rev"], "status": "없음"}).status_code == 400
    assert c.patch(f"/api/projects/{p['id']}", headers=h,
                   json={"rev": a.json()["rev"], "start_date": "12/01"}).status_code == 400


def test_since_and_delete(env):
    c, _ = env
    h = login(c)
    p = make(c, h)
    rev = c.get("/api/projects", headers=h).json()["rev"]
    assert c.get("/api/projects", headers=h, params={"since": rev}).json()["items"] == []
    s = add_staff(c, h)
    assert c.delete(f"/api/projects/{p['id']}", headers=s).status_code == 403
    assert c.delete(f"/api/projects/{p['id']}", headers=h).status_code == 200
    ch = c.get("/api/projects", headers=h, params={"since": rev}).json()["items"]
    assert ch[0]["id"] == p["id"] and ch[0]["deleted"] is True
    assert c.get("/api/projects", headers=h).json()["items"] == []
    assert c.get(f"/api/projects/{p['id']}", headers=h).status_code == 404
    assert c.post(f"/api/projects/{p['id']}/restore", headers=h).status_code == 200
    assert c.get(f"/api/projects/{p['id']}", headers=h).status_code == 200


def test_files_upload_download_replace_delete(env):
    c, tmp = env
    h = login(c)
    p = make(c, h)
    url = f"/api/projects/{p['id']}/files"
    up = lambda data, **kw: c.post(url, headers=h, files={"file": ("경계.gpx", data)},
                                   data={"kind": "경계", "source": "경계추출", **kw})
    r1 = up(b"one")
    assert r1.status_code == 200 and r1.json()["name"] == "경계.gpx"
    disk = tmp / "files" / p["folder"] / "경계"
    assert (disk / "경계.gpx").read_bytes() == b"one"
    r2 = up(b"two")
    assert r2.json()["name"] == "경계 (2).gpx"
    r3 = up(b"three", replace="true")
    assert r3.json()["name"] == "경계.gpx" and (disk / "경계.gpx").read_bytes() == b"three"
    assert list((tmp / "files" / ".휴지통").iterdir())  # 예전 것은 휴지통
    files = c.get(url, headers=h).json()
    assert sorted(f["name"] for f in files) == ["경계 (2).gpx", "경계.gpx"]
    dl = c.get(f"{url}/{r3.json()['id']}", headers=h)
    assert dl.content == b"three" and "filename*=utf-8''" in dl.headers["content-disposition"].lower()
    assert c.delete(f"{url}/{r2.json()['id']}", headers=h).status_code == 200
    assert not (disk / "경계 (2).gpx").exists()
    assert len(c.get(url, headers=h).json()) == 1
    assert c.get(f"/api/projects/{p['id']}", headers=h).json()["files"] == 1
    # 종류 확인 · 숨은 임시 파일이 남지 않음
    assert c.post(url, headers=h, files={"file": ("a.txt", b"x")}, data={"kind": "../x"}).status_code == 400
    assert not [f for f in disk.iterdir() if f.name.startswith(".받는중")]


def test_upload_too_big(env, monkeypatch):
    c, tmp = env
    from app import config
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 1)
    h = login(c)
    p = make(c, h)
    r = c.post(f"/api/projects/{p['id']}/files", headers=h,
               files={"file": ("big.bin", b"x" * (1024 * 1024 + 10))}, data={"kind": "기타"})
    assert r.status_code == 413
    assert not list((tmp / "files" / p["folder"] / "기타").iterdir())


def test_project_boundary_from_gpx(env):
    """관리자 휴대폰 지도: 사업 파일 중 '경계' GPX 만 선으로"""
    c, tmp = env
    h = login(c)
    p = make(c, h)
    url = f"/api/projects/{p['id']}/files"
    gpx = (b'<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><name>\xea\xb5\xac\xec\x97\xad 1</name><trkseg>'
           b'<trkpt lat="38.1" lon="127.3"/><trkpt lat="38.1" lon="127.31"/><trkpt lat="38.11" lon="127.31"/><trkpt lat="38.1" lon="127.3"/>'
           b'</trkseg></trk></gpx>')
    c.post(url, headers=h, files={"file": ("경계.gpx", gpx)}, data={"kind": "경계"})
    c.post(url, headers=h, files={"file": ("동선.gpx", gpx)}, data={"kind": "기타"})
    c.post(url, headers=h, files={"file": ("깨진.gpx", b"<gpx")}, data={"kind": "경계"})
    r = c.get(f"/api/projects/{p['id']}/boundary", headers=h).json()
    assert r["name"] == p["name"] and len(r["tracks"]) == 1
    assert r["tracks"][0]["name"] == "구역 1" and r["tracks"][0]["coords"][0] == [38.1, 127.3]
    assert c.get(f"/api/projects/{p['id']}/boundary").status_code == 401


def test_mobile_pages(env):
    """관리자 휴대폰 화면 파일: /m/ 에서만, 밖의 파일은 못 받음, 지도 바탕 그림 허용"""
    c, _ = env
    r = c.get("/m", follow_redirects=False)
    assert r.status_code == 308 and r.headers["location"] == "/m/"
    r = c.get("/m/")
    assert r.status_code == 200 and "산림사업 관리" in r.text
    assert "mt1.google.com" in r.headers["content-security-policy"]
    assert c.get("/m/m.js").status_code == 200
    assert c.get("/m/manifest.webmanifest").headers["content-type"].startswith("application/manifest+json")
    assert c.get("/m/sw.js").headers["service-worker-allowed"] == "/m/"
    assert c.get("/m/leaflet/leaflet.js").status_code == 200
    for bad in ("/m/../main.py", "/m/%2e%2e/config.py", "/m/../../etc/passwd", "/m/nothing.js"):
        assert c.get(bad).status_code == 404, bad
    assert "google" not in c.get("/api/health").headers["content-security-policy"]  # 다른 주소는 그대로
