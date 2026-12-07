"""근로자 앱 지도: 작업구역(배정마다 고른 경계 트랙)·브이월드 키·지번 타일·리 경계"""
import json

import pytest

from conftest import login
from test_gps import enroll, setup


def trk(name, lat):
    return (f'<trk><name>{name}</name><trkseg><trkpt lat="{lat}" lon="127.3"/><trkpt lat="{lat}" lon="127.31"/>'
            f'<trkpt lat="{lat + 0.01}" lon="127.31"/><trkpt lat="{lat}" lon="127.3"/></trkseg></trk>')


def boundary(c, h, pid):
    gpx = ('<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1">' + trk("구역 1", 38.1) + trk("구역 2", 38.2)
           + trk("구역 3", 38.3) + '</gpx>').encode()
    assert c.post(f"/api/projects/{pid}/files", headers=h, files={"file": ("경계.gpx", gpx)}, data={"kind": "경계"}).status_code == 200


def test_zones_assign_and_worker_sees_only_them(env):
    c, _ = env
    h, pid, wid = setup(c)
    wh = enroll(c, h, wid)
    boundary(c, h, pid)
    assert c.get(f"/api/w/zones?project_id={pid}", headers=wh).status_code == 403  # 배정 전
    c.post(f"/api/projects/{pid}/assignments", headers=h, json={"worker_id": wid})
    keys = [t["key"] for t in c.get(f"/api/projects/{pid}/boundary", headers=h).json()["tracks"]]
    assert keys == ["경계.gpx#0", "경계.gpx#1", "경계.gpx#2"]
    r = c.get(f"/api/w/zones?project_id={pid}", headers=wh).json()
    assert len(r["tracks"]) == 3 and r["limited"] is False and r["map_key"] and r["vworld"] is False  # 안 고르면 전체
    aid = c.get(f"/api/projects/{pid}/assignments", headers=h).json()[0]["id"]
    assert c.put(f"/api/assignments/{aid}/zones", headers=h, json={"zones": ["경계.gpx#1", "경계.gpx#2"]}).status_code == 200
    a = c.get(f"/api/projects/{pid}/assignments", headers=h).json()[0]
    assert a["zones"] == ["경계.gpx#1", "경계.gpx#2"]
    r = c.get(f"/api/w/zones?project_id={pid}", headers=wh).json()
    assert [t["name"] for t in r["tracks"]] == ["구역 2", "구역 3"] and r["limited"]
    # 기간을 바꿔 다시 배정해도 구역은 그대로
    c.post(f"/api/projects/{pid}/assignments", headers=h, json={"worker_id": wid, "start_date": "2026-01-01"})
    assert c.get(f"/api/projects/{pid}/assignments", headers=h).json()[0]["zones"] == ["경계.gpx#1", "경계.gpx#2"]
    # 경계 파일이 바뀌어 고른 구역이 없어지면 전체
    c.put(f"/api/assignments/{aid}/zones", headers=h, json={"zones": ["옛경계.gpx#0"]})
    assert len(c.get(f"/api/w/zones?project_id={pid}", headers=wh).json()["tracks"]) == 3
    assert c.put(f"/api/assignments/{aid}/zones", json={"zones": []}).status_code == 401


def test_vworld_key_admin_only_and_never_returned(env):
    c, tmp = env
    h = login(c)
    assert c.get("/api/admin/vworld-key", headers=h).json() == {"set": False, "domain": ""}
    assert c.get("/api/health").json()["map_key"] is False
    assert c.put("/api/admin/vworld-key", headers=h, json={"key": "AB12CD34-EF56-7890", "domain": "http://localhost"}).status_code == 200
    r = c.get("/api/admin/vworld-key", headers=h)
    assert r.json() == {"set": True, "domain": "http://localhost"} and "AB12" not in r.text
    assert c.get("/api/health").json()["map_key"] is True
    assert c.put("/api/admin/vworld-key", headers=h, json={"key": "<script>alert(1)</script>"}).status_code == 400
    c.post("/api/admin/users", headers=h, json={"username": "staff1", "display_name": "직원", "password": "staff-pass-123"})
    sh = login(c, "staff1", "staff-pass-123")
    assert c.put("/api/admin/vworld-key", headers=sh, json={"key": "ZZZZZZZZZZ"}).status_code == 403


def test_cad_tile_needs_device_key_and_caches(env, monkeypatch):
    c, tmp = env
    h, pid, wid = setup(c)
    wh = enroll(c, h, wid)
    c.post(f"/api/projects/{pid}/assignments", headers=h, json={"worker_id": wid})
    k = c.get(f"/api/w/zones?project_id={pid}", headers=wh).json()["map_key"]
    assert c.get("/api/w/tiles/cad/17/111700/50400.png?k=wrong").status_code == 401
    assert c.get(f"/api/w/tiles/cad/17/111700/50400.png?k={k}").status_code == 503  # 키 없음
    c.put("/api/admin/vworld-key", headers=login(c), json={"key": "AB12CD34EF56", "domain": "http://localhost"})
    from app import wmap
    calls = []
    png = b"\x89PNG\r\n\x1a\nfake"

    def fake_get(url, headers=None):
        calls.append(url)
        assert "lp_pa_cbnd_bubun" in url and "key=AB12CD34EF56" in url
        return png, "image/png"
    monkeypatch.setattr(wmap, "_get", fake_get)
    r = c.get(f"/api/w/tiles/cad/17/111700/50400.png?k={k}")
    assert r.status_code == 200 and r.content == png
    c.get(f"/api/w/tiles/cad/17/111700/50400.png?k={k}")
    assert len(calls) == 1  # 두 번째는 NAS 보관분
    assert c.get(f"/api/w/tiles/cad/12/3490/1575.png?k={k}").status_code == 404  # 너무 넓은 단계
    c.post(f"/api/workers/{wid}/disconnect", headers=h)
    assert c.get(f"/api/w/tiles/cad/17/111700/50400.png?k={k}").status_code == 401  # 연결 끊긴 폰


def test_ri_cells(env, monkeypatch):
    c, tmp = env
    h, pid, wid = setup(c)
    wh = enroll(c, h, wid)
    c.put("/api/admin/vworld-key", headers=login(c), json={"key": "AB12CD34EF56", "domain": ""})
    from app import wmap
    calls = []

    def fake_get(url, headers=None):
        calls.append(url)
        ring = [[127.30, 38.10], [127.32, 38.10], [127.32, 38.12], [127.30, 38.12], [127.30, 38.10]]
        f = {"properties": {"li_cd": "4278025021", "li_kor_nm": "잠곡리", "full_nm": "강원특별자치도 철원군 근남면 잠곡리"},
             "geometry": {"type": "MultiPolygon", "coordinates": [[ring]]}}
        return json.dumps({"response": {"status": "OK", "page": {"total": "1"}, "result": {"featureCollection": {"features": [f]}}}}).encode(), "application/json"
    monkeypatch.setattr(wmap, "_get", fake_get)
    r = c.get("/api/w/ri?bbox=127.29,38.09,127.33,38.13", headers=wh).json()["features"]
    assert len(r) == 1 and r[0]["name"] == "잠곡리" and r[0]["rings"][0][0] == [38.1, 127.3]
    n = len(calls)
    c.get("/api/w/ri?bbox=127.29,38.09,127.33,38.13", headers=wh)
    assert len(calls) == n
    assert c.get("/api/w/ri?bbox=126,37,128,39", headers=wh).status_code == 400  # 너무 넓음
    assert c.get("/api/w/ri?bbox=nan,38,inf,39", headers=wh).status_code == 400   # 500 대신 400
    assert c.get("/api/w/ri?bbox=127.29,38.09,127.33,38.13").status_code == 401


def test_groups_and_personal_zone(env):
    """작업조에 구역을 주면 조원 모두 그 구역, 개인 구역을 따로 주면 그 사람만 개인 구역"""
    c, _ = env
    h, pid, wid = setup(c)
    wid2 = c.post("/api/workers", headers=h, json={"name": "박나무", "phone": "010-2222-3333"}).json()["id"]
    wh = enroll(c, h, wid)
    wh2 = enroll(c, h, wid2, "01022223333")
    boundary(c, h, pid)
    for w in (wid, wid2):
        c.post(f"/api/projects/{pid}/assignments", headers=h, json={"worker_id": w})
    rows = {r["worker_id"]: r for r in c.get(f"/api/projects/{pid}/assignments", headers=h).json()}
    gid = c.post(f"/api/projects/{pid}/groups", headers=h, json={"name": "1조"}).json()["id"]
    assert c.patch(f"/api/groups/{gid}", headers=h, json={"zones": ["경계.gpx#0", "경계.gpx#1"]}).status_code == 200
    for w in (wid, wid2):
        assert c.put(f"/api/assignments/{rows[w]['id']}/group", headers=h, json={"group_id": gid}).status_code == 200
    g = c.get(f"/api/projects/{pid}/groups", headers=h).json()
    assert g[0]["name"] == "1조" and sorted(g[0]["members"]) == sorted([wid, wid2]) and g[0]["zones"] == ["경계.gpx#0", "경계.gpx#1"]
    for x in (wh, wh2):
        r = c.get(f"/api/w/zones?project_id={pid}", headers=x).json()
        assert [t["name"] for t in r["tracks"]] == ["구역 1", "구역 2"] and r["zone_from"] == "1조"
    # 박나무만 개인 구역
    c.put(f"/api/assignments/{rows[wid2]['id']}/zones", headers=h, json={"zones": ["경계.gpx#2"]})
    r2 = c.get(f"/api/w/zones?project_id={pid}", headers=wh2).json()
    assert [t["name"] for t in r2["tracks"]] == ["구역 3"] and r2["zone_from"] == "개인"
    assert len(c.get(f"/api/w/zones?project_id={pid}", headers=wh).json()["tracks"]) == 2
    # 개인 구역을 비우면 다시 조 구역
    c.put(f"/api/assignments/{rows[wid2]['id']}/zones", headers=h, json={"zones": []})
    assert c.get(f"/api/w/zones?project_id={pid}", headers=wh2).json()["zone_from"] == "1조"
    # 다른 사업의 조는 못 넣음, 조를 지우면 조원은 전체
    pid2 = c.post("/api/projects", headers=h, json={"name": "다른 사업", "year": 2026}).json()["id"]
    gid2 = c.post(f"/api/projects/{pid2}/groups", headers=h, json={"name": "남의 조"}).json()["id"]
    assert c.put(f"/api/assignments/{rows[wid]['id']}/group", headers=h, json={"group_id": gid2}).status_code == 400
    assert c.delete(f"/api/groups/{gid}", headers=h).status_code == 200
    r = c.get(f"/api/w/zones?project_id={pid}", headers=wh).json()
    assert len(r["tracks"]) == 3 and r["limited"] is False
    assert c.get(f"/api/projects/{pid}/assignments", headers=h).json()[0]["group_id"] is None


def test_zone_notes_show_only_when_on(env):
    """관리자 구역 메모: 켠 것만 근로자 지도에, 끄면 안 보임, 글을 비우면 지워짐"""
    c, _ = env
    h, pid, wid = setup(c)
    wh = enroll(c, h, wid)
    boundary(c, h, pid)
    c.post(f"/api/projects/{pid}/assignments", headers=h, json={"worker_id": wid})
    assert c.put(f"/api/projects/{pid}/zone-notes", headers=h, json={"key": "경계.gpx#1", "text": " 오전 작업 ", "show": True}).status_code == 200
    assert c.put(f"/api/projects/{pid}/zone-notes", headers=h, json={"key": "경계.gpx#2", "text": "급경사 주의", "show": False}).status_code == 200
    notes = {n["key"]: n for n in c.get(f"/api/projects/{pid}/zone-notes", headers=h).json()}
    assert notes["경계.gpx#1"] == {"key": "경계.gpx#1", "text": "오전 작업", "show": True, "color": ""} and notes["경계.gpx#2"]["show"] is False
    r = c.get(f"/api/w/zones?project_id={pid}", headers=wh).json()
    assert [t["note"] for t in r["tracks"]] == ["", "오전 작업", ""]
    c.put(f"/api/projects/{pid}/zone-notes", headers=h, json={"key": "경계.gpx#2", "text": "급경사 주의", "show": True})
    c.put(f"/api/projects/{pid}/zone-notes", headers=h, json={"key": "경계.gpx#1", "text": ""})
    r = c.get(f"/api/w/zones?project_id={pid}", headers=wh).json()
    assert [t["note"] for t in r["tracks"]] == ["", "", "급경사 주의"]
    assert len(c.get(f"/api/projects/{pid}/zone-notes", headers=h).json()) == 1
    assert c.put("/api/projects/없는사업/zone-notes", headers=h, json={"key": "a", "text": "b"}).status_code == 404
    assert c.get(f"/api/projects/{pid}/zone-notes").status_code == 401


def test_zone_color(env):
    """구역 색: 메모 없이 색만 줘도 남고, 메모를 꺼도 색은 폰에 감. 이상한 값은 거절"""
    c, _ = env
    h, pid, wid = setup(c)
    wh = enroll(c, h, wid)
    boundary(c, h, pid)
    c.post(f"/api/projects/{pid}/assignments", headers=h, json={"worker_id": wid})
    assert c.put(f"/api/projects/{pid}/zone-notes", headers=h, json={"key": "경계.gpx#0", "text": "", "color": "#ff3b30"}).status_code == 200
    assert c.put(f"/api/projects/{pid}/zone-notes", headers=h, json={"key": "경계.gpx#1", "text": "급경사", "show": False, "color": "#2F80FF"}).status_code == 200
    assert c.put(f"/api/projects/{pid}/zone-notes", headers=h, json={"key": "경계.gpx#2", "text": "x", "color": "red"}).status_code == 422
    r = c.get(f"/api/w/zones?project_id={pid}", headers=wh).json()
    assert [(t["note"], t["color"]) for t in r["tracks"]] == [("", "#FF3B30"), ("", "#2F80FF"), ("", "")]
    c.put(f"/api/projects/{pid}/zone-notes", headers=h, json={"key": "경계.gpx#0", "text": "", "color": ""})
    assert [n["key"] for n in c.get(f"/api/projects/{pid}/zone-notes", headers=h).json()] == ["경계.gpx#1"]


def test_zone_notes_old_table_gets_color(tmp_path):
    """0.4.2 로 만든 zone_notes 표에 color 칸이 없으면 켜질 때 더함"""
    import sqlite3

    from app.db import Database
    p = tmp_path / "old.db"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE zone_notes (project_id TEXT NOT NULL, track_key TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', "
                "show INTEGER NOT NULL DEFAULT 1, updated_at REAL NOT NULL, PRIMARY KEY(project_id, track_key))")
    con.execute("INSERT INTO zone_notes VALUES('p','k','메모',1,0)")
    con.commit(); con.close()
    d = Database(p)
    assert d.q("SELECT color FROM zone_notes")[0]["color"] == ""


def test_boundary_has_all_zone_names(env):
    """관리 페이지 지도용 사업 경계: 근로자 배정과 상관없이 사업 전체의 바꾼 이름(켠 것만)·색"""
    c, _ = env
    h, pid, wid = setup(c)
    boundary(c, h, pid)
    c.put(f"/api/projects/{pid}/zone-notes", headers=h, json={"key": "경계.gpx#0", "text": "오전 작업", "color": "#FF3B30"})
    c.put(f"/api/projects/{pid}/zone-notes", headers=h, json={"key": "경계.gpx#2", "text": "숨김", "show": False})
    r = c.get(f"/api/projects/{pid}/boundary", headers=h).json()
    assert [(t["note"], t["color"]) for t in r["tracks"]] == [("오전 작업", "#FF3B30"), ("", ""), ("", "")]
