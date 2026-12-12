"""도면 겹쳐 보기: PC 작업 흐름

1) saved_drawings: 경계추출이 사업에 저장한 도면(원본 + <이름>.도면정보.json) 목록
2) open_job: 원본을 받아(같은 sha256 변환본이 있으면 안 받음) 레이어 목록·미리보기
3) publish: 그림 조각 또는 선·글자를 만들어 NAS 에 올리고 허용 근로자를 정함 (뒤에서, 진행 %)
   이름만 바뀌면 다시 그리지 않음. 색·굵기·켬끔·방식이 바뀌면 다시 그림 (작업이 없으면 원본을 다시 받아서)
"""
from __future__ import annotations

import json
import threading
import traceback
import uuid
from pathlib import Path

from . import forest_server as fs
from .drawing_overlay import LayerStyle, check_styles, fix_fonts, open_drawing
from .paths import DATA

WORK = DATA / "도면변환"
ZMIN, ZMAX = 14, 19
INFO_SUFFIX = ".도면정보.json"
MAX_JOBS = 4

JOBS: dict[str, dict] = {}
RUNS: dict[str, dict] = {}
_lock = threading.Lock()


def _pair(files: list[dict]) -> list[tuple[dict, dict]]:
    drawings = [f for f in files if f.get("kind") == "도면"]
    infos = {f["name"]: f for f in drawings if f["name"].endswith(INFO_SUFFIX)}
    out = []
    for f in drawings:
        if f["name"].endswith(INFO_SUFFIX):
            continue
        info = infos.get(Path(f["name"]).stem + INFO_SUFFIX)
        if info:
            out.append((f, info))
    return out


def _info(pid: str, info_fid: int) -> dict:
    data, _ = fs.download(pid, info_fid)
    return json.loads(data.decode("utf-8-sig"))


def saved_drawings(pid: str) -> list[dict]:
    out = []
    for f, info in _pair(fs.files(pid)):
        try:
            epsg = _info(pid, info["id"]).get("epsg")
        except (ValueError, fs.ServerError):
            continue
        out.append({"fid": f["id"], "name": f["name"], "info_fid": info["id"], "epsg": epsg})
    return out


def _open(pid: str, fid: int):
    """사업 자료의 원본 → Opened (+ 바꾼 글꼴, 정보)"""
    pairs = {f["id"]: (f, info) for f, info in _pair(fs.files(pid))}
    if fid not in pairs:
        raise ValueError("원본 도면이 사업 자료에 없습니다. 경계추출에서 다시 저장하세요")
    f, info_f = pairs[fid]
    info = _info(pid, info_f["id"])
    WORK.mkdir(parents=True, exist_ok=True)
    sha = info.get("sha256") or ""
    src = WORK / "받음" / (f"{sha}{Path(f['name']).suffix}" if sha else f["name"])
    if not (sha and (WORK / f"{sha}.dxf").is_file()) and not src.is_file():
        data, _ = fs.download(pid, fid)
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_bytes(data)
    op = open_drawing(src, info, WORK)
    fonts = fix_fonts(op.doc)
    return op, fonts, info


def _preview(op, epsg):
    from .drawing_vector import to_geojson, vector_bytes
    if not epsg:
        return None
    styles = [LayerStyle(r.key, r.name, "", "normal", r.on) for r in op.layers]
    fc = to_geojson(op, epsg, styles, tol_m=1.0)
    try:
        vector_bytes(fc)
    except ValueError:
        return None  # 너무 크면 미리보기는 생략 (만들기는 됨)
    return fc


def open_job(pid: str, fid: int) -> dict:
    op, fonts, info = _open(pid, int(fid))
    job = uuid.uuid4().hex[:10]
    with _lock:
        while len(JOBS) >= MAX_JOBS:
            JOBS.pop(next(iter(JOBS)))
        JOBS[job] = {"op": op, "pid": pid, "fid": int(fid), "sha": info.get("sha256", ""), "fonts": fonts}
    return {"job": job, "source": {"fid": int(fid), "sha256": info.get("sha256", "")},
            "layers": [r.__dict__ for r in op.layers], "epsg": op.epsg, "crs_summary": op.crs_summary,
            "fonts": fonts, "preview": _preview(op, op.epsg)}


def preview(job: str, epsg: int) -> dict:
    j = JOBS.get(job)
    if not j:
        raise ValueError("도면을 다시 고르세요 (오래돼서 닫혔습니다)")
    return {"epsg": epsg, "preview": _preview(j["op"], epsg)}


def _layers_out(op, styles: list[LayerStyle]) -> list[dict]:
    """NAS 에 적는 레이어: '원래 색'은 실제 색으로 바꿔 적음 (폰 범례에 색이 보이게)"""
    rows = {r.key: r for r in op.layers} if op else {}
    return [{"key": s.key, "name": s.name, "color": s.color or (rows[s.key].color if s.key in rows else "#FFFFFF"),
             "width": s.width, "on": s.on} for s in styles]


def _look(layers: list[dict]) -> set:
    return {(ly["key"], ly.get("color", ""), ly.get("width", "normal"), bool(ly.get("on", True)))
            for ly in layers if ly.get("on", True)}


def progress(run_id: str) -> dict:
    r = RUNS.get(run_id)
    if not r:
        return {"state": "error", "pct": 0, "msg": "없는 작업입니다"}
    return {k: r[k] for k in ("state", "pct", "msg", "drawing_id")}


def publish(job: str | None, req: dict) -> str:
    if not req.get("epsg") and (job or not req.get("drawing_id")):
        raise ValueError("좌표계를 먼저 고르세요")  # 이미 올린 도면을 고칠 때는 원본 정보의 좌표계를 씀
    if req.get("mode") not in ("tiles", "vector"):
        raise ValueError("보내는 방식은 그림 조각·선·글자 중 하나")
    styles = [LayerStyle(**s) for s in req.get("styles") or []]
    check_styles(styles)
    if not any(s.on for s in styles):
        raise ValueError("폰에 보낼 레이어를 하나 이상 고르세요")
    if job and job not in JOBS:
        raise ValueError("도면을 다시 고르세요 (오래돼서 닫혔습니다)")
    if not job and not req.get("drawing_id"):
        raise ValueError("도면을 먼저 고르세요")
    run_id = uuid.uuid4().hex[:10]
    RUNS[run_id] = {"state": "running", "pct": 0, "msg": "준비 중", "drawing_id": req.get("drawing_id")}
    threading.Thread(target=_run, args=(run_id, job, req, styles), daemon=True).start()
    return run_id


def _run(run_id: str, job: str | None, req: dict, styles: list[LayerStyle]) -> None:
    r = RUNS[run_id]

    def step(pct, msg):
        r.update(pct=int(pct), msg=msg)

    try:
        pid, did, mode, epsg = req["pid"], req.get("drawing_id"), req["mode"], int(req.get("epsg") or 0)
        j = JOBS.get(job) if job else None
        op = j["op"] if j else None
        cur = None
        if did:
            cur = next((x for x in fs.drawings(pid)["drawings"] if x["id"] == did), None)
            if cur is None:
                raise ValueError("NAS 에 없는 폰 도면입니다. 목록을 새로 고치세요")
        layers = _layers_out(op, styles)
        if op is None and cur is not None:  # 이 PC 에 열린 도면이 없으면 서버에 적힌 원래 색 그대로 비교
            layers = [dict(ly, color=ly["color"] or next((c["color"] for c in cur["layers"] if c["key"] == ly["key"]),
                                                         "#FFFFFF")) for ly in layers]
        render = j is not None or cur is None or cur["mode"] != mode or _look(cur["layers"]) != _look(layers)
        content = None
        source = {"fid": j["fid"], "sha256": j["sha"]} if j else (cur or {}).get("source", {})
        if render:
            if op is None:
                step(2, "원본 도면을 받는 중")
                fid = int((cur.get("source") or {}).get("fid") or 0)
                op, _fonts, _info = _open(pid, fid)
                layers = _layers_out(op, styles)
                epsg = epsg or op.epsg or 0
            if not epsg:
                raise ValueError("좌표계를 알 수 없습니다. 원본 열어 미리보기에서 좌표계를 고르세요")
            step(5, "그리는 중")
            content = _make(op, epsg, mode, styles, lambda p: step(5 + p * 85, "그리는 중"))
        from .drawing_overlay import bounds_wgs84
        bounds = list(bounds_wgs84(op, epsg, [s.key for s in styles if s.on], 100)) if op and epsg else (cur or {}).get("bounds", [])
        if did:
            fs.drawing_patch(did, {"name": req["name"], "layers": layers})
        else:
            did = fs.drawing_create(pid, {"name": req["name"], "mode": mode, "layers": layers, "bounds": bounds,
                                          "source": source})["id"]
            r["drawing_id"] = did
        if content is not None:
            step(92, "NAS 에 올리는 중")
            fs.drawing_content(did, mode, content)
        fs.drawing_workers(did, list(req.get("worker_ids") or []))
        r.update(state="done", pct=100, msg="폰에 반영했습니다", drawing_id=did)
    except (ValueError, fs.ServerError) as e:
        r.update(state="error", msg=str(e))
    except Exception as e:  # noqa: BLE001
        r.update(state="error", msg=f"만들지 못했습니다: {e}", trace=traceback.format_exc()[-1500:])


def _make(op, epsg: int, mode: str, styles: list[LayerStyle], progress) -> bytes:
    if mode == "vector":
        from .drawing_vector import to_geojson, vector_bytes
        progress(0.5)
        return vector_bytes(to_geojson(op, epsg, styles))
    from .drawing_tiles import render_tiles
    WORK.mkdir(parents=True, exist_ok=True)
    out = WORK / f"타일-{uuid.uuid4().hex[:8]}.zip"
    try:
        render_tiles(op, epsg, styles, out, progress, zmin=ZMIN, zmax=ZMAX)
        return out.read_bytes()
    finally:
        out.unlink(missing_ok=True)
