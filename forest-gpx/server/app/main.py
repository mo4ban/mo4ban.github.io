"""산림사업 서버 (시놀로지 NAS 도커)

여러 PC 의 통합 프로그램 · 관리자 웹앱 · 근로자 GPS 앱이 함께 쓰는 사업 원본.
사업 정보는 SQLite, 사업 파일은 NAS 공유 폴더 /<연도>/<사업명>/<종류>/ 에 저장.
"""
import hashlib
import json
import logging
import os
import secrets
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import auth, config, names, perms
from .db import Database, now

log = logging.getLogger("forest")


@asynccontextmanager
async def lifespan(_app):
    _startup()
    yield


app = FastAPI(title=config.NAME, version=config.VERSION, docs_url=None,
              redoc_url=None, openapi_url=None, lifespan=lifespan)
db: Database | None = None
_folder_lock = threading.Lock()


@app.middleware("http")
async def _security_headers(request, call_next):
    res = await call_next(request)
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["X-Frame-Options"] = "DENY"
    res.headers["Referrer-Policy"] = "no-referrer"
    # 관리자 휴대폰 화면(/m)은 지도 바탕 그림(구글·오픈스트리트맵 타일)만 밖에서 받음.
    # blob: = 로그인 토큰을 붙여 받은 사업분석 사진 (폰 안에서 만든 주소)
    img = "'self' data:" + (" blob: https://mt0.google.com https://mt1.google.com https://mt2.google.com https://mt3.google.com"
                            " https://tile.openstreetmap.org" if request.url.path.startswith("/m") else "")
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        f"style-src 'self' 'unsafe-inline'; img-src {img}; frame-ancestors 'none'")
    if request.url.path.startswith("/api/") and "Cache-Control" not in res.headers:
        res.headers["Cache-Control"] = "no-store"
    return res


def get_db() -> Database:
    return db


def _startup():
    global db
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    config.FILES_ROOT.mkdir(parents=True, exist_ok=True)
    db = Database(config.STATE_DIR / "forest.db")
    _bootstrap_admin(db)
    auth.purge(db)


def _bootstrap_admin(d: Database):
    """처음 실행: 관리자 계정을 만들고 비밀번호를 파일로 남김 (로그에는 안 남김)"""
    if d.one("SELECT id FROM users LIMIT 1"):
        return
    user = os.environ.get("ADMIN_USER", "admin")
    pw = os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(12)
    d.x("INSERT INTO users(username,display_name,pw_hash,role,created_at) "
        "VALUES(?,?,?,?,?)", (user, "관리자", auth.hash_password(pw), "admin", now()))
    if not os.environ.get("ADMIN_PASSWORD"):
        f = config.STATE_DIR / "처음_관리자_비밀번호.txt"
        f.write_text(f"아이디: {user}\n비밀번호: {pw}\n"
                     "통합 프로그램에서 이 계정으로 연결한 뒤 비밀번호를 바꾸고 이 파일을 지우세요.\n",
                     "utf-8")
        os.chmod(f, 0o600)


def audit(d: Database, user, action: str, target: str = "", detail: str = ""):
    d.x("INSERT INTO audit(at,user_id,action,target,detail) VALUES(?,?,?,?,?)",
        (now(), user["id"] if user else None, action, target, detail[:500]))


# ---- 로그인 ----
def current_user(authorization: str | None = Header(None), d: Database = Depends(get_db)):
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else None
    user = auth.user_for_token(d, token)
    if not user:
        raise HTTPException(401, "로그인이 필요합니다")
    user["_token"] = token
    return user


def admin_user(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "관리자만 할 수 있습니다")
    return user


def public_user(u):
    return {k: u[k] for k in ("id", "username", "display_name", "role")}


def client_ip(request: Request) -> str:
    """X-Forwarded-For 의 맨 오른쪽 값 = 시놀로지 역방향 프록시가 직접 붙인 값"""
    xff = request.headers.get("x-forwarded-for", "")
    last = xff.split(",")[-1].strip() if xff else ""
    if last:
        return last[:64]
    return request.client.host if request.client else ""


class LoginIn(BaseModel):
    username: str
    password: str
    device: str | None = None


@app.get("/api/health")
def health():
    from .wmap import load_key
    return {"ok": True, "name": config.NAME, "version": config.VERSION, "map_key": bool(load_key()[0])}


@app.post("/api/login")
def login(body: LoginIn, request: Request, d: Database = Depends(get_db)):
    token, user = auth.login(d, body.username, body.password, body.device, client_ip(request))
    if not token:
        raise HTTPException(401, user)
    return {"token": token, "user": public_user(user)}


@app.post("/api/logout")
def logout(user=Depends(current_user), d: Database = Depends(get_db)):
    auth.logout(d, user["_token"])
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return public_user(user)


class PasswordIn(BaseModel):
    current: str
    new: str


@app.post("/api/me/password")
def change_password(body: PasswordIn, user=Depends(current_user), d: Database = Depends(get_db)):
    if not auth.verify_password(body.current, user["pw_hash"]):
        raise HTTPException(400, "지금 비밀번호가 틀렸습니다")
    err = auth.check_password_rules(body.new)
    if err:
        raise HTTPException(400, err)
    d.x("UPDATE users SET pw_hash=? WHERE id=?", (auth.hash_password(body.new), user["id"]))
    d.x("DELETE FROM tokens WHERE user_id=? AND hash<>?",
        (user["id"], auth._token_hash(user["_token"])))
    return {"ok": True}


# ---- 직원 계정 (관리자) ----
class UserIn(BaseModel):
    username: str = Field(min_length=2, max_length=40)
    display_name: str = Field(min_length=1, max_length=40)
    password: str
    role: str = "staff"


class UserPatch(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=40)
    password: str | None = None
    role: str | None = None
    active: bool | None = None


@app.get("/api/admin/users")
def list_users(_=Depends(admin_user), d: Database = Depends(get_db)):
    return d.q("SELECT id,username,display_name,role,active,created_at FROM users ORDER BY id")


@app.post("/api/admin/users")
def add_user(body: UserIn, admin=Depends(admin_user), d: Database = Depends(get_db)):
    if body.role not in ("admin", "staff"):
        raise HTTPException(400, "역할은 admin 또는 staff")
    err = auth.check_password_rules(body.password)
    if err:
        raise HTTPException(400, err)
    if d.one("SELECT id FROM users WHERE username=?", (body.username.strip(),)):
        raise HTTPException(409, "이미 있는 아이디입니다")
    uid = d.x("INSERT INTO users(username,display_name,pw_hash,role,created_at) VALUES(?,?,?,?,?)",
              (body.username.strip(), body.display_name.strip(),
               auth.hash_password(body.password), body.role, now()))
    audit(d, admin, "직원 추가", str(uid), body.username)
    return {"id": uid}


@app.patch("/api/admin/users/{uid}")
def patch_user(uid: int, body: UserPatch, admin=Depends(admin_user), d: Database = Depends(get_db)):
    u = d.one("SELECT * FROM users WHERE id=?", (uid,))
    if not u:
        raise HTTPException(404, "없는 계정입니다")
    if uid == admin["id"] and (body.active is False or body.role == "staff"):
        raise HTTPException(400, "자기 계정은 중지하거나 관리자를 해제할 수 없습니다")
    if body.role is not None and body.role not in ("admin", "staff"):
        raise HTTPException(400, "역할은 admin 또는 staff")
    if body.password is not None:  # 하나라도 틀리면 아무것도 바꾸지 않게 먼저 확인
        err = auth.check_password_rules(body.password)
        if err:
            raise HTTPException(400, err)
    if body.display_name is not None:
        d.x("UPDATE users SET display_name=? WHERE id=?", (body.display_name.strip(), uid))
    if body.role is not None:
        d.x("UPDATE users SET role=? WHERE id=?", (body.role, uid))
    if body.password is not None:
        d.x("UPDATE users SET pw_hash=? WHERE id=?", (auth.hash_password(body.password), uid))
        auth.revoke_user_tokens(d, uid)
    if body.active is not None:
        d.x("UPDATE users SET active=? WHERE id=?", (1 if body.active else 0, uid))
        if not body.active:
            auth.revoke_user_tokens(d, uid)
    audit(d, admin, "직원 변경", str(uid),
          json.dumps(body.model_dump(exclude_none=True, exclude={"password"}), ensure_ascii=False))
    return {"ok": True}


# ---- 사업 ----
PROJECT_FIELDS = ("name", "year", "region", "client", "start_date", "end_date",
                  "status", "memo", "links")


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    year: int = Field(ge=2000, le=2100)
    region: str = Field("", max_length=80)
    client: str = Field("", max_length=80)
    start_date: str = Field("", max_length=10)
    end_date: str = Field("", max_length=10)
    status: str = "진행 중"
    memo: str = Field("", max_length=2000)
    links: dict = Field(default_factory=dict)
    force: bool = False  # 비슷한 사업이 있어도 새로 만들기


class ProjectPatch(BaseModel):
    rev: int  # 내가 마지막으로 본 변경 번호 (다른 PC 가 먼저 고쳤으면 409)
    name: str | None = Field(None, min_length=1, max_length=120)
    year: int | None = Field(None, ge=2000, le=2100)
    region: str | None = Field(None, max_length=80)
    client: str | None = Field(None, max_length=80)
    start_date: str | None = Field(None, max_length=10)
    end_date: str | None = Field(None, max_length=10)
    status: str | None = None
    memo: str | None = Field(None, max_length=2000)
    links: dict | None = None


PROJECT_SQL = """
SELECT p.*, cu.display_name AS created_by_name, uu.display_name AS updated_by_name,
       (SELECT COUNT(*) FROM project_files f WHERE f.project_id=p.id AND f.deleted=0) AS files
FROM projects p
LEFT JOIN users cu ON cu.id=p.created_by
LEFT JOIN users uu ON uu.id=p.updated_by
"""


def _project_out(row):
    if row is None:
        return None
    row = dict(row)
    row["links"] = json.loads(row.get("links") or "{}")
    row["deleted"] = bool(row["deleted"])
    row.pop("norm", None)
    return row


def _get_project(d, pid, include_deleted=False):
    row = d.one(PROJECT_SQL + " WHERE p.id=?", (pid,))
    if not row or (row["deleted"] and not include_deleted):
        raise HTTPException(404, "없는 사업입니다")
    return row


def _check_fields(body):
    if body.status is not None and body.status not in config.STATUSES:
        raise HTTPException(400, "상태는 " + " · ".join(config.STATUSES) + " 중 하나")
    for k in ("start_date", "end_date"):
        v = getattr(body, k)
        if v:
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                raise HTTPException(400, "날짜는 2026-12-06 형식으로")
    if body.links is not None and len(json.dumps(body.links, ensure_ascii=False)) > 4000:
        raise HTTPException(400, "연결 정보가 너무 깁니다")


def _similar(d, name: str, year: int | None, exclude: str | None = None, limit=5, min_score=0.6):
    rows = d.q("SELECT id,name,year,status,norm FROM projects WHERE deleted=0")
    key = names.norm(name)
    out = []
    for r in rows:
        if r["id"] == exclude:
            continue
        s = 1.0 if r["norm"] == key else names.name_score(name, r["name"])
        if year and r["year"] != year:
            s -= 0.05  # 연도가 다르면 조금 낮게 (해마다 같은 이름 사업이 있음)
        if s >= min_score:
            out.append({"id": r["id"], "name": r["name"], "year": r["year"],
                        "status": r["status"], "score": round(s, 3)})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def _new_folder(d, year: int, name: str) -> str:
    base = f"{year}/{names.safe_name(name, '사업')}"
    folder, n = base, 2
    while (d.one("SELECT id FROM projects WHERE folder=?", (folder,))
           or (config.FILES_ROOT / folder).exists()):
        folder = f"{base} ({n})"
        n += 1
    return folder


def _project_dir(row) -> Path:
    root = config.FILES_ROOT.resolve()
    p = (root / row["folder"]).resolve()
    if root not in p.parents:
        raise HTTPException(500, "사업 폴더 경로가 잘못됐습니다")
    return p


@app.get("/api/projects")
def list_projects(year: int | None = None, status: str | None = None, q: str = "",
                  since: int = 0, user=Depends(current_user), d: Database = Depends(get_db)):
    """since: 마지막으로 받은 변경 번호 → 그 뒤로 바뀐 사업만 (지운 것 포함, deleted=true)"""
    rev = d.current_rev()
    where, args = ["p.rev > ?"], [since]
    if not since:
        where.append("p.deleted=0")
    if year:
        where.append("p.year=?")
        args.append(year)
    if status:
        where.append("p.status=?")
        args.append(status)
    rows = d.q(PROJECT_SQL + " WHERE " + " AND ".join(where)
               + " ORDER BY p.year DESC, p.updated_at DESC", args)
    items = [_project_out(r) for r in rows]
    if q.strip():
        key = names.norm(q)
        items = [i for i in items if key in names.norm(i["name"] + i["region"] + i["client"])]
    return {"rev": rev, "items": items}


@app.get("/api/projects/years")
def project_years(user=Depends(current_user), d: Database = Depends(get_db)):
    return d.q("SELECT year, COUNT(*) AS projects FROM projects WHERE deleted=0 "
               "GROUP BY year ORDER BY year DESC")


@app.get("/api/projects/match")
def match_projects(name: str, year: int | None = None, user=Depends(current_user),
                   d: Database = Depends(get_db)):
    """'이 사업에 저장' 때 비슷한 사업 제안 (자동으로 합치지 않음)"""
    return {"items": _similar(d, name, year)}


@app.post("/api/projects")
def create_project(body: ProjectIn, user=Depends(current_user), d: Database = Depends(get_db)):
    _check_fields(body)
    name = " ".join(body.name.split())
    if not body.force:
        sim = [s for s in _similar(d, name, body.year) if s["score"] >= 0.9]
        if sim:
            raise HTTPException(409, {"message": "비슷한 사업이 이미 있습니다", "similar": sim})
    pid = str(uuid.uuid4())
    t = now()
    with _folder_lock:
        folder = _new_folder(d, body.year, name)
        perms.ensure_dir(config.FILES_ROOT / folder)
        with d.tx():
            rev = d.next_rev()
            d.x("INSERT INTO projects(id,name,norm,year,region,client,start_date,end_date,status,"
                "memo,links,folder,created_by,created_at,updated_by,updated_at,rev) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, name, names.norm(name), body.year, body.region.strip(), body.client.strip(),
                 body.start_date, body.end_date, body.status, body.memo,
                 json.dumps(body.links, ensure_ascii=False), folder,
                 user["id"], t, user["id"], t, rev))
    audit(d, user, "사업 만들기", pid, name)
    return _project_out(_get_project(d, pid))


@app.get("/api/projects/{pid}")
def get_project(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    return _project_out(_get_project(d, pid))


@app.patch("/api/projects/{pid}")
def patch_project(pid: str, body: ProjectPatch, user=Depends(current_user),
                  d: Database = Depends(get_db)):
    _check_fields(body)
    changes = body.model_dump(exclude_none=True, exclude={"rev"})
    if "name" in changes:
        changes["name"] = " ".join(changes["name"].split())
        changes["norm"] = names.norm(changes["name"])
    if "links" in changes:
        changes["links"] = json.dumps(changes["links"], ensure_ascii=False)
    with d.tx():
        row = d.one("SELECT rev, deleted FROM projects WHERE id=?", (pid,))
        if not row or row["deleted"]:
            raise HTTPException(404, "없는 사업입니다")
        if row["rev"] != body.rev:
            raise HTTPException(409, {"message": "다른 PC 에서 먼저 바뀌었습니다. 다시 불러온 뒤 고쳐 주세요",
                                      "project": _project_out(_get_project(d, pid))})
        if changes:
            rev = d.next_rev()
            sets = ", ".join(f"{k}=?" for k in changes)
            d.x(f"UPDATE projects SET {sets}, updated_by=?, updated_at=?, rev=? WHERE id=?",
                (*changes.values(), user["id"], now(), rev, pid))
    if changes:
        changes.pop("norm", None)
        audit(d, user, "사업 고침", pid, json.dumps(changes, ensure_ascii=False))
    return _project_out(_get_project(d, pid))


@app.delete("/api/projects/{pid}")
def delete_project(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    """목록에서만 지움 (NAS 폴더·파일은 그대로 둠). 만든 사람 또는 관리자만"""
    row = _get_project(d, pid)
    if user["role"] != "admin" and row["created_by"] != user["id"]:
        raise HTTPException(403, "만든 사람이나 관리자만 지울 수 있습니다")
    with d.tx():
        d.x("UPDATE projects SET deleted=1, rev=?, updated_by=?, updated_at=? WHERE id=?",
            (d.next_rev(), user["id"], now(), pid))
    audit(d, user, "사업 지움", pid, row["name"])
    return {"ok": True}


@app.post("/api/projects/{pid}/restore")
def restore_project(pid: str, admin=Depends(admin_user), d: Database = Depends(get_db)):
    _get_project(d, pid, include_deleted=True)
    with d.tx():
        d.x("UPDATE projects SET deleted=0, rev=?, updated_by=?, updated_at=? WHERE id=?",
            (d.next_rev(), admin["id"], now(), pid))
    audit(d, admin, "사업 되살림", pid)
    return _project_out(_get_project(d, pid))


# ---- 사업 파일 ----
def _bump(d, pid, user):
    """파일이 바뀌면 사업 변경 번호도 올려서 다른 PC 가 알게"""
    with d.tx():
        d.x("UPDATE projects SET rev=?, updated_by=?, updated_at=? WHERE id=?",
            (d.next_rev(), user["id"], now(), pid))


@app.get("/api/projects/{pid}/files")
def list_files(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    _get_project(d, pid)
    return d.q("SELECT f.id,f.kind,f.name,f.size,f.sha256,f.source,f.device,f.created_at,"
               "u.display_name AS uploaded_by FROM project_files f "
               "LEFT JOIN users u ON u.id=f.uploaded_by "
               "WHERE f.project_id=? AND f.deleted=0 ORDER BY f.kind, f.created_at DESC", (pid,))


def _unique(folder: Path, name: str, taken: set[str]) -> str:
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    cand, n = name, 2
    while cand in taken or (folder / cand).exists():
        cand = f"{stem} ({n}){'.' + ext if ext else ''}"
        n += 1
    return cand


def _to_trash(path: Path) -> None:
    trash = config.FILES_ROOT / config.TRASH_DIR
    perms.ensure_dir(trash)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    os.replace(path, trash / f"{stamp}_{secrets.token_hex(3)}_{path.name}")


@app.post("/api/projects/{pid}/files")
def upload_file(pid: str, file: UploadFile = File(...), kind: str = Form("기타"),
                source: str = Form(""), device: str = Form(""), replace: bool = Form(False),
                user=Depends(current_user), d: Database = Depends(get_db)):
    """replace=true: 같은 이름 파일을 새것으로 (예전 것은 휴지통). 아니면 '이름 (2)'"""
    row = _get_project(d, pid)
    if kind not in config.FILE_KINDS:
        raise HTTPException(400, "종류는 " + " · ".join(config.FILE_KINDS) + " 중 하나")
    name = names.safe_name(file.filename or "", "파일", 120)
    folder = _project_dir(row) / kind
    perms.ensure_dir(folder)
    tmp = folder / f".받는중-{secrets.token_hex(6)}"
    h, size, limit = hashlib.sha256(), 0, config.MAX_UPLOAD_MB * 1024 * 1024
    try:
        with open(tmp, "wb") as out:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"파일이 {config.MAX_UPLOAD_MB}MB 보다 큽니다")
                h.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        with _folder_lock:
            old = d.one("SELECT id FROM project_files WHERE project_id=? AND kind=? AND name=? "
                        "AND deleted=0", (pid, kind, name))
            if old and replace:
                if (folder / name).exists():
                    _to_trash(folder / name)
                d.x("UPDATE project_files SET deleted=1 WHERE id=?", (old["id"],))
            else:
                taken = {r["name"] for r in d.q(
                    "SELECT name FROM project_files WHERE project_id=? AND kind=?", (pid, kind))}
                name = _unique(folder, name, taken)
            # 지운 파일과 같은 이름을 다시 쓰면 예전 줄은 이름을 비켜 둠 (UNIQUE)
            d.x("UPDATE project_files SET name=name||'#'||id WHERE project_id=? AND kind=? "
                "AND name=? AND deleted=1", (pid, kind, name))
            os.replace(tmp, folder / name)
            perms.fit_permissions(folder / name)
            fid = d.x("INSERT INTO project_files(project_id,kind,name,size,sha256,source,"
                      "uploaded_by,device,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                      (pid, kind, name, size, h.hexdigest(), source[:40], user["id"],
                       device[:80], now()))
    finally:
        if tmp.exists():
            tmp.unlink()
    _bump(d, pid, user)
    audit(d, user, "파일 올림", pid, f"{kind}/{name}")
    return {"id": fid, "kind": kind, "name": name, "size": size, "sha256": h.hexdigest()}


def _file_row(d, pid, fid):
    f = d.one("SELECT * FROM project_files WHERE id=? AND project_id=? AND deleted=0", (fid, pid))
    if not f:
        raise HTTPException(404, "없는 파일입니다")
    return f


@app.get("/api/projects/{pid}/files/{fid}")
def download_file(pid: str, fid: int, user=Depends(current_user), d: Database = Depends(get_db)):
    row = _get_project(d, pid)
    f = _file_row(d, pid, fid)
    path = _project_dir(row) / f["kind"] / f["name"]
    if not path.is_file():
        raise HTTPException(410, "NAS 폴더에서 파일이 지워졌습니다")
    return FileResponse(path, filename=f["name"], media_type="application/octet-stream")


def parse_boundary_gpx(data: bytes) -> list[dict]:
    """경계추출 GPX 의 트랙(구역)마다 {name, coords:[[위도, 경도], ...]}"""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(data)
    local = lambda el: el.tag.rsplit("}", 1)[-1]  # noqa: E731
    out = []
    for trk in [e for e in root.iter() if local(e) in ("trk", "rte")]:
        nm = next((c.text or "" for c in trk if local(c) == "name"), "")
        coords = []
        for p in (e for e in trk.iter() if local(e) in ("trkpt", "rtept")):
            try:
                coords.append([round(float(p.get("lat")), 7), round(float(p.get("lon")), 7)])
            except (TypeError, ValueError):
                pass
        if len(coords) >= 2:
            out.append({"name": nm.strip(), "coords": coords})
    return out


@app.get("/api/projects/{pid}/boundary")
def project_boundary(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    """사업 경계 = 사업 파일 중 종류 '경계'인 GPX (관리자 휴대폰 지도·작업구역 고르기). 트랙마다 key = 파일#번호.
    바꾼 구역 이름(구역 메모)·색도 사업 전체 것을 다 붙임: note = 폰에 보이기로 켠 이름, color = 구역 색 (비면 기본)"""
    from .wmap import zone_notes, zone_tracks
    name, tracks = zone_tracks(d, pid)
    notes = zone_notes(d, pid)
    for t in tracks:
        n = notes.get(t["key"], {})
        t["note"] = n.get("text", "") if n.get("show") else ""
        t["color"] = n.get("color", "")
    return {"name": name, "tracks": tracks}


@app.delete("/api/projects/{pid}/files/{fid}")
def delete_file(pid: str, fid: int, user=Depends(current_user), d: Database = Depends(get_db)):
    row = _get_project(d, pid)
    f = _file_row(d, pid, fid)
    path = _project_dir(row) / f["kind"] / f["name"]
    with _folder_lock:
        if path.exists():
            _to_trash(path)
        d.x("UPDATE project_files SET deleted=1 WHERE id=?", (fid,))
    _bump(d, pid, user)
    audit(d, user, "파일 지움", pid, f"{f['kind']}/{f['name']}")
    return {"ok": True}


# ---- 근로자 GPS (gps.py) ----
from . import gps  # noqa: E402  (위의 로그인 함수를 씀)

app.include_router(gps.router)

# ---- 관리자 휴대폰 화면 (/m, 홈 화면에 추가하는 웹앱) ----
from . import mobile  # noqa: E402

app.include_router(mobile.router)

# ---- 근로자 앱 지도 (작업구역·지번·리 경계) ----
from . import wmap  # noqa: E402

app.include_router(wmap.router)

# ---- 폰 도면 (근로자 앱 도면 겹쳐 보기) ----
from . import drawings  # noqa: E402

app.include_router(drawings.router)

# ---- 폰 웹 전체 메뉴 (사업분석·필지·입찰, 조회만) ----
from . import mweb  # noqa: E402

app.include_router(mweb.router)
