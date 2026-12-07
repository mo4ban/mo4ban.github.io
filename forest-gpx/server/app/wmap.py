"""근로자 앱 지도

- 작업구역: 관리자가 배정(근로자×사업)마다 사업 경계 GPX 의 트랙(구역) 중 몇 개를 고름 → 근로자 앱은 그 구역만 받음.
  고르지 않았으면 사업 경계 전체.
- 구역 메모: 관리자가 구역마다 글을 적고 켜고 끔 → 켠 메모만 근로자 지도에 (구역 이름은 안 보냄 대신 메모).
  구역 색도 고름 (노랑 기본, 메모를 꺼도 색은 그대로).
- 지번(연속지적도)·리 경계: 브이월드. 키는 NAS 의 state 폴더(vworld.key)에만 두고 서버가 붙여 받아 준다
  (근로자 폰에 키가 가지 않음). 받은 것은 NAS 에 30일 보관.
- 바탕 위성지도(구글 XYZ)는 폰이 직접 받는다 (서버를 거치지 않음).
표준 라이브러리만 씀 (서버 이미지를 다시 만들지 않아도 되게).
"""
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import config
from .db import Database
from .gps import worker_device
from .main import admin_user, audit, current_user, get_db

router = APIRouter()
UA = "forest-server/1.0"
CACHE_DAYS = 30
RI_CELL = 0.05      # 리 경계는 약 5km 칸으로 받아 보관
RI_MAX_CELLS = 16
CAD_ZOOM = (15, 19)  # 지번 지도를 받는 단계 (폰이 그보다 확대하면 19단계를 늘려 씀)


# =========================== 작업구역 ===========================
def zone_tracks(d: Database, pid: str) -> tuple[str, list[dict]]:
    """사업 경계 GPX 의 트랙마다 {key, name, file, coords}. key = '파일이름#몇번째' (관리자 화면과 같음)"""
    from .main import _get_project, _project_dir, parse_boundary_gpx
    row = _get_project(d, pid)
    tracks = []
    for f in d.q("SELECT name FROM project_files WHERE project_id=? AND kind='경계' AND deleted=0 "
                 "AND lower(name) LIKE '%.gpx' ORDER BY created_at DESC LIMIT 10", (pid,)):
        try:
            got = parse_boundary_gpx((_project_dir(row) / "경계" / f["name"]).read_bytes())
        except Exception:  # noqa: BLE001  지워졌거나 깨진 파일은 건너뜀
            continue
        tracks += [dict(t, file=f["name"], key=f"{f['name']}#{i}") for i, t in enumerate(got)]
    return row["name"], tracks


def pick(tracks: list[dict], zones: list[str]) -> tuple[list[dict], bool]:
    """고른 구역만. 경계 파일을 바꿔 고른 구역이 하나도 안 남으면 전체 (관리자가 다시 골라야 함)."""
    if not zones:
        return tracks, False
    want = set(zones)
    got = [t for t in tracks if t["key"] in want]
    return (got, True) if got else (tracks, False)


def load_zones(raw) -> list[str]:
    try:
        v = json.loads(raw or "[]")
        return [str(x) for x in v][:200] if isinstance(v, list) else []
    except ValueError:
        return []


class ZonesIn(BaseModel):
    zones: list[str] = Field(default_factory=list, max_length=200)


@router.put("/api/assignments/{aid}/zones")
def set_zones(aid: int, body: ZonesIn, user=Depends(current_user), d: Database = Depends(get_db)):
    a = d.one("SELECT * FROM assignments WHERE id=?", (aid,))
    if not a:
        raise HTTPException(404, "없는 배정입니다")
    zones = [z[:300] for z in body.zones]
    d.x("UPDATE assignments SET zones=? WHERE id=?", (json.dumps(zones, ensure_ascii=False), aid))
    audit(d, user, "작업구역 지정", a["project_id"], f"{a['worker_id']}: {len(zones)}개" if zones else f"{a['worker_id']}: 전체")
    return {"ok": True, "zones": zones}


# ---- 작업조: 근로자 여러 명을 묶어 같은 구역. 개인 구역을 따로 주면 그 사람은 개인 구역이 먼저 ----
class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class GroupPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=40)
    zones: list[str] | None = Field(None, max_length=200)


class GroupSet(BaseModel):
    group_id: int | None = None


def _group(d: Database, gid: int):
    g = d.one("SELECT * FROM work_groups WHERE id=?", (gid,))
    if not g:
        raise HTTPException(404, "없는 작업조입니다")
    return g


@router.get("/api/projects/{pid}/groups")
def list_groups(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    rows = d.q("SELECT id, name, zones FROM work_groups WHERE project_id=? ORDER BY name, id", (pid,))
    for r in rows:
        r["zones"] = load_zones(r["zones"])
        r["members"] = [m["worker_id"] for m in d.q("SELECT worker_id FROM assignments WHERE group_id=?", (r["id"],))]
    return rows


@router.post("/api/projects/{pid}/groups")
def add_group(pid: str, body: GroupIn, user=Depends(current_user), d: Database = Depends(get_db)):
    if not d.one("SELECT id FROM projects WHERE id=? AND deleted=0", (pid,)):
        raise HTTPException(404, "없는 사업입니다")
    gid = d.x("INSERT INTO work_groups(project_id,name,created_at) VALUES(?,?,?)", (pid, body.name.strip(), time.time()))
    audit(d, user, "작업조 추가", pid, body.name)
    return {"id": gid}


@router.patch("/api/groups/{gid}")
def patch_group(gid: int, body: GroupPatch, user=Depends(current_user), d: Database = Depends(get_db)):
    g = _group(d, gid)
    if body.name is not None:
        d.x("UPDATE work_groups SET name=? WHERE id=?", (body.name.strip(), gid))
    if body.zones is not None:
        d.x("UPDATE work_groups SET zones=? WHERE id=?", (json.dumps([z[:300] for z in body.zones], ensure_ascii=False), gid))
    audit(d, user, "작업조 변경", g["project_id"], f"{gid}")
    return {"ok": True}


@router.delete("/api/groups/{gid}")
def delete_group(gid: int, user=Depends(current_user), d: Database = Depends(get_db)):
    g = _group(d, gid)
    with d.tx():
        d.x("UPDATE assignments SET group_id=NULL WHERE group_id=?", (gid,))
        d.x("DELETE FROM work_groups WHERE id=?", (gid,))
    audit(d, user, "작업조 지움", g["project_id"], g["name"])
    return {"ok": True}


@router.put("/api/assignments/{aid}/group")
def set_group(aid: int, body: GroupSet, user=Depends(current_user), d: Database = Depends(get_db)):
    a = d.one("SELECT * FROM assignments WHERE id=?", (aid,))
    if not a:
        raise HTTPException(404, "없는 배정입니다")
    if body.group_id is not None and _group(d, body.group_id)["project_id"] != a["project_id"]:
        raise HTTPException(400, "다른 사업의 작업조입니다")
    d.x("UPDATE assignments SET group_id=? WHERE id=?", (body.group_id, aid))
    audit(d, user, "작업조 배치", a["project_id"], f"{a['worker_id']} → {body.group_id or '없음'}")
    return {"ok": True}


# ---- 구역 메모: 관리자가 구역마다 글을 적고 폰 지도에 보일지 켜고 끔 ----
class NoteIn(BaseModel):
    key: str = Field(min_length=1, max_length=300)
    text: str = Field("", max_length=200)
    show: bool = True
    color: str = Field("", pattern=r"^(#[0-9A-Fa-f]{6})?$")   # 구역 색, 비면 기본(노랑)


def zone_notes(d: Database, pid: str) -> dict[str, dict]:
    return {r["track_key"]: {"text": r["text"], "show": bool(r["show"]), "color": r["color"]}
            for r in d.q("SELECT track_key, text, show, color FROM zone_notes WHERE project_id=?", (pid,))}


@router.get("/api/projects/{pid}/zone-notes")
def list_notes(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    return [{"key": k, **v} for k, v in zone_notes(d, pid).items()]


@router.put("/api/projects/{pid}/zone-notes")
def put_note(pid: str, body: NoteIn, user=Depends(current_user), d: Database = Depends(get_db)):
    if not d.one("SELECT id FROM projects WHERE id=? AND deleted=0", (pid,)):
        raise HTTPException(404, "없는 사업입니다")
    text = body.text.strip()
    color = body.color.upper()
    if text or color:
        d.x("INSERT INTO zone_notes(project_id,track_key,text,show,color,updated_at) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(project_id,track_key) DO UPDATE SET text=excluded.text, show=excluded.show, color=excluded.color, "
            "updated_at=excluded.updated_at",
            (pid, body.key, text, int(body.show), color, time.time()))
    else:  # 글도 색도 비우면 지움
        d.x("DELETE FROM zone_notes WHERE project_id=? AND track_key=?", (pid, body.key))
    audit(d, user, "구역 메모", pid, f"{body.key}: {text[:40] or ('색만' if color else '지움')}{'' if body.show else ' (숨김)'} {color}".strip())
    return {"ok": True}


def effective_zones(d: Database, a: dict) -> tuple[list[str], str]:
    """(고른 구역, 어디서) — 개인 구역 → 작업조 구역 → 전체"""
    own = load_zones(a.get("zones"))
    if own:
        return own, "개인"
    if a.get("group_id"):
        g = d.one("SELECT name, zones FROM work_groups WHERE id=?", (a["group_id"],))
        if g and load_zones(g["zones"]):
            return load_zones(g["zones"]), g["name"]
    return [], ""


@router.get("/api/w/zones")
def worker_zones(project_id: str, w=Depends(worker_device), d: Database = Depends(get_db)):
    """근로자 앱 지도: 이 사업에서 내게 지정된 구역만 + 지도 타일 열쇠"""
    a = d.one("SELECT a.zones, a.group_id FROM assignments a JOIN projects p ON p.id=a.project_id "
              "WHERE a.worker_id=? AND a.project_id=? AND p.deleted=0", (w["id"], project_id))
    if not a:
        raise HTTPException(403, "배정되지 않은 사업입니다")
    name, tracks = zone_tracks(d, project_id)
    zones, src = effective_zones(d, a)
    got, limited = pick(tracks, zones)
    notes = zone_notes(d, project_id)
    shown = lambda k: notes[k]["text"] if k in notes and notes[k]["show"] else ""  # noqa: E731
    return {"project": {"id": project_id, "name": name}, "zone_from": src if limited else "",
            "tracks": [{"name": t.get("name", ""), "coords": t["coords"], "note": shown(t["key"]),
                        "color": notes.get(t["key"], {}).get("color", "")} for t in got],
            "limited": limited, "map_key": _tile_key(d, w), "vworld": bool(load_key()[0])}


def _tile_key(d: Database, w) -> str:
    """지번 타일 주소에 붙이는 열쇠 (지도 프로그램이 머리글을 못 붙여서). 기기 토큰 자체는 아님"""
    r = d.one("SELECT token_hash FROM devices WHERE id=?", (w["device_id"],))
    return r["token_hash"] if r else ""


def _device_by_key(d: Database, k: str):
    if not k or len(k) > 128:
        return None
    return d.one("SELECT v.id FROM devices v JOIN workers w ON w.id=v.worker_id "
                 "WHERE v.token_hash=? AND v.revoked=0 AND w.active=1", (k,))


# =========================== 브이월드 키 (NAS 에만) ===========================
def _keyfile() -> Path:
    return config.STATE_DIR / "vworld.key"


def load_key() -> tuple[str, str]:
    k = os.environ.get("VWORLD_KEY", "").strip()
    if k:
        return k, os.environ.get("VWORLD_DOMAIN", "").strip()
    try:
        t = _keyfile().read_text("utf-8").splitlines()
    except OSError:
        return "", ""
    return (t[0].strip() if t else ""), (t[1].strip() if len(t) > 1 else "")


class KeyIn(BaseModel):
    key: str = Field(min_length=8, max_length=200)
    domain: str = Field("", max_length=200)


@router.get("/api/admin/vworld-key")
def key_status(user=Depends(admin_user)):
    k, dom = load_key()
    return {"set": bool(k), "domain": dom}


@router.put("/api/admin/vworld-key")
def key_save(body: KeyIn, user=Depends(admin_user), d: Database = Depends(get_db)):
    """관리자 PC 프로그램이 자기 브이월드 키를 보내 둔다 (근로자 앱 지번·리 경계용). 키는 응답·로그에 남기지 않음"""
    if not body.key.strip().replace("-", "").isalnum():
        raise HTTPException(400, "브이월드 키 형식이 아닙니다")
    p = _keyfile()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".part")
    tmp.write_text(body.key.strip() + "\n" + body.domain.strip() + "\n", "utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)
    audit(d, user, "브이월드 키 저장", "", body.domain.strip())
    return {"ok": True}


def _get(url: str, headers: dict | None = None) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raise HTTPException(502, f"브이월드 응답 {e.code}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise HTTPException(502, "브이월드에 연결하지 못했습니다") from e


def _cached(path: Path, days: float):
    try:
        if time.time() - path.stat().st_mtime < days * 86400:
            return path.read_bytes()
    except OSError:
        pass
    return None


def _store(path: Path, data: bytes):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError:
        pass


# =========================== 지번 (연속지적도 WMS) ===========================
def _bbox3857(z: int, x: int, y: int):
    r = 6378137.0
    size = 2 * math.pi * r / 2 ** z
    minx = -math.pi * r + x * size
    maxy = math.pi * r - y * size
    return minx, maxy - size, minx + size, maxy


@router.get("/api/w/tiles/cad/{z}/{x}/{y}.png")
def cad_tile(z: int, x: int, y: int, k: str = "", d: Database = Depends(get_db)):
    """지적 경계선 + 지번 (512px). 필지 바탕색은 폰이 지움 (서버에 그림 라이브러리가 없어서)"""
    if not _device_by_key(d, k):
        raise HTTPException(401, "등록이 필요합니다")
    if not (CAD_ZOOM[0] <= z <= CAD_ZOOM[1]) or not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404, "이 단계에서는 지번을 보이지 않습니다")
    path = config.STATE_DIR / "maptiles" / "cad" / str(z) / str(x) / f"{y}.png"
    data = _cached(path, CACHE_DAYS)
    if data is None:
        key, dom = load_key()
        if not key:
            raise HTTPException(503, "서버에 브이월드 키가 없습니다")
        q = urllib.parse.urlencode({
            "SERVICE": "WMS", "REQUEST": "GetMap", "VERSION": "1.3.0",
            "LAYERS": "lp_pa_cbnd_bubun,lp_pa_cbnd_bonbun", "STYLES": "lp_pa_cbnd_bubun,lp_pa_cbnd_bonbun",
            "CRS": "EPSG:900913", "BBOX": ",".join(f"{v:.3f}" for v in _bbox3857(z, x, y)),
            "WIDTH": 512, "HEIGHT": 512, "FORMAT": "image/png", "TRANSPARENT": "true",
            "EXCEPTIONS": "text/xml", "key": key, "domain": dom})
        data, ctype = _get("https://api.vworld.kr/req/wms?" + q, {"Referer": dom} if dom else None)
        if not data.startswith(b"\x89PNG"):
            raise HTTPException(502, "브이월드가 그림 대신 다른 답을 했습니다: " + data[:120].decode("utf-8", "replace"))
        _store(path, data)
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, max-age=604800"})


# =========================== 리 경계 (데이터 API LT_C_ADRI_INFO) ===========================
def _ri_cell(cx: int, cy: int) -> list[dict]:
    path = config.STATE_DIR / "maptiles" / "ri" / f"{cx}_{cy}.json"
    raw = _cached(path, CACHE_DAYS)
    if raw is not None:
        try:
            got = json.loads(raw)
            if got or _cached(path, 1) is not None:  # 빈 칸은 하루만 믿음
                return got
        except ValueError:
            pass
    key, dom = load_key()
    if not key:
        raise HTTPException(503, "서버에 브이월드 키가 없습니다")
    box = f"BOX({cx * RI_CELL:.4f},{cy * RI_CELL:.4f},{(cx + 1) * RI_CELL:.4f},{(cy + 1) * RI_CELL:.4f})"
    out, page = [], 1
    while page <= 10:
        q = urllib.parse.urlencode({"service": "data", "version": "2.0", "request": "GetFeature", "format": "json",
                                    "errorformat": "json", "size": 1000, "page": page, "data": "LT_C_ADRI_INFO",
                                    "geomFilter": box, "geometry": "true", "attribute": "true", "crs": "EPSG:4326",
                                    "key": key, "domain": dom})
        raw, _ = _get("https://api.vworld.kr/req/data?" + q)
        try:
            resp = json.loads(raw).get("response", {})
        except ValueError:
            raise HTTPException(502, "브이월드가 알 수 없는 답을 했습니다")
        if resp.get("status") == "NOT_FOUND":
            break
        if resp.get("status") != "OK":
            err = resp.get("error") or {}
            raise HTTPException(502, f"브이월드 오류 {err.get('code', '')}: {err.get('text', '')}")
        for f in ((resp.get("result") or {}).get("featureCollection") or {}).get("features") or []:
            out.append(_ri_feature(f))
        if page >= int((resp.get("page") or {}).get("total", 1)):
            break
        page += 1
    out = [f for f in out if f["rings"]]
    _store(path, json.dumps(out, ensure_ascii=False).encode())
    return out


def _ri_feature(f: dict) -> dict:
    props = {str(k).lower(): v for k, v in (f.get("properties") or {}).items()}
    full = str(props.get("full_nm") or "").strip()
    name = str(props.get("li_kor_nm") or "").strip() or (full.split()[-1] if full else "")
    g = f.get("geometry") or {}
    polys = g.get("coordinates") or []
    if g.get("type") == "Polygon":
        polys = [polys]
    rings = []
    for poly in polys:
        for ring in poly[:1]:  # 바깥 고리만 (선으로 그림)
            pts, last = [], None
            for lon, lat, *_ in ring:
                p = [round(lat, 5), round(lon, 5)]  # 약 1m
                if p != last:
                    pts.append(p)
                    last = p
            if len(pts) >= 3:
                rings.append(pts)
    return {"code": str(props.get("li_cd") or full or name), "name": name, "full": full, "rings": rings}


@router.get("/api/w/ri")
def ri(bbox: str, w=Depends(worker_device)):
    """보이는 범위(서,남,동,북 경위도)의 리 경계 [{name, full, rings:[[[위도,경도],...]]}]"""
    try:
        west, south, east, north = (float(v) for v in bbox.split(","))
    except ValueError:
        raise HTTPException(400, "bbox 는 서,남,동,북")
    if not all(math.isfinite(v) for v in (west, south, east, north)) or west > east or south > north:
        raise HTTPException(400, "bbox 는 서,남,동,북")
    cxs = range(math.floor(west / RI_CELL), math.floor(east / RI_CELL) + 1)
    cys = range(math.floor(south / RI_CELL), math.floor(north / RI_CELL) + 1)
    if len(cxs) * len(cys) > RI_MAX_CELLS:
        raise HTTPException(400, "너무 넓습니다. 지도를 더 확대하세요")
    seen, out = set(), []
    for cx in cxs:
        for cy in cys:
            for f in _ri_cell(cx, cy):
                if f["code"] not in seen:
                    seen.add(f["code"])
                    out.append(f)
    return {"features": out}
