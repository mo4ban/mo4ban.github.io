"""폰 웹 전체 메뉴 (조회만) — /api/m/...

- 사업분석: 사업 파일 중 종류 '설계서' 엑셀을 서버가 읽어 원가·수익률·공정·장비·필지·사진을 보여 줌.
  저장·엑셀 만들기는 하지 않음 (PC 에서). 계산은 PC 와 같은 forest_suite 코드.
모두 로그인(current_user) 필요.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import suite
from .db import Database
from .main import _get_project, _project_dir, current_user, get_db

router = APIRouter()

DESIGN_EXT = (".xlsx", ".xlsm", ".xls")


# =========================== 사업분석 ===========================
AN: dict[str, dict] = {}            # 사업 id → 읽은 설계서 (메모리)
AN_LOCK = threading.Lock()
DESIGN_SLOT = threading.Semaphore(1)  # 큰 설계서를 한 번에 하나씩만 읽음 (NAS 메모리)


def _design_files(d: Database, pid: str) -> tuple[list[Path], tuple]:
    row = _get_project(d, pid)
    files = d.q("SELECT id,kind,name,size FROM project_files WHERE project_id=? AND deleted=0 AND kind='설계서' ORDER BY id", (pid,))
    paths, key = [], []
    for f in files:
        if not f["name"].lower().endswith(DESIGN_EXT):
            continue
        p = _project_dir(row) / f["kind"] / f["name"]
        try:
            st = p.stat()
        except OSError:
            continue
        paths.append(p)
        key.append((f["id"], st.st_size, int(st.st_mtime)))
    return paths, tuple(key)


def _work_dir(pid: str) -> Path:
    return suite.home() / "designs" / pid


def _read(pid: str, ent: dict, paths: list[Path]) -> None:
    with DESIGN_SLOT:
        ent["state"], ent["step"] = "running", "설계서 읽는 중"
        try:
            suite.ensure()
            from forest_suite.designbook import read_designbook

            def prog(i, name, status, info):
                if status == "reading":
                    ent["step"] = f"{name} 읽는 중"
            ent["book"] = read_designbook([str(p) for p in paths], progress=prog)
            ent["state"] = "done"
        except Exception as e:  # 설계서 양식 문제 등
            ent.update(state="failed", error=f"설계서를 읽지 못했습니다: {e}")


def _entry(d: Database, pid: str) -> dict:
    paths, key = _design_files(d, pid)
    if not paths:
        with AN_LOCK:
            AN.pop(pid, None)
        raise HTTPException(404, "이 사업에 올린 설계서(엑셀)가 없습니다. PC 에서 사업 파일 → 설계서로 올려 주세요.")
    with AN_LOCK:
        ent = AN.get(pid)
        if ent and ent["key"] == key and ent["state"] != "failed":
            return ent
        shutil.rmtree(_work_dir(pid), ignore_errors=True)  # 설계서가 바뀌면 뽑아 둔 사진도 새로
        ent = AN[pid] = {"key": key, "state": "queued", "step": "차례를 기다리는 중", "error": None,
                         "files": [p.name for p in paths], "paths": paths, "started": time.time(), "lock": threading.Lock()}
    threading.Thread(target=_read, args=(pid, ent, paths), daemon=True).start()
    return ent


def _done(d: Database, pid: str) -> dict:
    suite.ensure()
    ent = _entry(d, pid)
    if ent["state"] != "done":
        raise HTTPException(409, "설계서를 아직 읽는 중입니다")
    return ent


def _award_of(row) -> int | None:
    links = json.loads(row["links"] or "{}") if isinstance(row["links"], str) else (row["links"] or {})
    for v in ((links.get("bid") or {}).get("amount"), (links.get("design") or {}).get("award_amount")):
        try:
            n = int(float(str(v).replace(",", "")))
            if n > 0:
                return n
        except (TypeError, ValueError):
            continue
    return None


@router.get("/api/m/analysis/{pid}")
def analysis(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    """설계서 읽기를 시작하거나 상태를 알려 줌. 다 읽었으면 설계서 내용(원가·필지표)."""
    row = _get_project(d, pid)
    ent = _entry(d, pid)
    out = {k: ent[k] for k in ("state", "step", "error", "files")}
    out["elapsed"] = round(time.time() - ent["started"])
    out["award_amount"] = _award_of(row)
    if ent["state"] == "done":
        book = ent["book"]
        b = book.to_dict()
        b["parcel_tables"] = [{"sheet": t["sheet"], "count": len(t["parcels"]), "work_ha": t["work_ha"], "region": t["region"]}
                              for t in book.parcel_tables]
        out["design"] = {"file": ", ".join(ent["files"]), "book": b, "jibun_list": book.jibun_list}
    return out


class AnalyzeReq(BaseModel):
    award_amount: int | None = None
    award_rate: float | None = None
    use: dict[str, float] = {}


@router.post("/api/m/analysis/{pid}/analyze")
def analysis_run(pid: str, req: AnalyzeReq, user=Depends(current_user), d: Database = Depends(get_db)):
    """낙찰금액·투입률을 넣어 원가·수익률 (보기만, 저장 안 함)"""
    book = _done(d, pid)["book"]
    from forest_suite.cost import analyze, award_ratio
    ratio, note = award_ratio(book, req.award_amount, req.award_rate)
    return {**analyze(book, ratio, req.use, req.award_amount), "ratio_note": note}


@router.get("/api/m/analysis/{pid}/extras")
def analysis_extras(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    """작업공정·투입 장비·작업방법/유의사항 (처음 한 번만 뽑음)"""
    ent = _done(d, pid)
    if "extras" not in ent:
        with ent["lock"]:
            if "extras" not in ent:
                from forest_suite.design_extras import extras
                ent["extras"] = extras([str(p) for p in ent["paths"]])
    return ent["extras"]


@router.get("/api/m/analysis/{pid}/photos")
def analysis_photos(pid: str, user=Depends(current_user), d: Database = Depends(get_db)):
    """설계서 엑셀에 붙은 대상지 사진 (사진 탭을 처음 열 때 뽑음)"""
    ent = _done(d, pid)
    if "photos" not in ent:
        with ent["lock"]:
            if "photos" not in ent:
                from forest_suite.design_extras import photos
                ent["photos"] = photos([str(p) for p in ent["paths"]], _work_dir(pid) / "_사진")
    return {"photos": ent["photos"]}


@router.get("/api/m/analysis/{pid}/photo/{name}")
def analysis_photo(pid: str, name: str, user=Depends(current_user), d: Database = Depends(get_db)):
    _done(d, pid)
    folder = (_work_dir(pid) / "_사진").resolve()
    p = (folder / Path(name).name).resolve()
    if p.parent != folder or not p.is_file():
        raise HTTPException(404, "사진이 없습니다")
    return FileResponse(p, headers={"Cache-Control": "private, max-age=86400"})


@router.get("/api/m/presets")
def presets(user=Depends(current_user)):
    """투입률 프리셋 (기본 제공 + PC 에서 옮겨 온 내 프리셋)"""
    suite.ensure()
    from forest_suite.cost import DEFAULT_USE, load_presets
    p = load_presets()
    return {"presets": {**p["builtin"], **p["user"]}, "default": p["default"], "fallback": DEFAULT_USE}
