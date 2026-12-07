"""근로자 GPS 기록: 근로자·등록코드·배정(관리자) + 폰 등록·좌표 묶음 받기(근로자 앱) + GPX

- 근로자 로그인: 휴대폰 번호 + 6자리 등록코드(24시간, 한 번만) → 그 폰에 기기 토큰 (문자 인증 없음)
- 좌표 묶음: (세션 uuid, seq) 가 고유 → 같은 묶음을 여러 번 보내도 한 번만 저장, 받은 뒤에만 ACK
- 시각은 UTC 밀리초. 날짜 나누기는 한국 시각(UTC+9)
"""
import gzip
import hashlib
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import auth, config, names
from .db import Database, now
from .main import admin_user, audit, client_ip, current_user, get_db

router = APIRouter()
KST = timezone(timedelta(hours=9))
CODE_HOURS = 24
MAX_BATCH_POINTS = 5000
MAX_BODY = 20 * 1024 * 1024  # 압축 푼 뒤 크기
GAP_SPLIT_MS = 5 * 60 * 1000  # 5분 넘게 비면 GPX 구간(trkseg)을 나눔


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def norm_phone(p: str) -> str:
    d = re.sub(r"\D", "", p or "")
    if d.startswith("82") and len(d) >= 11:  # +82 10-... → 010...
        d = "0" + d[2:]
    return d


def _check_phone(p: str) -> str:
    d = norm_phone(p)
    if not re.fullmatch(r"01\d{8,9}", d):
        raise HTTPException(400, "휴대폰 번호를 확인하세요 (예: 010-1234-5678)")
    return d


def _day_range(day: str) -> tuple[int, int]:
    try:
        d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=KST)
    except ValueError:
        raise HTTPException(400, "날짜는 2026-12-06 형식으로")
    a = int(d.timestamp() * 1000)
    return a, a + 86400 * 1000


def _today() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d")


# =========================== 관리자: 근로자 ===========================
class WorkerIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    phone: str
    memo: str = Field("", max_length=500)


class WorkerPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=40)
    phone: str | None = None
    memo: str | None = Field(None, max_length=500)
    active: bool | None = None


WORKER_SQL = """
SELECT w.*, (SELECT COUNT(*) FROM devices v WHERE v.worker_id=w.id AND v.revoked=0) AS devices,
       (SELECT MAX(v.last_seen) FROM devices v WHERE v.worker_id=w.id AND v.revoked=0) AS last_seen,
       (SELECT v.model FROM devices v WHERE v.worker_id=w.id AND v.revoked=0 ORDER BY v.last_seen DESC LIMIT 1) AS device_model,
       (SELECT expires_at FROM enroll_codes c WHERE c.worker_id=w.id) AS code_expires
FROM workers w
"""


@router.get("/api/workers")
def list_workers(user=Depends(current_user), d: Database = Depends(get_db)):
    rows = d.q(WORKER_SQL + " ORDER BY w.active DESC, w.name")
    for r in rows:
        r["active"] = bool(r["active"])
        if r["code_expires"] and r["code_expires"] < now():
            r["code_expires"] = None
        r["projects"] = d.q("SELECT a.id, a.project_id, p.name, a.start_date, a.end_date FROM assignments a "
                            "JOIN projects p ON p.id=a.project_id WHERE a.worker_id=? AND p.deleted=0", (r["id"],))
    return rows


@router.post("/api/workers")
def add_worker(body: WorkerIn, user=Depends(current_user), d: Database = Depends(get_db)):
    phone = _check_phone(body.phone)
    if d.one("SELECT id FROM workers WHERE phone=?", (phone,)):
        raise HTTPException(409, "이미 등록된 휴대폰 번호입니다")
    wid = d.x("INSERT INTO workers(name,phone,memo,created_at) VALUES(?,?,?,?)",
              (body.name.strip(), phone, body.memo, now()))
    audit(d, user, "근로자 추가", str(wid), body.name)
    return {"id": wid}


@router.patch("/api/workers/{wid}")
def patch_worker(wid: int, body: WorkerPatch, user=Depends(current_user), d: Database = Depends(get_db)):
    if not d.one("SELECT id FROM workers WHERE id=?", (wid,)):
        raise HTTPException(404, "없는 근로자입니다")
    if body.phone is not None:
        phone = _check_phone(body.phone)
        if d.one("SELECT id FROM workers WHERE phone=? AND id<>?", (phone, wid)):
            raise HTTPException(409, "다른 근로자가 쓰는 번호입니다")
        d.x("UPDATE workers SET phone=? WHERE id=?", (phone, wid))
    if body.name is not None:
        d.x("UPDATE workers SET name=? WHERE id=?", (body.name.strip(), wid))
    if body.memo is not None:
        d.x("UPDATE workers SET memo=? WHERE id=?", (body.memo, wid))
    if body.active is not None:
        d.x("UPDATE workers SET active=? WHERE id=?", (1 if body.active else 0, wid))
        if not body.active:  # 중지하면 폰 연결도 바로 끊음
            d.x("UPDATE devices SET revoked=1 WHERE worker_id=?", (wid,))
            d.x("DELETE FROM enroll_codes WHERE worker_id=?", (wid,))
    audit(d, user, "근로자 변경", str(wid), json.dumps(body.model_dump(exclude_none=True), ensure_ascii=False))
    return {"ok": True}


@router.post("/api/workers/{wid}/code")
def new_code(wid: int, user=Depends(current_user), d: Database = Depends(get_db)):
    """6자리 등록코드 (24시간, 한 번만). 새로 만들면 예전 코드는 못 씀"""
    w = d.one("SELECT * FROM workers WHERE id=?", (wid,))
    if not w or not w["active"]:
        raise HTTPException(404, "없거나 중지된 근로자입니다")
    code = f"{secrets.randbelow(10**6):06d}"
    exp = now() + CODE_HOURS * 3600
    d.x("INSERT INTO enroll_codes(worker_id,code_hash,expires_at,created_by,created_at) VALUES(?,?,?,?,?) "
        "ON CONFLICT(worker_id) DO UPDATE SET code_hash=excluded.code_hash, expires_at=excluded.expires_at, "
        "created_by=excluded.created_by, created_at=excluded.created_at",
        (wid, _sha(f"{wid}:{code}"), exp, user["id"], now()))
    audit(d, user, "등록코드 발급", str(wid))
    return {"code": code, "expires_at": exp, "phone": w["phone"], "name": w["name"]}


@router.post("/api/workers/{wid}/disconnect")
def disconnect(wid: int, user=Depends(current_user), d: Database = Depends(get_db)):
    """폰 바꿈·분실: 이 근로자의 모든 폰 연결 끊기 (새 코드로 다시 등록)"""
    d.x("UPDATE devices SET revoked=1 WHERE worker_id=?", (wid,))
    audit(d, user, "폰 연결 끊기", str(wid))
    return {"ok": True}


# =========================== 관리자: 배정 ===========================
class AssignIn(BaseModel):
    worker_id: int
    start_date: str = ""
    end_date: str = ""


def _check_dates(*vals):
    for v in vals:
        if v:
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                raise HTTPException(400, "날짜는 2026-12-06 형식으로")


@router.get("/api/projects/{pid}/assignments")
def list_assignments(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    rows = d.q("SELECT a.id, a.worker_id, w.name, w.phone, w.active, a.start_date, a.end_date, a.zones, a.group_id FROM assignments a "
               "JOIN workers w ON w.id=a.worker_id WHERE a.project_id=? ORDER BY w.name", (pid,))
    from .wmap import load_zones
    for r in rows:
        r["zones"] = load_zones(r["zones"])
    return rows


@router.post("/api/projects/{pid}/assignments")
def assign(pid: str, body: AssignIn, user=Depends(current_user), d: Database = Depends(get_db)):
    if not d.one("SELECT id FROM projects WHERE id=? AND deleted=0", (pid,)):
        raise HTTPException(404, "없는 사업입니다")
    if not d.one("SELECT id FROM workers WHERE id=?", (body.worker_id,)):
        raise HTTPException(404, "없는 근로자입니다")
    _check_dates(body.start_date, body.end_date)
    if body.start_date and body.end_date and body.start_date > body.end_date:
        raise HTTPException(400, "끝날이 시작일보다 빠릅니다")
    d.x("INSERT INTO assignments(worker_id,project_id,start_date,end_date,created_by,created_at) VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(worker_id,project_id) DO UPDATE SET start_date=excluded.start_date, end_date=excluded.end_date",
        (body.worker_id, pid, body.start_date, body.end_date, user["id"], now()))
    audit(d, user, "현장 배정", pid, str(body.worker_id))
    return {"ok": True}


@router.delete("/api/assignments/{aid}")
def unassign(aid: int, user=Depends(current_user), d: Database = Depends(get_db)):
    d.x("DELETE FROM assignments WHERE id=?", (aid,))
    audit(d, user, "배정 해제", str(aid))
    return {"ok": True}


# =========================== 근로자 앱 ===========================
class EnrollIn(BaseModel):
    phone: str
    code: str
    model: str = Field("", max_length=80)
    app_version: str = Field("", max_length=20)


def worker_device(authorization: str | None = Header(None), d: Database = Depends(get_db)):
    tok = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not tok:
        raise HTTPException(401, "등록이 필요합니다")
    row = d.one("SELECT v.id AS device_id, v.revoked, w.* FROM devices v JOIN workers w ON w.id=v.worker_id "
                "WHERE v.token_hash=?", (_sha(tok),))
    if not row or row["revoked"] or not row["active"]:
        raise HTTPException(401, "이 폰의 등록이 끊겼습니다. 관리자에게 새 등록코드를 받으세요")
    d.x("UPDATE devices SET last_seen=? WHERE id=?", (now(), row["device_id"]))
    return row


@router.post("/api/w/enroll")
def enroll(body: EnrollIn, request: Request, d: Database = Depends(get_db)):
    phone = norm_phone(body.phone)
    ip = client_ip(request)
    key = "w:" + phone
    if auth.is_locked(d, key, ip):
        raise HTTPException(429, f"여러 번 틀려 {config.LOCK_MINUTES}분 동안 잠겼습니다")
    w = d.one("SELECT * FROM workers WHERE phone=? AND active=1", (phone,))
    c = d.one("SELECT * FROM enroll_codes WHERE worker_id=?", (w["id"],)) if w else None
    code = re.sub(r"\D", "", body.code or "")
    if not (w and c and c["expires_at"] > now() and secrets.compare_digest(c["code_hash"], _sha(f"{w['id']}:{code}"))):
        d.x("INSERT INTO login_fails(username, ip, at) VALUES(?,?,?)", (key, ip, now()))
        raise HTTPException(401, "휴대폰 번호나 등록코드가 맞지 않습니다 (코드는 24시간 동안 한 번만 쓸 수 있음)")
    tok = secrets.token_urlsafe(32)
    with d.tx():
        d.x("DELETE FROM enroll_codes WHERE worker_id=?", (w["id"],))
        d.x("UPDATE devices SET revoked=1 WHERE worker_id=?", (w["id"],))  # 한 사람 = 폰 하나
        d.x("INSERT INTO devices(worker_id,token_hash,model,app_version,created_at,last_seen) VALUES(?,?,?,?,?,?)",
            (w["id"], _sha(tok), body.model, body.app_version, now(), now()))
    d.x("DELETE FROM login_fails WHERE username=? AND ip=?", (key, ip))
    audit(d, None, "근로자 폰 등록", str(w["id"]), body.model)
    return {"token": tok, "worker": {"id": w["id"], "name": w["name"]}}


def _assigned(d, wid: int, day: str | None = None):
    day = day or _today()
    return d.q("SELECT p.id, p.name, p.year, p.region, a.start_date, a.end_date FROM assignments a "
               "JOIN projects p ON p.id=a.project_id WHERE a.worker_id=? AND p.deleted=0 "
               "AND (a.start_date='' OR a.start_date<=?) AND (a.end_date='' OR a.end_date>=?) ORDER BY p.name",
               (wid, day, day))


@router.get("/api/w/me")
def worker_me(w=Depends(worker_device), d: Database = Depends(get_db)):
    """앱이 켤 때·작업 시작 전에 받음: 이름, 오늘 배정된 사업"""
    return {"worker": {"id": w["id"], "name": w["name"]}, "projects": _assigned(d, w["id"]),
            "server_time": int(now() * 1000)}


async def _json_body(request: Request) -> dict:
    # 받는 중에 크기를 셈 (다 받은 뒤에 세면 아주 큰 본문이 NAS 메모리를 다 씀)
    try:
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            raise HTTPException(413, "묶음이 너무 큽니다")
    except ValueError:
        raise HTTPException(400, "본문 크기가 잘못됐습니다")
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > MAX_BODY:
            raise HTTPException(413, "묶음이 너무 큽니다")
    raw = bytes(buf)
    if request.headers.get("content-encoding", "").lower() == "gzip":
        try:
            dec = gzip.GzipFile(fileobj=__import__("io").BytesIO(raw))
            raw = dec.read(MAX_BODY + 1)
        except (OSError, EOFError):  # 깨지거나 중간에 잘린 압축
            raise HTTPException(400, "압축을 풀 수 없습니다")
    if len(raw) > MAX_BODY:
        raise HTTPException(413, "묶음이 너무 큽니다")
    try:
        return json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(400, "JSON 형식이 아닙니다")


def _f(v, lo=None, hi=None):
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if v != v or (lo is not None and v < lo) or (hi is not None and v > hi):
        return None
    return v


def _ms(v) -> int | None:
    """폰 시각(밀리초). 숫자가 아니거나 말이 안 되면 None"""
    f = _f(v, 1_500_000_000_000, now() * 1000 + 86400_000)
    return int(f) if f is not None else None


@router.post("/api/w/batch")
async def upload_batch(request: Request, w=Depends(worker_device), d: Database = Depends(get_db)):
    """좌표 묶음 받기 (gzip JSON 가능).
    {batch_uuid, session:{uuid, project_id, started_at, app_version, ended_at?, end_reason?}, points:[{seq,t,lat,lon,acc,alt,spd,brg,prov}]}
    → {ok, batch_uuid, stored, duplicate}. ACK 를 받은 묶음만 폰에서 '전송 완료'"""
    body = await _json_body(request)
    bid = str(body.get("batch_uuid") or "")[:64]
    s = body.get("session") or {}
    sid = str(s.get("uuid") or "")[:64]
    if not re.fullmatch(r"[\w-]{8,64}", bid) or not re.fullmatch(r"[\w-]{8,64}", sid):
        raise HTTPException(400, "묶음·세션 번호가 잘못됐습니다")
    pts = body.get("points") or []
    if not isinstance(pts, list) or len(pts) > MAX_BATCH_POINTS:
        raise HTTPException(400, f"좌표는 한 번에 {MAX_BATCH_POINTS}개까지")
    old = d.one("SELECT * FROM gps_batches WHERE batch_uuid=?", (bid,))
    if old:  # 같은 묶음 재전송: 저장은 이미 됨 → 그대로 ACK
        if old["session_uuid"] != sid:
            raise HTTPException(409, "묶음 번호가 다른 세션과 겹칩니다")
        return {"ok": True, "batch_uuid": bid, "stored": 0, "duplicate": True}
    sess = d.one("SELECT * FROM gps_sessions WHERE uuid=?", (sid,))
    if sess and sess["worker_id"] != w["id"]:
        raise HTTPException(403, "다른 근로자의 기록입니다")
    pid = s.get("project_id") or None
    # 이 근로자에게 배정된 사업에만 붙임 (아니면 사업 없음으로 받음 — 좌표는 버리지 않음)
    if pid and not d.one("SELECT 1 FROM assignments WHERE worker_id=? AND project_id=?", (w["id"], str(pid))):
        pid = None
    rows, bad = [], 0
    for p in pts:
        try:
            seq, t = int(p["seq"]), int(p["t"])
        except (KeyError, TypeError, ValueError):
            bad += 1
            continue
        lat, lon = _f(p.get("lat"), -90, 90), _f(p.get("lon"), -180, 180)
        if lat is None or lon is None or seq < 0 or t < 1_500_000_000_000 or t > now() * 1000 + 86400_000:
            bad += 1
            continue
        rows.append((sid, seq, t, lat, lon, _f(p.get("acc"), 0, 100000), _f(p.get("alt"), -1000, 10000),
                     _f(p.get("spd"), 0, 1000), _f(p.get("brg"), 0, 360), str(p.get("prov") or "")[:12]))
    first = min((r[2] for r in rows), default=int(now() * 1000))
    started = _ms(s.get("started_at")) or first   # 이상한 값이 와도 오류로 묶음을 막지 않게 (폰은 ACK 를 못 받으면 계속 다시 보냄)
    ended = _ms(s.get("ended_at"))
    with d.tx():
        if not sess:
            d.x("INSERT INTO gps_sessions(uuid,worker_id,device_id,project_id,started_at,app_version) VALUES(?,?,?,?,?,?)",
                (sid, w["id"], w["device_id"], pid, started, str(s.get("app_version") or "")[:20]))
        cur = d.conn.execute("SELECT total_changes()").fetchone()[0]
        d.conn.executemany("INSERT OR IGNORE INTO gps_points(session_uuid,seq,t,lat,lon,acc,alt,spd,brg,prov) "
                           "VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
        stored = d.conn.execute("SELECT total_changes()").fetchone()[0] - cur
        d.x("UPDATE gps_sessions SET points=(SELECT COUNT(*) FROM gps_points WHERE session_uuid=?), "
            "first_t=(SELECT MIN(t) FROM gps_points WHERE session_uuid=?), last_t=(SELECT MAX(t) FROM gps_points WHERE session_uuid=?), "
            "max_seq=COALESCE((SELECT MAX(seq) FROM gps_points WHERE session_uuid=?), -1), received_at=?, "
            "project_id=COALESCE(project_id, ?) WHERE uuid=?", (sid, sid, sid, sid, now(), pid, sid))
        if ended:
            d.x("UPDATE gps_sessions SET ended_at=?, end_reason=? WHERE uuid=?",
                (ended, str(s.get("end_reason") or "")[:40], sid))
        seqs = [r[1] for r in rows]
        d.x("INSERT INTO gps_batches(batch_uuid,session_uuid,first_seq,last_seq,count,received_at) VALUES(?,?,?,?,?,?)",
            (bid, sid, min(seqs) if seqs else None, max(seqs) if seqs else None, len(rows), now()))
    return {"ok": True, "batch_uuid": bid, "stored": stored, "duplicate": False, "rejected": bad}


# =========================== 관리자: 기록 보기 · GPX ===========================
SESSION_SQL = """
SELECT s.uuid, s.worker_id, w.name AS worker, s.project_id, p.name AS project, s.started_at, s.ended_at,
       s.end_reason, s.points, s.first_t, s.last_t, s.max_seq, s.received_at, s.app_version
FROM gps_sessions s JOIN workers w ON w.id=s.worker_id LEFT JOIN projects p ON p.id=s.project_id
"""


@router.get("/api/gps/sessions")
def sessions(day: str | None = None, project_id: str | None = None, worker_id: int | None = None,
             user=Depends(current_user), d: Database = Depends(get_db)):
    a, b = _day_range(day or _today())
    where, args = ["s.started_at < ? AND COALESCE(s.last_t, s.started_at) >= ?"], [b, a]
    if project_id:
        where.append("s.project_id=?")
        args.append(project_id)
    if worker_id:
        where.append("s.worker_id=?")
        args.append(worker_id)
    rows = d.q(SESSION_SQL + " WHERE " + " AND ".join(where) + " ORDER BY w.name, s.started_at", args)
    for r in rows:
        r["missing"] = max(0, (r["max_seq"] + 1) - r["points"])  # 아직 안 온 좌표 (번호 빈 곳)
    return rows


def _points(d, sid, a=None, b=None):
    q, args = "SELECT seq,t,lat,lon,acc,alt FROM gps_points WHERE session_uuid=?", [sid]
    if a is not None:
        q += " AND t>=? AND t<?"
        args += [a, b]
    return d.q(q + " ORDER BY t, seq", args)


@router.get("/api/gps/sessions/{sid}/points")
def session_points(sid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    if not d.one("SELECT uuid FROM gps_sessions WHERE uuid=?", (sid,)):
        raise HTTPException(404, "없는 기록입니다")
    audit(d, user, "동선 보기", sid)
    return [[p["t"], round(p["lat"], 7), round(p["lon"], 7), p["acc"]] for p in _points(d, sid)]


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{ms % 1000:03d}Z"


def gpx_xml(tracks: list[tuple[str, str, list[dict]]]) -> str:
    """tracks: (이름, 설명, 좌표들). 5분 넘게 빈 곳은 trkseg 를 나눔. 정확도(m)는 확장 요소"""
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<gpx version="1.1" creator="forest-server" xmlns="http://www.topografix.com/GPX/1/1" '
           'xmlns:fx="https://forest-gpx.local/gpx/1">',
           f"  <metadata><time>{_iso(int(now() * 1000))}</time></metadata>"]
    for name, desc, pts in tracks:
        out.append(f"  <trk><name>{escape(name)}</name><desc>{escape(desc)}</desc>")
        prev = None
        for p in pts:
            if prev is None or p["t"] - prev > GAP_SPLIT_MS:
                if prev is not None:
                    out.append("    </trkseg>")
                out.append("    <trkseg>")
            ele = f"<ele>{p['alt']:.1f}</ele>" if p.get("alt") is not None else ""
            ext = f"<extensions><fx:acc>{p['acc']:.1f}</fx:acc></extensions>" if p.get("acc") is not None else ""
            out.append(f'      <trkpt lat="{p["lat"]:.7f}" lon="{p["lon"]:.7f}">{ele}<time>{_iso(p["t"])}</time>{ext}</trkpt>')
            prev = p["t"]
        if prev is not None:
            out.append("    </trkseg>")
        out.append("  </trk>")
    out.append("</gpx>")
    return "\n".join(out) + "\n"


@router.get("/api/gps/gpx")
def gpx(day: str | None = None, worker_id: int | None = None, project_id: str | None = None,
        session: str | None = None, user=Depends(current_user), d: Database = Depends(get_db)):
    """근로자·날짜(·사업)별 또는 세션 하나의 GPX. 파일 이름: 20261206_사업명_근로자번호.gpx"""
    if session:
        ss = d.q(SESSION_SQL + " WHERE s.uuid=?", (session,))
        a = b = None
        day = day or (datetime.fromtimestamp(ss[0]["started_at"] / 1000, KST).strftime("%Y-%m-%d") if ss else _today())
    else:
        if not worker_id:
            raise HTTPException(400, "근로자를 고르세요")
        day = day or _today()
        a, b = _day_range(day)
        ss = sessions(day, project_id, worker_id, user, d)
    if not ss:
        raise HTTPException(404, "그날 기록이 없습니다")
    tracks = []
    for s in ss:
        st = datetime.fromtimestamp(s["started_at"] / 1000, KST).strftime("%H:%M")
        tracks.append((f"{s['worker']} {day} {st}", f"{s['project'] or '사업 없음'}", _points(d, s["uuid"], a, b)))
    proj = ss[0]["project"] if (project_id or session) else ("여러사업" if len({s["project"] for s in ss}) > 1 else ss[0]["project"])
    fn = f"{day.replace('-', '')}_{names.safe_name(proj or '사업없음', '사업', 60)}_{ss[0]['worker_id']}.gpx"
    audit(d, user, "GPX 받기", fn)
    return Response(gpx_xml(tracks), media_type="application/gpx+xml",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fn)}"})


@router.get("/api/gps/today")
def today(project_id: str | None = None, user=Depends(current_user), d: Database = Depends(get_db)):
    """오늘 근로자별: 기록 중인지, 마지막 기록 시각, 마지막으로 받은 때 (30분 묶음이라 늦을 수 있음)"""
    a, b = _day_range(_today())
    args = [a]
    q = (SESSION_SQL + " WHERE COALESCE(s.last_t, s.started_at) >= ?")
    if project_id:
        q += " AND s.project_id=?"
        args.append(project_id)
    rows = d.q(q + " ORDER BY s.started_at", args)
    by: dict[int, dict] = {}
    for r in rows:
        w = by.setdefault(r["worker_id"], {"worker_id": r["worker_id"], "worker": r["worker"], "sessions": 0,
                                           "recording": False, "last_t": None, "received_at": None, "project": r["project"]})
        w["sessions"] += 1
        w["recording"] = w["recording"] or r["ended_at"] is None
        w["last_t"] = max(filter(None, [w["last_t"], r["last_t"]]), default=None)
        w["received_at"] = max(filter(None, [w["received_at"], r["received_at"]]), default=None)
        w["project"] = r["project"] or w["project"]
    return list(by.values())
