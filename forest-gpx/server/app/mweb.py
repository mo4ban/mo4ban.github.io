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


# =========================== 필지 (필지정보통합조회 보기만) ===========================
# 지도 그림(<img>)은 로그인 머리글을 못 붙여서, 로그인한 사람에게 12시간짜리 '타일 열쇠'를 따로 줌.
# (로그인 토큰을 주소에 넣지 않으려고. 열쇠는 서버 메모리에만, 서버를 다시 켜면 새로 받음)
import secrets  # noqa: E402

from fastapi import Request  # noqa: E402
from fastapi.responses import Response  # noqa: E402

TILE_KEY_SEC = 12 * 3600
TILE_KEYS: dict[str, tuple[int, float]] = {}  # 열쇠 → (사용자 id, 끝나는 때)
FGIS_KINDS = ("fn", "stand")


@router.get("/api/m/tilekey")
def tile_key(user=Depends(current_user)):
    suite.ensure()
    suite.sync_keys()  # PC 에서 키를 새로 보냈으면 이어 받음
    now_ = time.time()
    for k in [k for k, (_, exp) in TILE_KEYS.items() if exp < now_]:
        TILE_KEYS.pop(k, None)
    k = secrets.token_urlsafe(32)
    TILE_KEYS[k] = (user["id"], now_ + TILE_KEY_SEC)
    return {"k": k, "expires_in": TILE_KEY_SEC}


def _check_key(k: str) -> None:
    got = TILE_KEYS.get(k or "")
    if not got or got[1] < time.time():
        raise HTTPException(401, "지도 열쇠가 없거나 끝났습니다")


_LIMITS: dict = {}
LIMIT_N = {"fgis": 6, "tiles": 12, "layers": 3}


def _own_threads(kind: str, fast=None):
    """PC 와 같은 방식: 느린 바깥 지도 요청은 종류별 몫만큼만 동시에 (다른 요청이 줄 서지 않게).
    fast = 줄 서기 전에 먼저 보는 보관된 그림. 차례가 왔을 때 폰이 이미 요청을 버렸으면 건너뜀."""
    import functools
    import inspect

    def deco(fn):
        sig = inspect.signature(fn)
        params = list(sig.parameters.values()) + [inspect.Parameter("_req", inspect.Parameter.KEYWORD_ONLY, annotation=Request)]

        async def run(*a, _req: Request, **k):
            import anyio
            _check_key(k.get("k", ""))
            if fast is not None:
                got = fast(*a, **k)
                if got is not None:
                    return got
            lim = _LIMITS.get(kind)
            if lim is None:
                lim = _LIMITS[kind] = anyio.CapacityLimiter(LIMIT_N[kind])
            async with lim:
                if await _req.is_disconnected():
                    return Response(status_code=204)
                return await anyio.to_thread.run_sync(functools.partial(fn, *a, **k))
        run.__name__, run.__doc__, run.__module__ = fn.__name__, fn.__doc__, fn.__module__
        run.__signature__ = sig.replace(parameters=params)
        return run
    return deco


def _suite_mod(name: str):
    suite.ensure()
    import importlib
    return importlib.import_module("forest_suite." + name)


def _saved_cadastral(z: int, x: int, y: int, labels: int = 0, k: str = ""):
    tl = _suite_mod("tiles")
    got = tl.saved(tl.cadastral_path(z, x, y, bool(labels)))
    return Response(got, media_type="image/png", headers={"Cache-Control": "private, max-age=604800"}) if got else None


@router.get("/api/m/tiles/cadastral/{z}/{x}/{y}")
@_own_threads("tiles", fast=_saved_cadastral)
def tile_cadastral(z: int, x: int, y: int, labels: int = 0, k: str = ""):
    """지적도 (labels=1 이면 지번 글자 포함). 서버가 브이월드에서 받아 보관"""
    tl = _suite_mod("tiles")
    try:
        data, ctype = tl.cadastral_tile(z, x, y, bool(labels))
    except tl.TileError as e:
        raise HTTPException(e.status if 400 <= e.status < 600 else 502, str(e))
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=604800"})


def _saved_fgis(kind: str, z: int, x: int, y: int, r: int = 0, k: str = ""):
    if kind not in FGIS_KINDS:
        raise HTTPException(404, "없는 지도입니다")
    fg = _suite_mod("fgis")
    got = fg._disk_get(kind, z, x, y)
    if not got:
        return None
    if kind == "stand":
        got = fg.crisp_labels(got)
    return Response(got, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/api/m/tiles/fgis/{kind}/{z}/{x}/{y}")
@_own_threads("fgis", fast=_saved_fgis)
def tile_fgis(kind: str, z: int, x: int, y: int, r: int = 0, k: str = ""):
    """산림기능구분도(fn)·나무지도(stand). 일부만 받았으면 503 → 폰이 조금 뒤 다시 (r = 몇 번째)"""
    fg = _suite_mod("fgis")
    try:
        data, complete = fg.overlay_tile_ex(kind, z, x, y)
    except fg.FgisError as e:
        raise HTTPException(503, str(e))
    if not complete and r < 8:
        raise HTTPException(503, "산림청 지도 일부를 아직 못 받음")
    blank = complete and fg._blank(data)
    if blank and r < 2 and z >= 11:
        raise HTTPException(503, "산림청 지도가 빈 그림을 줌")
    if blank:
        complete = False
    if kind == "stand":
        data = fg.crisp_labels(data)
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, max-age=86400" if complete else "no-store"})


@router.get("/api/m/contour")
@_own_threads("layers")
def contour(w: float, s: float, e: float, n: float, z: int, k: str = ""):
    """등고선 (보이는 범위)"""
    ct = _suite_mod("contour")
    try:
        return ct.geojson((w, s, e, n), z)
    except ct.ContourError as er:
        raise HTTPException(400, str(er))


def _parcel(fn_name: str, *a):
    pi = _suite_mod("parcelinfo")
    vw = _suite_mod("vworld")
    try:
        return getattr(pi, fn_name)(*a)
    except vw.VWorldError as e:
        raise HTTPException(400, str(e))


@router.get("/api/m/parcel/at")
def parcel_at(lon: float, lat: float, user=Depends(current_user)):
    r = _parcel("basic_point", lon, lat)
    if r is None:
        raise HTTPException(404, "이 자리에는 필지가 없습니다")
    return r


@router.get("/api/m/parcel/search")
def parcel_search(q: str, user=Depends(current_user)):
    if not q.strip() or len(q) > 100:
        raise HTTPException(400, "지번을 넣어 주세요")
    r = _parcel("basic_search", q.strip())
    if r is None:
        raise HTTPException(404, "못 찾음")
    return r


class ParcelDetailReq(BaseModel):
    pnu: str
    lon: float
    lat: float
    geometry: dict | None = None


@router.post("/api/m/parcel/detail")
def parcel_detail(req: ParcelDetailReq, user=Depends(current_user)):
    r = _parcel("detail", req.pnu, req.lon, req.lat, req.geometry)
    return {k: v for k, v in r.items() if k != "forest_need"}


class ParcelForestReq(BaseModel):
    pnu: str
    geometry: dict | None = None
    jimok: str = ""


@router.post("/api/m/parcel/forest")
def parcel_forest(req: ParcelForestReq, user=Depends(current_user)):
    """상세 뒤이어 산림기능·나무지도 (산림청 정보조회)"""
    return _parcel("forest", req.pnu, req.geometry, req.jimok)


# =========================== PC 통합조회에서 그린 것 (폰은 보기만) ===========================
from pydantic import Field  # noqa: E402

MAX_SKETCH = 5 * 1024 * 1024
SKETCH_LOCK = threading.Lock()


def _sketch_dir() -> Path:
    return suite.home().parent / "sketches"


def _sketch_index() -> dict:
    try:
        return json.loads((_sketch_dir() / "index.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _sketch_write_index(ix: dict) -> None:
    d = _sketch_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "index.part"
    tmp.write_text(json.dumps(ix, ensure_ascii=False), "utf-8")
    import os
    os.replace(tmp, d / "index.json")


class SketchIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    geojson: dict


@router.put("/api/m/sketches")
def sketch_put(body: SketchIn, user=Depends(current_user)):
    """PC 필지정보통합조회의 '폰에서 보기로 올리기'. 같은 이름이면 바꿔 씀"""
    fc = body.geojson
    if fc.get("type") != "FeatureCollection" or not isinstance(fc.get("features"), list):
        raise HTTPException(400, "그린 것(GeoJSON FeatureCollection)이 아닙니다")
    data = json.dumps(fc, ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_SKETCH:
        raise HTTPException(413, "그린 것이 너무 큽니다 (5MB 까지)")
    name = body.name.strip()
    with SKETCH_LOCK:
        ix = _sketch_index()
        sid = next((k for k, v in ix.items() if v["name"] == name), None) or secrets.token_hex(8)
        d = _sketch_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{sid}.geojson").write_bytes(data)
        ix[sid] = {"name": name, "features": len(fc["features"]), "at": time.time(),
                   "by": user.get("display_name") or user.get("username")}
        _sketch_write_index(ix)
    return {"id": sid}


@router.get("/api/m/sketches")
def sketch_list(user=Depends(current_user)):
    ix = _sketch_index()
    return {"sketches": sorted(({"id": k, **v} for k, v in ix.items()), key=lambda x: -x["at"])}


def _sketch_id(sid: str) -> str:
    if not (len(sid) == 16 and all(ch in "0123456789abcdef" for ch in sid)) or sid not in _sketch_index():
        raise HTTPException(404, "없는 그림입니다")
    return sid


@router.get("/api/m/sketches/{sid}")
def sketch_get(sid: str, user=Depends(current_user)):
    p = _sketch_dir() / f"{_sketch_id(sid)}.geojson"
    try:
        return Response(p.read_bytes(), media_type="application/geo+json")
    except OSError:
        raise HTTPException(404, "없는 그림입니다")


@router.delete("/api/m/sketches/{sid}")
def sketch_delete(sid: str, user=Depends(current_user)):
    with SKETCH_LOCK:
        sid = _sketch_id(sid)
        ix = _sketch_index()
        ix.pop(sid, None)
        _sketch_write_index(ix)
        (_sketch_dir() / f"{sid}.geojson").unlink(missing_ok=True)
    return {"ok": True}


# =========================== 사업 도면 (관리자 폰에서 겹쳐 보기) ===========================
@router.get("/api/m/drawings/{did}/t/{z}/{x}/{y}.png")
def drawing_tile(did: int, z: int, x: int, y: int, k: str = "", v: int = 0, d: Database = Depends(get_db)):
    _check_key(k)
    from .drawings import _file, _row, _zip
    r = _row(d, did)
    if r["mode"] != "tiles" or v != r["version"]:
        raise HTTPException(404, "없는 그림입니다")
    f = _file(d, r)
    try:
        data = _zip(str(f), f.stat().st_mtime).read(f"{z}/{x}/{y}.png")
    except (KeyError, FileNotFoundError, OSError, TypeError):
        raise HTTPException(404, "없는 그림입니다")
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, max-age=2592000"})


@router.get("/api/m/drawings/{did}/vector")
def drawing_vector(did: int, user=Depends(current_user), d: Database = Depends(get_db)):
    from .drawings import _file, _legend, _row
    r = _row(d, did)
    if r["mode"] != "vector":
        raise HTTPException(404, "선·글자 도면이 아닙니다")
    try:
        fc = json.loads(_file(d, r).read_bytes())
    except (OSError, ValueError, TypeError, AttributeError):
        raise HTTPException(404, "도면 파일이 없습니다")
    fc["styles"] = {ly["key"]: {"color": ly.get("color", ""), "width": ly.get("width", "normal")}
                    for ly in json.loads(r["layers"] or "[]") if ly.get("on", True)}
    fc["legend"] = _legend(r)
    return fc


# =========================== 입찰정보 (보기만) ===========================
from fastapi import Query  # noqa: E402


@router.get("/api/m/bids")
def bids(q: str = "", days: int = Query(30, ge=1, le=120), kind: str = "all", org: str = "", region: str = "",
         industry: str = "", user=Depends(current_user)):
    """나라장터 홈페이지와 같은 검색 (PC 입찰정보와 같은 코드). 안 되면 공공데이터포털 키가 있을 때 그걸로."""
    kinds = ("cnstwk", "servc") if kind == "all" else (kind,)
    if any(k not in ("cnstwk", "servc") for k in kinds):
        raise HTTPException(400, "구분은 공사·용역 중에서 고르세요")
    gs = _suite_mod("g2b_site")
    kn = _suite_mod("koneps")
    try:
        res = gs.search(q.strip()[:60], days, region.strip()[:40], industry.strip()[:40], kinds, org.strip()[:40])
    except gs.SiteError as e:
        site_err = str(e)
    else:
        res["award_error"] = _attach_awards(res, q.strip(), days, kinds)
        return res
    if not kn.load_key():
        raise HTTPException(502, f"나라장터 홈페이지 검색이 안 됩니다: {site_err}")
    try:
        res = kn.search_bids(q.strip()[:60], days, kinds, org.strip()[:40], region.strip()[:40], industry=industry.strip()[:40])
    except kn.KonepsError as e:
        raise HTTPException(502, f"나라장터 홈페이지 검색 실패({site_err}), {e}")
    res.setdefault("steps", []).insert(0, f"나라장터 홈페이지 검색이 안 돼서({site_err}) 공공데이터포털로 찾았습니다")
    return res


def _attach_awards(res: dict, keyword: str, days: int, kinds) -> str | None:
    """마감된 공고에 낙찰 결과 (공공데이터포털 낙찰정보 키가 NAS 에 있을 때만)"""
    kn = _suite_mod("koneps")
    key = kn.load_award_key()
    rgn = res.get("region")
    org = (rgn or {}).get("name", "") if (rgn or {}).get("sigungu") else ""
    if not key or not res.get("bids") or not (keyword or org):
        return None
    try:
        aw = {a.bid_no: a for a in kn._search_awards(keyword, kn._windows(days), kinds, key, org)}
    except kn.KonepsError as e:
        return str(e)
    for r in res["bids"]:
        a = aw.get(r["bid_no"])
        if a:
            r["award"] = a.to_dict()
    return None


@router.get("/api/m/regions")
def regions(user=Depends(current_user)):
    return _suite_mod("g2b_site").regions()
