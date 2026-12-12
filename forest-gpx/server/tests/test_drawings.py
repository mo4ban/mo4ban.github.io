"""도면 겹쳐 보기: 관리자 도면·허용 근로자, 근로자는 허용+배정일 때만 받음"""
import io
import json
import zipfile

from test_gps import enroll, setup

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 30
LAYERS = [{"key": "경계", "name": "사업 경계", "color": "#FF3B30", "width": "normal", "on": True},
          {"key": "표제란", "name": "표제란", "color": "", "width": "normal", "on": False}]


def tiles_zip(names=("19/1/2.png",)):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n in names:
            z.writestr(n, PNG)
    return b.getvalue()


def two_workers(c):
    h, pid, wid = setup(c, assign=True)
    wid2 = c.post("/api/workers", headers=h, json={"name": "박숲", "phone": "010-2222-3333"}).json()["id"]
    assert c.post(f"/api/projects/{pid}/assignments", headers=h, json={"worker_id": wid2}).status_code == 200
    return h, pid, wid, wid2


def new_drawing(c, h, pid, mode="tiles"):
    r = c.post(f"/api/projects/{pid}/drawings", headers=h,
               json={"name": "03.작업지시도", "mode": mode, "layers": LAYERS, "bounds": [127.1, 38.1, 127.2, 38.2],
                     "source": {"fid": 5, "sha256": "ab"}})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def put_tiles(c, h, did, data=None):
    return c.put(f"/api/drawings/{did}/content?mode=tiles", headers=dict(h, **{"Content-Type": "application/zip"}),
                 content=data if data is not None else tiles_zip())


def key_of(c, wh, pid):
    return c.get(f"/api/w/zones?project_id={pid}", headers=wh).json()["map_key"]


def test_admin_create_and_worker_sees_only_allowed(env):
    c, _ = env
    h, pid, wid, wid2 = two_workers(c)
    wh, wh2 = enroll(c, h, wid), enroll(c, h, wid2, "01022223333")
    did = new_drawing(c, h, pid)
    assert put_tiles(c, h, did).json()["version"] == 1
    assert c.put(f"/api/drawings/{did}/workers", headers=h, json={"worker_ids": [wid]}).status_code == 200
    got = c.get(f"/api/w/drawings?project_id={pid}", headers=wh).json()["drawings"]
    assert [(g["id"], g["name"], g["mode"], g["version"]) for g in got] == [(did, "03.작업지시도", "tiles", 1)]
    assert got[0]["legend"] == [{"name": "사업 경계", "color": "#FF3B30", "width": "normal"}]
    assert c.get(f"/api/w/drawings?project_id={pid}", headers=wh2).json()["drawings"] == []
    lst = c.get(f"/api/projects/{pid}/drawings", headers=h).json()["drawings"]
    assert lst[0]["workers"] == [wid] and lst[0]["source"] == {"fid": 5, "sha256": "ab"}


def test_unassigned_worker_blocked(env):
    c, _ = env
    h, pid, wid = setup(c, assign=True)
    wh = enroll(c, h, wid)
    did = new_drawing(c, h, pid)
    put_tiles(c, h, did)
    c.put(f"/api/drawings/{did}/workers", headers=h, json={"worker_ids": [wid]})
    k = key_of(c, wh, pid)
    assert c.get(f"/api/w/drawings/{did}/t/19/1/2.png?k={k}&v=1").status_code == 200
    aid = c.get(f"/api/projects/{pid}/assignments", headers=h).json()[0]["id"]
    assert c.delete(f"/api/assignments/{aid}", headers=h).status_code == 200
    assert c.get(f"/api/w/drawings?project_id={pid}", headers=wh).json()["drawings"] == []
    assert c.get(f"/api/w/drawings/{did}/t/19/1/2.png?k={k}&v=1").status_code == 403
    assert c.get(f"/api/w/drawings/{did}/vector", headers=wh).status_code == 403


def test_tile_served_and_key_required(env):
    c, _ = env
    h, pid, wid = setup(c, assign=True)
    wh = enroll(c, h, wid)
    did = new_drawing(c, h, pid)
    put_tiles(c, h, did)
    c.put(f"/api/drawings/{did}/workers", headers=h, json={"worker_ids": [wid]})
    k = key_of(c, wh, pid)
    r = c.get(f"/api/w/drawings/{did}/t/19/1/2.png?k={k}&v=1")
    assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"
    assert c.get(f"/api/w/drawings/{did}/t/19/1/2.png?v=1").status_code == 401
    assert c.get(f"/api/w/drawings/{did}/t/19/1/3.png?k={k}&v=1").status_code == 404


def test_new_version_replaces_old(env):
    c, tmp = env
    h, pid, wid = setup(c, assign=True)
    wh = enroll(c, h, wid)
    did = new_drawing(c, h, pid)
    put_tiles(c, h, did)
    assert put_tiles(c, h, did).json()["version"] == 2
    c.put(f"/api/drawings/{did}/workers", headers=h, json={"worker_ids": [wid]})
    k = key_of(c, wh, pid)
    files = [p.name for p in (tmp / "files").rglob("*.zip")]
    assert files == [f"{did}_v2.zip"]
    assert c.get(f"/api/w/drawings/{did}/t/19/1/2.png?k={k}&v=1").status_code == 404
    assert c.get(f"/api/w/drawings/{did}/t/19/1/2.png?k={k}&v=2").status_code == 200


def test_vector_served(env):
    c, _ = env
    h, pid, wid = setup(c, assign=True)
    wh = enroll(c, h, wid)
    did = new_drawing(c, h, pid, mode="vector")
    fc = {"type": "FeatureCollection", "features": []}
    r = c.put(f"/api/drawings/{did}/content?mode=vector", headers=dict(h, **{"Content-Type": "application/geo+json"}),
              content=json.dumps(fc).encode())
    assert r.status_code == 200
    c.put(f"/api/drawings/{did}/workers", headers=h, json={"worker_ids": [wid]})
    got = c.get(f"/api/w/drawings/{did}/vector", headers=wh).json()
    assert got["type"] == "FeatureCollection" and got["legend"][0]["name"] == "사업 경계"
    k = LAYERS[0]["key"]
    assert got["styles"][k] == {"color": LAYERS[0]["color"], "width": LAYERS[0]["width"]}  # 폰이 레이어별로 칠함


def test_rename_keeps_version(env):
    c, _ = env
    h, pid, wid = setup(c, assign=True)
    did = new_drawing(c, h, pid)
    put_tiles(c, h, did)
    lay = [dict(LAYERS[0], name="1구역 (솎아베기)"), LAYERS[1]]
    assert c.patch(f"/api/drawings/{did}", headers=h, json={"name": "새 이름", "layers": lay}).status_code == 200
    d = c.get(f"/api/projects/{pid}/drawings", headers=h).json()["drawings"][0]
    assert d["name"] == "새 이름" and d["version"] == 1 and d["layers"][0]["name"] == "1구역 (솎아베기)"


def test_workers_must_be_assigned(env):
    c, _ = env
    h, pid, wid = setup(c, assign=False)
    did = new_drawing(c, h, pid)
    assert c.put(f"/api/drawings/{did}/workers", headers=h, json={"worker_ids": [wid]}).status_code == 400


def test_bad_zip_rejected(env):
    c, _ = env
    h, pid, _ = setup(c)
    did = new_drawing(c, h, pid)
    assert put_tiles(c, h, did, b"not a zip").status_code == 400
    assert put_tiles(c, h, did, tiles_zip(("../evil.png",))).status_code == 400


def test_bad_layer_color_rejected(env):
    c, _ = env
    h, pid, _ = setup(c)
    r = c.post(f"/api/projects/{pid}/drawings", headers=h,
               json={"name": "x", "mode": "tiles", "layers": [dict(LAYERS[0], color="red;x")], "bounds": []})
    assert r.status_code in (400, 422)


def test_vector_over_cap_413(env, monkeypatch):
    c, _ = env
    from app import drawings
    monkeypatch.setattr(drawings, "MAX_VECTOR", 10)
    h, pid, _ = setup(c)
    did = new_drawing(c, h, pid, mode="vector")
    r = c.put(f"/api/drawings/{did}/content?mode=vector", headers=dict(h, **{"Content-Type": "application/geo+json"}),
              content=b'{"type":"FeatureCollection","features":[]}')
    assert r.status_code == 413


def test_delete_removes_file(env):
    c, tmp = env
    h, pid, _ = setup(c)
    did = new_drawing(c, h, pid)
    put_tiles(c, h, did)
    assert c.delete(f"/api/drawings/{did}", headers=h).status_code == 200
    assert not list((tmp / "files").rglob("*.zip"))
    assert c.get(f"/api/projects/{pid}/drawings", headers=h).json()["drawings"] == []
