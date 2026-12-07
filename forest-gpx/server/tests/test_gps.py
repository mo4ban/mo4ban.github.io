import gzip
import json
import time
import uuid

from conftest import login

T0 = 1_796_000_000_000  # 2026-11 쯤 (UTC ms)


def setup(c, assign=False):
    h = login(c)
    pid = c.post("/api/projects", headers=h, json={"name": "2026 숲가꾸기 (GPS 시험)", "year": 2026}).json()["id"]
    wid = c.post("/api/workers", headers=h, json={"name": "김산림", "phone": "010-1234-5678"}).json()["id"]
    if assign:
        assert c.post(f"/api/projects/{pid}/assignments", headers=h, json={"worker_id": wid}).status_code == 200
    return h, pid, wid


def enroll(c, h, wid, phone="01012345678"):
    code = c.post(f"/api/workers/{wid}/code", headers=h).json()["code"]
    r = c.post("/api/w/enroll", json={"phone": phone, "code": code, "model": "SM-G525N", "app_version": "0.1.0"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def pts(n, start=0, t0=T0):
    return [{"seq": i, "t": t0 + i * 5000, "lat": 38.2 + i * 1e-5, "lon": 127.3, "acc": 6.5, "alt": 210.0, "prov": "gps"}
            for i in range(start, start + n)]


def batch(c, wh, sid, points, pid=None, bid=None, ended=None, gz=False):
    body = {"batch_uuid": bid or str(uuid.uuid4()), "session": {"uuid": sid, "project_id": pid, "started_at": T0,
                                                              "app_version": "0.1.0", **({"ended_at": ended, "end_reason": "사용자 종료"} if ended else {})},
            "points": points}
    data = json.dumps(body).encode()
    hd = dict(wh, **{"Content-Type": "application/json"})
    if gz:
        data, hd["Content-Encoding"] = gzip.compress(data), "gzip"
    return c.post("/api/w/batch", content=data, headers=hd)


def test_worker_phone_and_code(env):
    c, _ = env
    h, pid, wid = setup(c)
    assert c.post("/api/workers", headers=h, json={"name": "중복", "phone": "01012345678"}).status_code == 409
    assert c.post("/api/workers", headers=h, json={"name": "이상", "phone": "02-123-4567"}).status_code == 400
    code = c.post(f"/api/workers/{wid}/code", headers=h).json()["code"]
    assert len(code) == 6
    assert c.post("/api/w/enroll", json={"phone": "010-1234-5678", "code": "000000" if code != "000000" else "111111"}).status_code == 401
    r = c.post("/api/w/enroll", json={"phone": "+82 10-1234-5678", "code": code})
    assert r.status_code == 200 and r.json()["worker"]["name"] == "김산림"
    wh = {"Authorization": "Bearer " + r.json()["token"]}
    # 코드는 한 번만
    assert c.post("/api/w/enroll", json={"phone": "01012345678", "code": code}).status_code == 401
    # 배정 → 오늘 사업이 보임
    assert c.get("/api/w/me", headers=wh).json()["projects"] == []
    assert c.post(f"/api/projects/{pid}/assignments", headers=h, json={"worker_id": wid}).status_code == 200
    assert [p["id"] for p in c.get("/api/w/me", headers=wh).json()["projects"]] == [pid]
    assert c.post(f"/api/projects/{pid}/assignments", headers=h,
                  json={"worker_id": wid, "start_date": "2020-01-01", "end_date": "2020-01-31"}).status_code == 200
    assert c.get("/api/w/me", headers=wh).json()["projects"] == []  # 기간 밖
    # 새 폰 등록 → 예전 폰 끊김
    wh2 = enroll(c, h, wid)
    assert c.get("/api/w/me", headers=wh).status_code == 401 and c.get("/api/w/me", headers=wh2).status_code == 200
    # 중지 → 끊김
    c.patch(f"/api/workers/{wid}", headers=h, json={"active": False})
    assert c.get("/api/w/me", headers=wh2).status_code == 401
    # 근로자 토큰으로 관리자 기능 안 됨, 관리자 토큰으로 근로자 기능 안 됨
    assert c.get("/api/workers", headers=wh2).status_code == 401
    assert c.get("/api/w/me", headers=h).status_code == 401


def test_enroll_lockout(env):
    c, _ = env
    h, _, wid = setup(c)
    code = c.post(f"/api/workers/{wid}/code", headers=h).json()["code"]
    wrong = "123456" if code != "123456" else "654321"
    for _ in range(5):
        c.post("/api/w/enroll", json={"phone": "01012345678", "code": wrong})
    assert c.post("/api/w/enroll", json={"phone": "01012345678", "code": code}).status_code == 429


def test_batches_ack_no_duplicates(env):
    c, _ = env
    h, pid, wid = setup(c, assign=True)
    wh = enroll(c, h, wid)
    sid = str(uuid.uuid4())
    b1 = str(uuid.uuid4())
    r = batch(c, wh, sid, pts(360), pid, b1)
    assert r.status_code == 200 and r.json()["stored"] == 360 and not r.json()["duplicate"]
    # 응답을 못 받아 같은 묶음을 다시 보냄 → 그대로 ACK, 늘지 않음
    r = batch(c, wh, sid, pts(360), pid, b1)
    assert r.json()["duplicate"] and r.json()["stored"] == 0
    # 다른 묶음 번호지만 겹치는 좌표 (폰이 일부 다시 보냄) → 새 것만
    r = batch(c, wh, sid, pts(100, 300), pid, gz=True)
    assert r.json()["stored"] == 40
    # 이상한 좌표는 버림
    r = batch(c, wh, sid, [{"seq": 999, "t": T0, "lat": 200, "lon": 127}, {"seq": "x"}], pid)
    assert r.json()["rejected"] == 2
    day = time.strftime("%Y-%m-%d", time.gmtime(T0 / 1000 + 9 * 3600))
    s = c.get("/api/gps/sessions", headers=h, params={"day": day}).json()
    assert len(s) == 1 and s[0]["points"] == 400 and s[0]["missing"] == 0 and s[0]["project"].startswith("2026 숲가꾸기")
    # 다른 근로자는 남의 세션에 못 붙임
    w2 = c.post("/api/workers", headers=h, json={"name": "박", "phone": "01099998888"}).json()["id"]
    wh2 = enroll(c, h, w2, "01099998888")
    assert batch(c, wh2, sid, pts(1, 1000), pid).status_code == 403


def test_offline_backlog_then_end_and_gpx(env):
    c, _ = env
    h, pid, wid = setup(c, assign=True)
    wh = enroll(c, h, wid)
    sid = str(uuid.uuid4())
    # 비행기 모드 8시간 → 연결되면 밀린 묶음 16개(30분씩)를 순서 없이 보냄, 중간 10분 공백
    chunks = [pts(360, i * 360) for i in range(16)]
    for ch in chunks[12:16]:
        for p in ch:
            p["t"] += 10 * 60 * 1000
    for ch in reversed(chunks):
        assert batch(c, wh, sid, ch, pid).status_code == 200
    end = T0 + 16 * 360 * 5000 + 600000
    assert batch(c, wh, sid, [], pid, ended=end).status_code == 200
    day = time.strftime("%Y-%m-%d", time.gmtime(T0 / 1000 + 9 * 3600))
    s = c.get("/api/gps/sessions", headers=h, params={"day": day}).json()[0]
    assert s["points"] == 5760 and s["ended_at"] == end and s["end_reason"] == "사용자 종료"
    r = c.get("/api/gps/gpx", headers=h, params={"day": day, "worker_id": wid})
    assert r.status_code == 200
    x = r.text
    assert x.count("<trkpt") == 5760 and x.count("<trkseg>") == 2  # 10분 공백에서 나뉨
    assert "<fx:acc>6.5</fx:acc>" in x and "<ele>210.0</ele>" in x
    from urllib.parse import unquote
    assert unquote(r.headers["content-disposition"]).endswith(f"{day.replace('-', '')}_2026 숲가꾸기 (GPS 시험)_{wid}.gpx")
    assert c.get("/api/gps/gpx", headers=h, params={"session": sid}).status_code == 200
    assert c.get(f"/api/gps/sessions/{sid}/points", headers=h).json()[0][1] == 38.2
    assert c.get("/api/gps/gpx", headers=h, params={"day": "2020-01-01", "worker_id": wid}).status_code == 404


def test_today(env):
    c, _ = env
    h, pid, wid = setup(c)
    wh = enroll(c, h, wid)
    nowms = int(time.time() * 1000)
    batch(c, wh, str(uuid.uuid4()), pts(10, 0, nowms - 60000), pid)
    t = c.get("/api/gps/today", headers=h).json()
    assert t[0]["worker"] == "김산림" and t[0]["recording"] and t[0]["last_t"] >= nowms - 60000


def test_batch_project_only_if_assigned_and_bad_times_ok(env):
    """배정 안 된 사업은 붙이지 않음(좌표는 받음), 이상한 시각 값·잘린 압축도 500 없이"""
    import gzip
    c, _ = env
    h, pid, wid = setup(c, assign=False)
    wh = enroll(c, h, wid)
    sid = str(uuid.uuid4())
    body = {"batch_uuid": str(uuid.uuid4()), "session": {"uuid": sid, "project_id": pid, "started_at": "x", "ended_at": "어제"},
            "points": pts(3)}
    r = c.post("/api/w/batch", headers=wh, json=body)
    assert r.status_code == 200 and r.json()["stored"] == 3
    day = time.strftime("%Y-%m-%d", time.gmtime(T0 / 1000 + 9 * 3600))
    s = c.get("/api/gps/sessions", headers=h, params={"day": day}).json()[0]
    assert s["project_id"] is None and s["ended_at"] is None and s["started_at"] == T0
    cut = gzip.compress(json.dumps(body).encode())[:-10]
    r = c.post("/api/w/batch", headers={**wh, "Content-Encoding": "gzip", "Content-Type": "application/json"}, content=cut)
    assert r.status_code == 400
