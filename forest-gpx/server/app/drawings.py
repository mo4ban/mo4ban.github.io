"""도면 겹쳐 보기 (근로자 앱)

- 사무실 프로그램이 경계추출에서 저장한 도면으로 '그림 조각'(타일 zip) 또는 '선·글자'(GeoJSON)를 만들어 올림.
- 결과물은 사업 폴더 `폰도면/{id}_v{판}.zip|geojson` 파일 하나. 다시 올리면 판이 올라가고 옛 파일은 지움.
- 근로자는 도면마다 허용된 사람만, 그리고 그 사업에 지금 배정돼 있을 때만 받음 (요청마다 확인).
표준 라이브러리만 씀.
"""
import json
import os
import re
import secrets
import threading
import zipfile
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import config, perms
from .db import Database, now
from .gps import _assigned, worker_device
from .main import _get_project, _project_dir, audit, current_user, get_db

router = APIRouter()

MAX_TILES = 200 * 1024 * 1024
MAX_VECTOR = 10 * 1024 * 1024
FOLDER = "폰도면"
PALETTE = {"", "#FFD60A", "#FF3B30", "#0A84FF", "#30D158", "#C6FF00", "#FF9F0A",
           "#BF5AF2", "#FF2D95", "#64D2FF", "#FFFFFF", "#111111", "#8E8E93"}
WIDTHS = {"thin", "normal", "bold"}
TILE_NAME = re.compile(r"\d{1,2}/\d{1,7}/\d{1,7}\.png")
_lock = threading.Lock()


class Layer(BaseModel):
    key: str = Field(..., max_length=255)
    name: str = Field(..., min_length=1, max_length=40)
    color: str = ""      # '' = 원래 색 (그림 조각은 PC 가 이미 칠함, 범례에는 PC 가 원래 색을 넣어 보냄)
    width: str = "normal"
    on: bool = True


class DrawingIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    mode: str = "tiles"
    layers: list[Layer] = Field(default_factory=list, max_length=2000)
    bounds: list[float] = Field(default_factory=list, max_length=4)
    source: dict = Field(default_factory=dict)


class DrawingPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    layers: list[Layer] | None = Field(None, max_length=2000)


class WorkersIn(BaseModel):
    worker_ids: list[int] = Field(default_factory=list, max_length=500)


def _check_layers(layers):
    for ly in layers or []:
        if ly.width not in WIDTHS or (ly.color not in PALETTE and not re.fullmatch(r"#[0-9A-F]{6}", ly.color)):
            raise HTTPException(400, f"'{ly.name}' 색이나 굵기가 맞지 않습니다")


def _check_mode(mode: str):
    if mode not in ("tiles", "vector"):
        raise HTTPException(400, "방식은 tiles · vector 중 하나")


def _row(d: Database, did: int) -> dict:
    r = d.one("SELECT * FROM drawings WHERE id=?", (did,))
    if not r:
        raise HTTPException(404, "없는 도면입니다")
    return r


def _out(d: Database, r: dict) -> dict:
    ws = [x["worker_id"] for x in d.q("SELECT worker_id FROM drawing_access WHERE drawing_id=? ORDER BY worker_id",
                                      (r["id"],))]
    return {"id": r["id"], "name": r["name"], "mode": r["mode"], "version": r["version"],
            "layers": json.loads(r["layers"] or "[]"), "bounds": json.loads(r["bounds"] or "[]"),
            "source": json.loads(r["source"] or "{}"), "size": r["size"], "workers": ws,
            "updated_at": r["updated_at"]}


def _folder(d: Database, r: dict) -> Path:
    return _project_dir(_get_project(d, r["project_id"])) / FOLDER


def _file(d: Database, r: dict) -> Path | None:
    return (_folder(d, r) / r["file"]) if r["file"] else None


# =========================== 관리자 ===========================
@router.get("/api/projects/{pid}/drawings")
def list_drawings(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    _get_project(d, pid)
    return {"drawings": [_out(d, r) for r in d.q("SELECT * FROM drawings WHERE project_id=? ORDER BY id", (pid,))]}


@router.post("/api/projects/{pid}/drawings")
def add_drawing(pid: str, body: DrawingIn, user=Depends(current_user), d: Database = Depends(get_db)):
    _get_project(d, pid)
    _check_mode(body.mode)
    _check_layers(body.layers)
    t = now()
    did = d.x("INSERT INTO drawings(project_id,name,mode,layers,bounds,source,created_by,created_at,updated_at) "
              "VALUES(?,?,?,?,?,?,?,?,?)",
              (pid, body.name, body.mode, json.dumps([ly.model_dump() for ly in body.layers], ensure_ascii=False),
               json.dumps(body.bounds), json.dumps(body.source, ensure_ascii=False)[:2000], user["id"], t, t))
    audit(d, user, "폰 도면 만듦", pid, body.name)
    return {"id": did}


@router.patch("/api/drawings/{did}")
def patch_drawing(did: int, body: DrawingPatch, user=Depends(current_user), d: Database = Depends(get_db)):
    r = _row(d, did)
    if body.name is not None:
        d.x("UPDATE drawings SET name=?, updated_at=? WHERE id=?", (body.name, now(), did))
    if body.layers is not None:
        _check_layers(body.layers)
        d.x("UPDATE drawings SET layers=?, updated_at=? WHERE id=?",
            (json.dumps([ly.model_dump() for ly in body.layers], ensure_ascii=False), now(), did))
    audit(d, user, "폰 도면 고침", r["project_id"], str(did))
    return _out(d, _row(d, did))


@router.put("/api/drawings/{did}/workers")
def set_workers(did: int, body: WorkersIn, user=Depends(current_user), d: Database = Depends(get_db)):
    r = _row(d, did)
    ok = {x["worker_id"] for x in d.q("SELECT worker_id FROM assignments WHERE project_id=?", (r["project_id"],))}
    bad = [w for w in body.worker_ids if w not in ok]
    if bad:
        raise HTTPException(400, "이 사업에 배정되지 않은 근로자가 있습니다")
    with d.tx():
        d.x("DELETE FROM drawing_access WHERE drawing_id=?", (did,))
        for w in sorted(set(body.worker_ids)):
            d.x("INSERT INTO drawing_access(drawing_id, worker_id) VALUES(?,?)", (did, w))
    audit(d, user, "폰 도면 허용", r["project_id"], f"{did}: {len(set(body.worker_ids))}명")
    return {"ok": True}


@router.put("/api/drawings/{did}/content")
async def put_content(did: int, mode: str, request: Request, user=Depends(current_user),
                      d: Database = Depends(get_db)):
    r = _row(d, did)
    _check_mode(mode)
    limit = MAX_TILES if mode == "tiles" else MAX_VECTOR
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(413, f"{limit // (1024 * 1024)}MB 보다 큽니다. 레이어를 덜 고르세요")
    folder = _folder(d, r)
    perms.ensure_dir(folder)
    tmp = folder / f".받는중-{secrets.token_hex(6)}"
    size = 0
    try:
        with open(tmp, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"{limit // (1024 * 1024)}MB 보다 큽니다. 레이어를 덜 고르세요")
                f.write(chunk)
        if mode == "tiles":
            if not zipfile.is_zipfile(tmp):
                raise HTTPException(400, "그림 조각 묶음(zip)이 아닙니다")
            with zipfile.ZipFile(tmp) as z:
                if not all(TILE_NAME.fullmatch(n) for n in z.namelist()):
                    raise HTTPException(400, "그림 조각 이름이 맞지 않습니다")
        else:
            try:
                fc = json.loads(tmp.read_bytes())
            except ValueError:
                raise HTTPException(400, "GeoJSON 형식이 아닙니다")
            if not isinstance(fc, dict) or fc.get("type") != "FeatureCollection":
                raise HTTPException(400, "GeoJSON FeatureCollection 이 아닙니다")
        with _lock:
            r = _row(d, did)
            ver = r["version"] + 1
            name = f"{did}_v{ver}." + ("zip" if mode == "tiles" else "geojson")
            os.replace(tmp, folder / name)
            perms.fit_permissions(folder / name)
            old = _file(d, r)
            d.x("UPDATE drawings SET version=?, mode=?, file=?, size=?, updated_at=? WHERE id=?",
                (ver, mode, name, size, now(), did))
            if old and old.name != name and old.exists():
                old.unlink()
    finally:
        if tmp.exists():
            tmp.unlink()
    audit(d, user, "폰 도면 올림", r["project_id"], f"{did} v{ver} {size // 1024}KB")
    return {"version": ver, "size": size}


@router.delete("/api/drawings/{did}")
def delete_drawing(did: int, user=Depends(current_user), d: Database = Depends(get_db)):
    r = _row(d, did)
    f = _file(d, r)
    with d.tx():
        d.x("DELETE FROM drawing_access WHERE drawing_id=?", (did,))
        d.x("DELETE FROM drawings WHERE id=?", (did,))
    if f and f.exists():
        f.unlink()
    audit(d, user, "폰 도면 지움", r["project_id"], r["name"])
    return {"ok": True}


# =========================== 근로자 ===========================
def allowed(d: Database, did: int, worker_id: int) -> dict | None:
    """허용 목록에 있고, 그 사업에 오늘 배정돼 있고, 사업이 안 지워졌을 때만"""
    r = d.one("SELECT dr.* FROM drawings dr JOIN drawing_access a ON a.drawing_id=dr.id "
              "WHERE dr.id=? AND a.worker_id=? AND dr.version>0", (did, worker_id))
    if not r or r["project_id"] not in {p["id"] for p in _assigned(d, worker_id)}:
        return None
    return r


def _legend(r: dict) -> list[dict]:
    return [{"name": ly["name"], "color": ly.get("color", ""), "width": ly.get("width", "normal")}
            for ly in json.loads(r["layers"] or "[]") if ly.get("on", True)]


@router.get("/api/w/drawings")
def worker_drawings(project_id: str, w=Depends(worker_device), d: Database = Depends(get_db)):
    rows = d.q("SELECT dr.* FROM drawings dr JOIN drawing_access a ON a.drawing_id=dr.id "
               "WHERE dr.project_id=? AND a.worker_id=? AND dr.version>0 ORDER BY dr.id", (project_id, w["id"]))
    rows = [r for r in rows if allowed(d, r["id"], w["id"])]
    return {"drawings": [{"id": r["id"], "name": r["name"], "mode": r["mode"], "version": r["version"],
                          "bounds": json.loads(r["bounds"] or "[]"), "legend": _legend(r)} for r in rows]}


def _worker_by_key(d: Database, k: str):
    if not k or len(k) > 128:
        return None
    return d.one("SELECT w.id FROM devices v JOIN workers w ON w.id=v.worker_id "
                 "WHERE v.token_hash=? AND v.revoked=0 AND w.active=1", (k,))


@lru_cache(maxsize=16)
def _zip(path: str, _mtime: float) -> zipfile.ZipFile:
    return zipfile.ZipFile(path)


@router.get("/api/w/drawings/{did}/t/{z}/{x}/{y}.png")
def worker_tile(did: int, z: int, x: int, y: int, k: str = "", v: int = 0, d: Database = Depends(get_db)):
    w = _worker_by_key(d, k)
    if not w:
        raise HTTPException(401, "등록이 필요합니다")
    r = allowed(d, did, w["id"])
    if not r:
        raise HTTPException(403, "이 도면을 볼 수 없습니다")
    if r["mode"] != "tiles" or v != r["version"]:
        raise HTTPException(404, "없는 그림입니다")
    f = _file(d, r)
    try:
        data = _zip(str(f), f.stat().st_mtime).read(f"{z}/{x}/{y}.png")
    except (KeyError, FileNotFoundError, OSError):
        raise HTTPException(404, "없는 그림입니다")
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, max-age=2592000"})


@router.get("/api/w/drawings/{did}/vector")
def worker_vector(did: int, w=Depends(worker_device), d: Database = Depends(get_db)):
    r = allowed(d, did, w["id"])
    if not r:
        raise HTTPException(403, "이 도면을 볼 수 없습니다")
    if r["mode"] != "vector":
        raise HTTPException(404, "선·글자 도면이 아닙니다")
    try:
        fc = json.loads(_file(d, r).read_bytes())
    except (OSError, ValueError):
        raise HTTPException(404, "도면 파일이 없습니다")
    fc["legend"] = _legend(r)
    fc["styles"] = {ly["key"]: {"color": ly.get("color", ""), "width": ly.get("width", "normal")}
                    for ly in json.loads(r["layers"] or "[]") if ly.get("on", True)}  # 폰이 레이어별로 칠함
    fc["version"] = r["version"]
    return fc
