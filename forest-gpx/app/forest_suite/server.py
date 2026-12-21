"""로컬 웹앱 서버. 이 PC 안에서만 열리고(127.0.0.1), 도면과 키는 PC 밖으로 나가지 않는다.

실행: python -m forest_suite.server   (브라우저가 자동으로 열림)
"""
from __future__ import annotations

import io
import hashlib
import json
import os
import re
import shutil
import threading
import time
import traceback
import uuid
import webbrowser
import zipfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from shapely.ops import unary_union

from .areas import ha_trunc
from .convert_dwg import convert
from .extract import Drawing, looks_like_jibun, read_drawing, select, select_lines
from .pipeline import Job, run
from .paths import CONF, DATA

WEB = Path(getattr(__import__("sys"), "_MEIPASS", Path(__file__).resolve().parent.parent)) / "web"
HOME = DATA
KEYFILE = CONF / "vworld.key"

app = FastAPI(title="산림사업 통합 프로그램")
JOBS: dict[str, dict] = {}
LOCK = threading.Lock()
OPEN_SLOT = threading.Semaphore(1)  # 큰 도면 여러 개를 동시에 변환하면 메모리가 모자라므로 하나씩


# ---------- 도면 열기 (변환·읽기는 오래 걸릴 수 있어 백그라운드) ----------
def _suggest(drw: Drawing) -> dict:
    jib_count: dict[str, int] = {}
    txt_count: dict[str, int] = {}
    for L, _x, _y, t in drw.texts:
        txt_count[L] = txt_count.get(L, 0) + 1
        if looks_like_jibun(t):
            jib_count[L] = jib_count.get(L, 0) + 1
    layers = []
    for li in drw.layers.values():
        rings = [r for r in li.rings if r.area <= 1000e4]
        layers.append({"name": li.name, "score": li.score, "rings": len(rings), "lines": len(li.lines),
                       "ha": str(ha_trunc(sum(r.area for r in rings))),
                       "texts": txt_count.get(li.name, 0), "jibun_texts": jib_count.get(li.name, 0),
                       "median_y": li.median_y})
    # 배치(인쇄 화면) 정보: 뷰포트 안에 있는 레이어는 가산, 모든 뷰포트에서 꺼진 레이어는 감산
    from .layouts import frozen_everywhere, viewport_hits
    for l in layers:
        li = drw.layers[l["name"]]
        rings = [r for r in li.rings if r.area <= 1000e4]
        if drw.layouts and rings:
            n, tot = viewport_hits(drw.layouts, rings)
            l["printed"] = f"{n}/{tot}"
            if l["score"] >= 0 and n:
                l["score"] += 2
        if drw.layouts and frozen_everywhere(drw.layouts, l["name"].removesuffix(" (해치)")):
            l["score"] -= 4
            l["printed"] = "꺼짐"
    cands = [l for l in layers if l["rings"] > 0]
    boundary = sorted(cands, key=lambda l: (-l["score"], l["rings"]))
    pick_b = [boundary[0]["name"]] if boundary and boundary[0]["score"] > 0 else []
    cad = sorted([l for l in cands if "지적" in l["name"] and "대상" not in l["name"]] or
                 [l for l in cands if l["rings"] > 200], key=lambda l: -l["rings"])
    jib = sorted([l for l in layers if l["jibun_texts"] >= 10 and l["jibun_texts"] >= 0.5 * l["texts"]
                  and "대상" not in l["name"]], key=lambda l: -l["jibun_texts"])
    design = [l["name"] for l in layers if "대상" in l["name"] and "지적" in l["name"] and l["jibun_texts"] > 0]
    lay_info = [{"name": li.name, "location": li.location, "legend": li.legend, "viewports": len(li.viewports)}
                for li in drw.layouts]
    return {"titles": drw.title_candidates, "layouts": lay_info,
            "layers": sorted(layers, key=lambda l: (-l["score"], -l["rings"])),
            "suggest": {"boundary": pick_b, "cadastre": [l["name"] for l in cad[:2]],
                        "jibun_text": [l["name"] for l in jib[:2]], "design": design[:1]}}


def _open_worker(jid: str, src: Path) -> None:
    j = JOBS[jid]
    j.update(status="queued", message="앞 도면을 처리하는 중이라 기다리는 중")
    with OPEN_SLOT:
        _open_body(j, src)


def _open_body(j: dict, src: Path) -> None:
    try:
        if src.suffix.lower() == ".dwg":
            j.update(status="converting", message="DWG 를 DXF 로 바꾸는 중")
            dxf, how = convert(src, src.parent / "_work")
            j["converter"] = how
        else:
            dxf = src
        j.update(status="reading", message="도면을 읽는 중")
        t0 = time.time()
        drw = read_drawing(str(dxf))
        j["drawing"] = drw
        j.update(status="ready", message=f"도면을 읽었습니다 ({time.time() - t0:.0f}초)",
                 dxfversion=drw.dxfversion, **_suggest(drw))
    except Exception as e:
        j.update(status="error", message=str(e), trace=traceback.format_exc()[-2000:])


@app.post("/api/open")
async def open_drawing(file: UploadFile = File(...)):
    name = Path(file.filename or "도면.dwg").name
    if Path(name).suffix.lower() not in (".dwg", ".dxf"):
        raise HTTPException(400, "DWG 또는 DXF 파일만 열 수 있습니다.")
    jid = uuid.uuid4().hex[:10]
    folder = HOME / "작업" / jid
    folder.mkdir(parents=True, exist_ok=True)
    src = folder / name
    with src.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    _evict_old_drawings()
    JOBS[jid] = {"id": jid, "file": name, "folder": str(folder), "source": str(src), "status": "queued",
                 "message": "대기 중"}
    threading.Thread(target=_open_worker, args=(jid, src), daemon=True).start()
    return {"id": jid}


MAX_OPEN = 12  # 메모리에 둘 도면 수. 넘으면 오래된 것부터 도면 객체를 놓는다(결과 파일은 남김)


def _evict_old_drawings() -> None:
    live = [j for j in JOBS.values() if j.get("drawing") is not None]
    for j in live[:max(0, len(live) - MAX_OPEN + 1)]:
        j.pop("drawing", None)
        j.update(status="expired", message="오래돼서 도면을 닫았습니다. 다시 열어 주세요.")


def _public(j: dict) -> dict:
    return {k: v for k, v in j.items() if k not in ("drawing", "trace")}


@app.get("/api/jobs/{jid}")
def job_status(jid: str):
    j = JOBS.get(jid) or _404()
    return _public(j)


def _404():
    raise HTTPException(404, "작업을 찾을 수 없습니다. 도면을 다시 열어 주세요.")


# ---------- 배치 그림 ----------
@app.get("/api/jobs/{jid}/layout/{idx}.png")
def layout_png(jid: str, idx: int):
    j = JOBS.get(jid) or _404()
    drw: Drawing = j.get("drawing") or _404()
    if not (0 <= idx < len(drw.layouts)):
        raise HTTPException(404, "배치가 없습니다.")
    out = Path(j["folder"]) / "_layouts" / f"{idx}.png"
    if not out.exists():
        from .layouts import render_layout
        with LOCK:  # 그리기는 메모리를 많이 써서 하나씩
            if not out.exists():
                try:
                    render_layout(drw.doc, drw.layouts[idx].name, out)
                except Exception as e:
                    raise HTTPException(500, f"배치를 그리지 못했습니다: {e}")
    return FileResponse(out, media_type="image/png")


# ---------- 미리보기 ----------
class PreviewReq(BaseModel):
    boundary: list[str]
    cadastre: list[str] = []
    jibun_text: list[str] = []
    epsg: int | None = None   # 좌표계를 알면 지도에 얹을 경위도 경계도 같이 준다


def _xy(coords, step=1):
    return [[round(x, 2), round(y, 2)] for x, y in list(coords)[::step]]


@app.post("/api/jobs/{jid}/preview")
def preview(jid: str, req: PreviewReq):
    j = JOBS.get(jid) or _404()
    drw: Drawing = j.get("drawing") or _404()
    rings, notes = select(drw, req.boundary)
    lines = select_lines(drw, req.boundary)  # 열린 선 (운재로 등) — 면적에는 안 들어감
    if not rings and not lines:
        return {"rings": [], "lines": [], "parcels": [], "labels": [], "notes": notes}
    from shapely.geometry import LineString
    U = unary_union([r.geom for r in rings] + [LineString(ln.pts) for ln in lines])
    minx, miny, maxx, maxy = U.bounds
    m = max(maxx - minx, maxy - miny, 50) * 0.15
    view = (minx - m, miny - m, maxx + m, maxy + m)
    from shapely.geometry import box
    vb = box(*view)
    parcels = []
    for name in req.cadastre:
        li = drw.layers.get(name)
        if not li or len(parcels) > 4000:
            continue
        for r in li.rings:
            if r.geom.intersects(vb):
                g = r.geom.simplify(0.2)
                for p in getattr(g, "geoms", [g]):
                    parcels.append(_xy(p.exterior.coords))
            if len(parcels) > 4000:
                break
    labels = [{"x": round(x, 1), "y": round(y, 1), "t": t} for L, x, y, t in drw.texts
              if L in req.jibun_text and view[0] <= x <= view[2] and view[1] <= y <= view[3]][:1500]
    out = {"view": view, "rings": [{"pts": _xy(r.track_xy()), "ha": str(ha_trunc(r.area)), "layer": r.layer}
                                   for r in rings],
           "lines": [{"pts": _xy(ln.pts), "layer": ln.layer} for ln in lines],
           "total_ha": str(ha_trunc(unary_union([r.geom for r in rings]).area)) if rings else "0",
           "parcels": parcels, "labels": labels, "notes": notes}
    if req.epsg:
        from pyproj import Transformer
        t = Transformer.from_crs(req.epsg, 4326, always_xy=True)
        ll = lambda pts: [[round(la, 7), round(lo, 7)] for lo, la in (t.transform(x, y) for x, y in pts)]
        out["geo"] = {"epsg": req.epsg,
                      "rings": [{"pts": ll(r.track_xy()), "holes": [ll(h) for h in r.tracks()[1:]], "ha": str(ha_trunc(r.area)),
                                 "layer": r.layer} for r in rings],
                      "lines": [{"pts": ll(ln.pts), "layer": ln.layer} for ln in lines]}
    return out


# ---------- 점검 실행 ----------
# ---------- 설계서(엑셀)·사업 분석 ----------
DESIGNS: dict[str, dict] = {}


def _book_out(did: str) -> dict:
    d = DESIGNS[did]
    book = d["book"]
    out = book.to_dict()
    out["parcel_tables"] = [{"sheet": t["sheet"], "count": len(t["parcels"]), "work_ha": t["work_ha"], "region": t["region"]}
                            for t in book.parcel_tables]
    return {"id": did, "file": d["file"], "book": out, "jibun_list": book.jibun_list}


DJOBS: dict[str, dict] = {}
DESIGN_SLOT = threading.Semaphore(1)  # 설계서는 한 번에 하나씩 읽는다 (여러 번 눌러도 순서대로)


@app.post("/api/design")
async def open_design(files: list[UploadFile] = File(...)):
    """설계서 엑셀 하나 또는 여러 개(원가계산서·필지조서가 다른 파일에 있는 경우)를 한 설계서로.
    읽기는 오래 걸릴 수 있어 뒤에서 하고, 화면은 /api/design/job/{jid} 로 파일별 진행을 본다."""
    did = uuid.uuid4().hex[:10]
    folder = HOME / "설계서" / did
    folder.mkdir(parents=True, exist_ok=True)
    paths, used = [], set()
    for file in files:
        name = Path(file.filename or "설계서.xlsx").name
        if Path(name).suffix.lower() not in (".xlsx", ".xlsm", ".xls"):
            shutil.rmtree(folder, ignore_errors=True)
            raise HTTPException(400, f"{name}: 엑셀(.xlsx, .xls) 설계서만 읽을 수 있습니다.")
        stem, suf, n = Path(name).stem, Path(name).suffix, 2
        while name.lower() in used:  # 다른 폴더의 같은 이름 파일
            name, n = f"{stem}({n}){suf}", n + 1
        used.add(name.lower())
        p = folder / name
        with p.open("wb") as f:
            shutil.copyfileobj(file.file, f)
        paths.append(str(p))
    jid = uuid.uuid4().hex[:10]
    DJOBS[jid] = {"state": "queued", "did": did, "files": [{"name": Path(p).name, "status": "waiting", "info": ""} for p in paths],
                  "step": "차례를 기다리는 중", "error": None, "started": time.time()}
    threading.Thread(target=_read_design, args=(jid, did, folder, paths), daemon=True).start()
    return {"job": jid, "files": DJOBS[jid]["files"]}


def _read_design(jid: str, did: str, folder: Path, paths: list[str]) -> None:
    from .designbook import read_designbook
    job = DJOBS[jid]

    def prog(i, name, status, info):
        job["files"][i].update(status=status, info=info)
        job["step"] = f"{name} 읽는 중" if status == "reading" else job["step"]

    with DESIGN_SLOT:
        job["state"] = "running"
        try:
            book = read_designbook(paths, progress=prog)
            job["step"] = "원가계산서·필지표 정리 중"
            DESIGNS[did] = {"book": book, "folder": folder, "file": ", ".join(Path(p).name for p in paths), "lock": threading.Lock()}
            job["state"] = "done"
        except Exception as e:
            job.update(state="failed", error=f"설계서를 읽지 못했습니다: {e}")
            return
    try:  # 내역서는 금방 끝나니 먼저 (열어 둔 시트를 그대로 씀)
        _bill(_design(did))
    except Exception:
        pass
    try:  # 공정·장비·사진은 화면을 먼저 보여 준 뒤 이어서 미리 뽑아 둔다
        design_extras(did)
    except Exception:
        pass


@app.get("/api/design/job/{jid}")
def design_job(jid: str):
    job = DJOBS.get(jid)
    if not job:
        raise HTTPException(404, "읽기 작업이 없습니다. 설계서를 다시 열어 주세요.")
    out = {k: job[k] for k in ("state", "files", "step", "error")}
    out["elapsed"] = round(time.time() - job["started"])
    if job["state"] == "done":
        out["design"] = _book_out(job["did"])
    return out


class TableReq(BaseModel):
    sheet: str


@app.post("/api/design/{did}/table")
def choose_table(did: str, req: TableReq):
    """필지표를 직접 고른다 (도면 없이 분석할 때)."""
    d = _design(did)
    t = next((t for t in d["book"].parcel_tables if t["sheet"] == req.sheet), None)
    if not t:
        raise HTTPException(404, "그 필지표가 없습니다.")
    d["book"].parcels, d["book"].parcel_sheet = t["parcels"], t["sheet"]
    return _book_out(did)


class AnalyzeReq(BaseModel):
    award_amount: int | None = None
    award_rate: float | None = None
    use: dict[str, float] = {}


def _design(did: str):
    d = DESIGNS.get(did)
    if not d:
        raise HTTPException(404, "설계서를 다시 올려 주세요.")
    return d


@app.post("/api/design/{did}/analyze")
def analyze_design(did: str, req: AnalyzeReq):
    from .cost import analyze, award_ratio
    book = _design(did)["book"]
    ratio, note = award_ratio(book, req.award_amount, req.award_rate)
    return {**analyze(book, ratio, req.use, req.award_amount), "ratio_note": note}


EXPORT_SUFFIX = "_낙찰적용_원가분석.xlsx"


def _export_design(d: dict, req: AnalyzeReq) -> tuple[Path, dict]:
    """낙찰 적용 원가분석 엑셀을 설계서 폴더에 만들고 (파일, 분석 결과)"""
    from .cost import analyze, award_ratio, export_xlsx
    book = d["book"]
    ratio, note = award_ratio(book, req.award_amount, req.award_rate)
    res = analyze(book, ratio, req.use, req.award_amount)
    stem = re.sub(r'[\\/:*?"<>|]', "_", book.project or Path(d["file"]).stem)
    try:
        bill = _bill(d)
    except Exception:
        bill = None
    return export_xlsx(book, res, note, Path(d["folder"]) / f"{stem}{EXPORT_SUFFIX}", bill=bill), res


@app.post("/api/design/{did}/export")
def export_design(did: str, req: AnalyzeReq):
    out, _ = _export_design(_design(did), req)
    return FileResponse(out, filename=out.name,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/api/award")
def award(bid_no: str):
    from .koneps import KonepsError, find_award
    try:
        return {"awards": [a.to_dict() for a in find_award(bid_no)]}
    except KonepsError as e:
        raise HTTPException(400, str(e))


@app.get("/api/award/by-name")
def award_by_name(name: str, region: str = "강원특별자치도 철원군", industry: str = "1475"):
    """설계서 사업명으로 나라장터 공고를 찾고, 가장 비슷한 공고들의 낙찰 결과를 붙인다."""
    from . import g2b_site
    from .koneps import KonepsError, find_award, load_award_key
    if not name.strip():
        raise HTTPException(400, "사업명이 없습니다.")
    try:
        res = g2b_site.find_by_name(name.strip(), region.strip(), industry.strip())
    except g2b_site.SiteError as e:
        raise HTTPException(400, str(e))
    res["award_error"] = None
    if load_award_key():
        for c in res["candidates"][:3]:
            try:
                aw = find_award(c["bid_no"] + "-" + c["bid_ord"])
                a = next((x for x in aw if x.amount), None)
                if a:
                    c["award"] = a.to_dict()
            except KonepsError as e:
                res["award_error"] = str(e)
                break
    else:
        res["award_error"] = "낙찰정보서비스 키가 없어 낙찰금액은 못 불러왔습니다 (설정에서 넣어 주세요)."
    return res


# ---------- 산림기능구분도 (PC 에 넣어 두는 자료) ----------
@app.get("/api/forestfn/status")
def forestfn_status():
    from .forestfn import status
    return status()


# ---------- 지도 칸 요청은 따로 정해 둔 일꾼만 ----------
# 산림청·브이월드 지도 칸은 하나에 몇 초~수십 초 걸리기도 한다. 화면이 칸을 수십 장 한꺼번에 부르면
# 서버 일꾼(기본 40)을 다 붙잡아 설정·필지 조회 같은 다른 요청이 십몇 초씩 줄을 섰다(프로그램이 멈춘 듯 보임).
# → 칸 요청은 종류별로 정해 둔 수만큼만 동시에 처리하고, 나머지 요청은 바로 처리되게 한다.
_LIMITS: dict = {}
LIMIT_N = {"fgis": 8, "tiles": 16, "layers": 4, "jibun": 6, "drawing": 2}


def _own_threads(kind: str, fast=None):
    """느린 바깥 요청(산림청·지도 타일)이 서버 일꾼을 다 잡지 않게 종류별 몫(LIMIT_N)만 씀.
    - fast: 줄 서기 전에 먼저 해 보는 빠른 답(PC 에 보관된 그림 등). None 이면 줄을 섬
    - 차례가 왔을 때 화면이 이미 요청을 버렸으면(지도를 옮겨 안 보이는 칸) 하지 않고 넘어감
      (예전엔 지도를 옮길 때마다 안 보이는 칸 수백 개가 줄을 서서, 보관된 그림까지 몇 분씩 못 받았음)"""
    import functools
    import inspect

    def deco(fn):
        sig = inspect.signature(fn)
        params = [p for p in sig.parameters.values()]
        params.append(inspect.Parameter("_req", inspect.Parameter.KEYWORD_ONLY, annotation=Request))

        async def run(*a, _req: Request, **k):
            import anyio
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


def _fgis_saved(kind: str, z: int, x: int, y: int, r: int = 0):
    """PC 에 보관된 산림청 지도 그림은 줄 서지 않고 바로"""
    from .fgis import _disk_get
    if kind not in ("fn", "stand"):
        return None
    got = _disk_get(kind, z, x, y)
    if got:
        if kind == "stand":
            from .fgis import crisp_labels
            got = crisp_labels(got)
        return Response(got, media_type="image/png", headers={"Cache-Control": "max-age=86400"})
    return None


def _blank_png(data: bytes) -> bool:
    from .fgis import _blank
    return _blank(data)


@app.get("/api/fgis/tile/{kind}/{z}/{x}/{y}")
@_own_threads("fgis", fast=_fgis_saved)
def fgis_tile(kind: str, z: int, x: int, y: int, r: int = 0):
    """필지정보통합조회 지도에 겹치는 산림청 지도 (산림기능구분도·나무지도).
    일부만 받았으면 503 → 화면이 조금씩 더 기다리며 다시 받음 (r = 몇 번째). 여덟 번째부터는 받은 만큼이라도 보여 줌"""
    from .fgis import FgisError, overlay_tile_ex
    try:
        data, complete = overlay_tile_ex(kind, z, x, y)
    except FgisError as e:
        raise HTTPException(503, str(e))  # 보관하지 않음 → 다시 보면 또 받아 봄
    if not complete and r < 8:
        raise HTTPException(503, "산림청 지도 일부를 아직 못 받음")
    blank = complete and _blank_png(data)
    if blank and r < 2 and z >= 11:  # 빈 그림: 산림청이 바빠서일 수 있어 두 번 더 받아 봄, 보관은 안 함
        raise HTTPException(503, "산림청 지도가 빈 그림을 줌")
    if blank:
        complete = False
    if kind == "stand":
        from .fgis import crisp_labels
        data = crisp_labels(data)
    # 일부만 받은 그림은 보관하지 않음 (빈 칸이 하루 동안 남던 문제)
    return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=86400" if complete else "no-store"})


@app.get("/api/fgis/legend-view/{kind}")
@_own_threads("layers")
def fgis_legend_view(kind: str, w: float, s: float, e: float, n: float, z: int):
    """인쇄 범례: 화면에 보이는 산림청 지도 색만"""
    from .fgis import FgisError, legend_in_view
    try:
        return legend_in_view(kind, (w, s, e, n), z)
    except FgisError as er:
        raise HTTPException(400, str(er))


@app.get("/api/fgis/legend/{kind}")
def fgis_legend(kind: str):
    from .fgis import FgisError, legend
    try:
        return legend(kind)
    except FgisError as e:
        return {"items": [], "src": str(e)}


@app.post("/api/forestfn/fgis-test")
def forestfn_fgis_test():
    from .fgis import test
    return test()


@app.post("/api/forestfn/import")
def forestfn_import(file: UploadFile = File(...)):
    from .forestfn import ForestFnError, start_import
    name = file.filename or "forestfn.zip"
    if Path(name).suffix.lower() not in (".zip", ".shp"):
        raise HTTPException(400, "브이월드에서 받은 산림기능구분도 zip 파일을 넣어 주세요.")
    dst = CONF / ("forestfn_upload" + Path(name).suffix.lower())
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "wb") as f:
        shutil.copyfileobj(file.file, f, 4 << 20)
    try:
        start_import(dst, name)
    except ForestFnError as e:
        raise HTTPException(409, str(e))
    return {"started": True, "name": name}


@app.get("/api/update/check")
def update_check():
    from .updater import check
    return check()


@app.post("/api/update/install")
def update_install():
    from .updater import UpdateError, start_install
    try:
        start_install()
    except UpdateError as e:
        raise HTTPException(409, str(e))
    return {"started": True}


@app.get("/api/update/status")
def update_status():
    from .updater import STATE
    return STATE


@app.get("/api/topo/status")
def topo_status():
    from .topo import status
    return status()


@app.post("/api/topo/import")
def topo_import(files: list[UploadFile] = File(...)):
    import re as _re

    from .topo import TopoError, start_import
    up = CONF / "topo_upload"
    up.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, f in enumerate(files):
        name = Path(f.filename or "topo.zip").name
        if Path(name).suffix.lower() != ".zip":
            raise HTTPException(400, "국토정보플랫폼에서 받은 수치지형도 zip 파일을 넣어 주세요.")
        dst = up / f"{i}_{_re.sub(r'[^0-9A-Za-z가-힣_.-]', '_', name)}"  # 원래 이름(…MAP5000…)으로 축척을 안다
        with open(dst, "wb") as out:
            shutil.copyfileobj(f.file, out, 4 << 20)
        paths.append(dst)
    try:
        start_import(paths)
    except TopoError as e:
        raise HTTPException(409, str(e))
    return {"started": True, "files": len(paths)}


@app.post("/api/topo/clear")
def topo_clear():
    from .topo import STATE, clear
    if STATE["building"]:
        raise HTTPException(409, "넣는 중에는 지울 수 없습니다.")
    clear()
    return {"ok": True}


@app.get("/api/contour")
@_own_threads("layers")
def contour_geojson(w: float, s: float, e: float, n: float, z: int):
    from .contour import ContourError, geojson
    try:
        return geojson((w, s, e, n), z)
    except ContourError as er:
        raise HTTPException(400, str(er))


@app.get("/api/ri")
@_own_threads("layers")
def ri_geojson(w: float, s: float, e: float, n: float, z: int):
    from .ri import RiError, geojson
    try:
        return geojson((w, s, e, n), z)
    except RiError as er:
        raise HTTPException(400, str(er))


@app.get("/api/forestfn/check-update")
def forestfn_check_update():
    from .forestfn import check_update
    return check_update()


# ---------- 필지정보통합조회 ----------
def _parcel_call(fn, *a):
    from .vworld import VWorldError
    try:
        return fn(*a)
    except VWorldError as e:
        raise HTTPException(400, str(e))


@app.get("/api/parcel/at")
def parcel_at(lon: float, lat: float):
    from .parcelinfo import basic_point
    r = _parcel_call(basic_point, lon, lat)
    if r is None:
        raise HTTPException(404, "이 자리에는 필지가 없습니다.")
    return r


@app.get("/api/parcel/search")
def parcel_search(q: str):
    from .parcelinfo import basic_search
    r = _parcel_call(basic_search, q)
    if r is None:
        raise HTTPException(404, "못 찾음")
    return r


class ParcelDetailReq(BaseModel):
    pnu: str
    lon: float
    lat: float
    geometry: dict | None = None


@app.post("/api/parcel/detail")
def parcel_detail(req: ParcelDetailReq):
    from .parcelinfo import detail
    r = _parcel_call(detail, req.pnu, req.lon, req.lat, req.geometry)
    return {k: v for k, v in r.items() if k != "forest_need"}


class ParcelForestReq(BaseModel):
    pnu: str
    geometry: dict | None = None
    jimok: str = ""


@app.post("/api/parcel/forest")
def parcel_forest(req: ParcelForestReq):
    """상세 뒤이어 산림기능·나무지도 (산림청 지도 정보조회, 1~2초)"""
    from .parcelinfo import forest
    return _parcel_call(forest, req.pnu, req.geometry, req.jimok)


class ParcelDxfReq(BaseModel):
    parcels: list[dict]
    radius: int = 100
    contour: int = 0  # 등고선 간격(m), 0 = 넣지 않음


@app.post("/api/parcel/dxf")
def parcel_dxf(req: ParcelDxfReq):
    from urllib.parse import quote
    from .parcelinfo import dxf_name, export_dxf
    info: dict = {}
    data, epsg, n = _parcel_call(export_dxf, req.parcels, req.radius, None, req.contour, None, info)
    fn = dxf_name(req.parcels, epsg, req.radius)
    return Response(data, media_type="application/dxf",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fn)}", "X-Near-Count": str(n),
                             "X-Contour-Source": info.get("contour_source", "")})


class ParcelXlsxReq(BaseModel):
    parcels: list[dict]


@app.post("/api/parcel/xlsx")
def parcel_xlsx(req: ParcelXlsxReq):
    from urllib.parse import quote
    from .parcelinfo import export_xlsx, xlsx_name
    data = _parcel_call(export_xlsx, req.parcels)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(xlsx_name(req.parcels))}"})


@app.get("/api/bids")
def bids(q: str = "", days: int = 30, kind: str = "all", org: str = "", region: str = "", industry: str = "",
         source: str = "site"):
    """기본은 나라장터 홈페이지와 같은 검색. 홈페이지가 안 되면 공공데이터포털 API 로 찾는다."""
    from .koneps import KonepsError, search_bids
    kinds = ("cnstwk", "servc") if kind == "all" else (kind,)
    if any(k not in ("cnstwk", "servc") for k in kinds):
        raise HTTPException(400, "구분은 공사·용역 중에서 고르세요.")
    site_err = None
    if source == "site":
        from . import g2b_site
        try:
            res = g2b_site.search(q.strip(), days, region.strip(), industry.strip(), kinds, org.strip())
            res["award_error"] = _attach_awards(res, q.strip(), days, kinds)
            return res
        except g2b_site.SiteError as e:
            site_err = str(e)
    try:
        res = search_bids(q.strip(), days, kinds, org.strip(), region.strip(), industry=industry.strip())
    except KonepsError as e:
        raise HTTPException(400, (f"나라장터 홈페이지 검색 실패({site_err}), " if site_err else "") + str(e))
    if site_err:
        res.setdefault("steps", []).insert(0, f"나라장터 홈페이지 검색이 안 돼서({site_err}) 공공데이터포털로 찾았습니다")
    return res


def _attach_awards(res: dict, keyword: str, days: int, kinds) -> str | None:
    """마감된 공고에 낙찰 결과를 붙인다 (공공데이터포털 낙찰정보서비스 키가 있을 때)."""
    from .koneps import KonepsError, _search_awards, _windows, load_award_key
    key = load_award_key()
    rgn = res.get("region")
    org = (rgn or {}).get("name", "") if (rgn or {}).get("sigungu") else ""
    if not key or not res["bids"] or not (keyword or org):
        return None
    try:
        aw = {a.bid_no: a for a in _search_awards(keyword, _windows(days), kinds, key, org)}
    except KonepsError as e:
        return str(e)
    for r in res["bids"]:
        a = aw.get(r["bid_no"])
        if a:
            r["award"] = a.to_dict()
    return None


@app.get("/api/regions")
def regions_list():
    from .g2b_site import regions
    return regions()


@app.get("/api/presets")
def presets():
    from .cost import DEFAULT_USE, load_presets
    return {**load_presets(), "fallback": DEFAULT_USE}


class PresetReq(BaseModel):
    name: str
    use: dict[str, float] = {}


@app.post("/api/presets")
def put_preset(req: PresetReq):
    from .cost import save_preset
    if not req.name.strip():
        raise HTTPException(400, "프리셋 이름을 입력하세요.")
    try:
        return save_preset(req.name.strip(), req.use)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/presets/delete")
def del_preset(req: PresetReq):
    from .cost import delete_preset
    try:
        return delete_preset(req.name)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/presets/default")
def default_preset(req: PresetReq):
    from .cost import set_default_preset
    try:
        return set_default_preset(req.name)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/design/{did}/extras")
def design_extras(did: str):
    """공정·장비·설명/시방·사진. 처음 한 번만 뽑아 두고 다시 쓴다."""
    from .design_extras import extras
    d = _design(did)
    if "extras" not in d:
        with d.setdefault("lock", threading.Lock()):
            if "extras" not in d:
                paths = d["book"].path.split(";")
                d["extras"] = extras(paths)  # 사진은 사진 탭을 열 때 따로 (/photos)
    return d["extras"]


@app.get("/api/design/{did}/photos")
def design_photos(did: str):
    """설계서 엑셀에 붙은 사진. 큰 파일은 오래 걸려 사진 탭을 처음 열 때만 뽑는다."""
    from .design_extras import photos
    d = _design(did)
    if "photos" not in d:
        with d.setdefault("photo_lock", threading.Lock()):
            if "photos" not in d:
                d["photos"] = photos(d["book"].path.split(";"), Path(d["folder"]) / "_사진")
    return {"photos": d["photos"]}


def _bill(d: dict) -> dict:
    """설계서의 내역서 시트들 (설계내역서 → 총괄설계내역서 → '…내역서'). 처음 한 번만 읽는다."""
    if "bill" in d:
        return d["bill"]
    with d.setdefault("bill_lock", threading.Lock()):  # 동시에 여러 번 불려도 한 번만 읽음
        return _bill_read(d)


def _bill_read(d: dict) -> dict:
    if "bill" not in d:
        from .billsheet import bills
        from .designbook import _sheets
        paths = d["book"].path.split(";")
        sheets = []
        for p in paths:
            try:
                sheets += [(f"{Path(p).name}:{n}" if len(paths) > 1 else n, rows) for n, rows in _sheets(p)]
            except Exception:
                continue
        d["bill"] = bills(sheets)
    return d["bill"]


@app.get("/api/design/{did}/bill")
def design_bill(did: str):
    return _bill(_design(did))


@app.get("/api/design/{did}/photo/{name}")
def design_photo(did: str, name: str):
    d = _design(did)
    p = Path(d["folder"]) / "_사진" / Path(name).name
    if not p.is_file():
        raise HTTPException(404, "사진이 없습니다.")
    return FileResponse(p)


class RunReq(BaseModel):
    project: str
    boundary: list[str]
    cadastre: list[str] = []
    jibun_text: list[str] = []
    design: list[str] = []
    epsg: int | None = None
    waypoints: bool = False
    design_id: str | None = None


@app.post("/api/jobs/{jid}/run")
def run_job(jid: str, req: RunReq):
    j = JOBS.get(jid) or _404()
    drw = j.get("drawing") or _404()
    if not req.project.strip():
        raise HTTPException(400, "사업명을 입력하세요.")
    out = Path(j["folder"]) / "결과"
    job = Job(j["source"], req.project.strip(), req.boundary, str(out), req.cadastre, req.jibun_text,
              req.design, None, 1000, None, req.epsg, True, req.waypoints)
    if req.design_id and req.design_id in DESIGNS:  # 설계서 필지조서가 있으면 그 지번이 설계 지번
        book = DESIGNS[req.design_id]["book"]
        if book.jibun_list:
            job.design_jibun = book.jibun_list
            job.design_areas = {p.jibun: p.work_m2 for p in book.parcels}
        if len(book.parcel_tables) > 1:  # 표가 여러 개면 경계 아래 지번으로 고르게 넘긴다
            job.design_tables = [{"sheet": t["sheet"], "parcels": [(p.jibun, p.work_m2) for p in t["parcels"]]}
                                 for t in book.parcel_tables]
    with LOCK:  # 지우기와 다시 쓰기를 한꺼번에 (같은 도면을 동시에 실행해도 파일이 엉키지 않게)
        if out.exists():  # 다시 실행하면 이전 결과를 지우고 새로 만든다
            shutil.rmtree(out)
        rep = run(job, drw=drw)
    j["report"] = rep
    j["out"] = str(out)
    j["boundary_layers"] = list(req.boundary)
    return rep


@app.get("/api/jobs/{jid}/file/{name}")
def get_file(jid: str, name: str):
    j = JOBS.get(jid) or _404()
    if not j.get("out"):
        raise HTTPException(404, "먼저 점검을 실행하세요.")
    p = Path(j["out"]) / Path(name).name
    if not p.is_file():
        raise HTTPException(404, "파일이 없습니다.")
    if p.suffix.lower() == ".html":  # 보고서는 브라우저에서 바로 열리게
        return FileResponse(p, media_type="text/html; charset=utf-8")
    return FileResponse(p, filename=p.name)


@app.get("/api/jobs/{jid}/zip")
def get_zip(jid: str):
    j = JOBS.get(jid) or _404()
    out = Path(j["out"]) if j.get("out") else None
    if out is None or not out.is_dir():
        raise HTTPException(404, "먼저 점검을 실행하세요.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in out.iterdir():
            if p.is_file():
                z.write(p, p.name)
    buf.seek(0)
    stem = (j.get("report") or {}).get("사업명", "결과")
    stem = re.sub(r'[\\/:*?"<>|]', "_", stem)
    from urllib.parse import quote
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(stem)}.zip"})


@app.get("/api/batch/zip")
def batch_zip(ids: str):
    """여러 도면 결과를 사업명 폴더별로 묶어 zip 하나로."""
    buf = io.BytesIO()
    n = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        used = set()
        for jid in ids.split(","):
            j = JOBS.get(jid.strip())
            if not j or not j.get("out") or not Path(j["out"]).is_dir():
                continue
            name = re.sub(r'[\\/:*?"<>|]', "_", (j.get("report") or {}).get("사업명", jid))
            folder, k = name, 2
            while folder in used:
                folder, k = f"{name} ({k})", k + 1
            used.add(folder)
            for p in Path(j["out"]).iterdir():
                if p.is_file():
                    z.write(p, f"{folder}/{p.name}")
                    n += 1
    if not n:
        raise HTTPException(404, "받을 결과가 없습니다. 먼저 점검을 실행하세요.")
    buf.seek(0)
    from urllib.parse import quote
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote('경계추출_일괄결과')}.zip"})


# ---------- 준공사진 (회사 NAS 준공사진 서버) ----------
def _jk(fn, *args, **kw):
    from . import junkong
    try:
        return fn(*args, **kw)
    except junkong.JunkongError as e:
        raise HTTPException(e.status if 400 <= e.status < 600 else 502, str(e))


class PhotoLogin(BaseModel):
    url: str
    username: str
    password: str


@app.get("/api/photo/status")
def photo_status():
    from . import junkong
    return junkong.status()


@app.post("/api/photo/login")
def photo_login(req: PhotoLogin):
    from . import junkong
    return _jk(junkong.login, req.url, req.username, req.password)


@app.post("/api/photo/logout")
def photo_logout():
    from . import junkong
    return _jk(junkong.logout)


@app.api_route("/api/photo/admin/{path:path}", methods=["GET", "POST", "PATCH"])
async def photo_admin(path: str, request: Request):
    """준공사진 관리 (직원 계정·휴지통·NAS 폴더 가져오기·권한 점검·내 비밀번호) — 준공사진 서버 관리자 주소로 전달"""
    from . import junkong
    body = None
    if request.method in ("POST", "PATCH"):
        raw = await request.body()
        body = json.loads(raw) if raw else {}
    return _jk(junkong.admin, request.method, path, body)


@app.get("/api/photo/years")
def photo_years():
    from . import junkong
    return _jk(junkong.years)


@app.get("/api/photo/sites")
def photo_sites(year: int | None = None, match: str | None = None):
    from . import junkong
    rows = _jk(junkong.sites, year)
    best = junkong.match_site(match, rows) if match else None
    return {"sites": rows, "match": best["id"] if best else None}


@app.get("/api/photo/sites/{site_id}/photos")
def photo_list(site_id: int):
    from . import junkong
    return {"photos": _jk(junkong.photos, site_id)}


@app.get("/api/photo/image/{photo_id}")
def photo_image(photo_id: int, size: str = "s"):
    from fastapi.responses import Response
    from . import junkong
    if size not in ("s", "m", "full"):
        raise HTTPException(400, "size 는 s, m, full")
    data, ctype = _jk(junkong.image, photo_id, size, HOME / "준공사진_미리보기")
    return Response(data, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/photo/sites/{site_id}/gpx")
def photo_gpx(site_id: int, name: str = "현장"):
    from fastapi.responses import Response
    from urllib.parse import quote
    from . import junkong
    rows = _jk(junkong.photos, site_id)
    body = junkong.site_gpx({"name": name}, rows)
    fn = re.sub(r'[\\/:*?"<>|]', "_", name) + "_준공사진위치.gpx"
    return Response(body, media_type="application/gpx+xml",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fn)}"})


# ---------- 사업 (NAS 산림사업 서버: 여러 PC 가 같은 사업 목록·파일) ----------
def _fs(fn, *args, **kw):
    from . import forest_server as fs
    try:
        return fn(*args, **kw)
    except fs.ServerError as e:
        code = e.status if 400 <= e.status < 600 else 502
        raise HTTPException(code, dict(e.detail, message=str(e)) if e.detail else str(e))


class BizLogin(BaseModel):
    url: str
    username: str
    password: str


@app.get("/api/biz/status")
def biz_status():
    from . import forest_server as fs
    return fs.status()


@app.post("/api/biz/login")
def biz_login(req: BizLogin):
    from . import forest_server as fs
    return _fs(fs.login, req.url, req.username, req.password)


@app.post("/api/biz/logout")
def biz_logout():
    from . import forest_server as fs
    return _fs(fs.logout)


@app.get("/api/biz/years")
def biz_years():
    from . import forest_server as fs
    return _fs(fs.years)


@app.get("/api/biz/projects")
def biz_projects(year: int | None = None, status: str | None = None, q: str = ""):
    from . import forest_server as fs
    return _fs(fs.projects, year, status, q)


class SketchReq(BaseModel):
    name: str
    geojson: dict


@app.post("/api/biz/sketch")
def biz_sketch(req: SketchReq):
    """필지정보통합조회 '폰으로': 그린 것을 회사 서버에 올려 폰 웹에서 보이게"""
    from . import forest_server as fs
    if not req.name.strip():
        raise HTTPException(400, "이름을 넣어 주세요.")
    return _fs(fs.sketch_put, req.name.strip()[:80], req.geojson)


@app.get("/api/biz/sketches")
def biz_sketches():
    """'폰으로' 옆 목록: 회사 서버에 올린 그림"""
    from . import forest_server as fs
    return _fs(fs.sketch_list)


@app.delete("/api/biz/sketch/{sid}")
def biz_sketch_delete(sid: str):
    from . import forest_server as fs
    try:
        return _fs(fs.sketch_delete, sid)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/biz/match")
def biz_match(name: str, year: int | None = None):
    from . import forest_server as fs
    return {"items": _fs(fs.match, name, year)}


def _link_photo_site(proj: dict) -> tuple[dict, str]:
    """사업과 같은 이름의 준공사진 현장(폴더)을 만들고 사업에 연결. (사업, 안내 글)"""
    from . import forest_server as fs
    from . import junkong
    if (proj.get("links") or {}).get("photo_site"):
        return proj, ""
    if not junkong.status().get("logged_in"):
        return proj, "준공사진 서버에 로그인돼 있지 않아 준공사진 현장은 만들지 않았습니다 (준공사진 메뉴에서 로그인 후 사업 화면의 '준공사진 현장 만들기')."
    try:
        site = junkong.create_site(proj["name"], proj.get("year"))
    except junkong.JunkongError as e:
        return proj, f"준공사진 현장을 만들지 못했습니다: {e}"
    link = {"id": site.get("id"), "name": site.get("name") or proj["name"], "year": site.get("year") or proj.get("year"),
            "at": time.strftime("%Y-%m-%d %H:%M")}
    for _ in range(3):
        try:
            cur = fs.get(proj["id"])
            proj = fs.update(proj["id"], {"rev": cur["rev"], "links": dict(cur.get("links") or {}, photo_site=link)})
            return proj, f"준공사진에 '{link['name']}' 현장을 만들어 연결했습니다."
        except fs.ServerError as e:
            if e.status != 409:
                return proj, f"준공사진 현장은 만들었지만 사업에 연결하지 못했습니다: {e}"
    return proj, "준공사진 현장은 만들었지만 사업에 연결하지 못했습니다 (다른 PC 에서 고치는 중)."


@app.post("/api/biz/projects")
def biz_create(body: dict):
    """사업 만들기 + 같은 이름 준공사진 현장(폴더)도 만들어 연결"""
    from . import forest_server as fs
    proj = _fs(fs.create, body)
    proj, note = _link_photo_site(proj)
    return dict(proj, photo_note=note)


@app.post("/api/biz/parse-start")
async def biz_parse_start(file: UploadFile = File(...)):
    """착수계(엑셀·PDF·한글)에서 새 사업 정보 읽기"""
    from . import startdoc
    try:
        return startdoc.read(file.filename or "", await file.read())
    except startdoc.StartDocError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"착수계를 읽지 못했습니다: {e}") from e


@app.post("/api/biz/projects/{pid}/photo-site")
def biz_photo_site(pid: str):
    """예전에 만든 사업: 준공사진 현장 만들어 연결"""
    from . import forest_server as fs
    proj, note = _link_photo_site(_fs(fs.get, pid))
    if not (proj.get("links") or {}).get("photo_site"):
        raise HTTPException(400, note)
    return dict(proj, photo_note=note)


@app.get("/api/biz/projects/{pid}")
def biz_get(pid: str):
    from . import forest_server as fs
    return _fs(fs.get, pid)


@app.patch("/api/biz/projects/{pid}")
def biz_update(pid: str, body: dict):
    from . import forest_server as fs
    return _fs(fs.update, pid, body)


@app.delete("/api/biz/projects/{pid}")
def biz_delete(pid: str):
    from . import forest_server as fs
    return _fs(fs.delete, pid)


@app.get("/api/biz/projects/{pid}/files")
def biz_files(pid: str):
    from . import forest_server as fs
    return _fs(fs.files, pid)


@app.post("/api/biz/projects/{pid}/files")
async def biz_upload(pid: str, files: list[UploadFile] = File(...), kind: str = "기타", source: str = "",
                     replace: bool = False):
    from . import forest_server as fs
    out = []
    for f in files:
        data = await f.read()
        out.append(_fs(fs.upload, pid, f.filename or "파일", data, kind, source, replace))
    return {"files": out}


@app.get("/api/biz/projects/{pid}/boundary")
def biz_boundary(pid: str):
    """사업 경계(경계추출 GPX) 선 — 동선 보기 지도에 겹쳐 그림"""
    from . import forest_server as fs
    return _fs(fs.boundary, pid)


@app.get("/api/biz/projects/{pid}/files/{fid}")
def biz_download(pid: str, fid: int, name: str = "파일"):
    from urllib.parse import quote
    from . import forest_server as fs
    data, _ = _fs(fs.download, pid, fid)
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


# ---------- 현장관리 (근로자·배정·동선 보기, 같은 산림사업 서버) ----------
@app.get("/api/site/gpx")
def site_gpx(request: Request):
    from urllib.parse import quote
    from . import forest_server as fs
    params = dict(request.query_params)
    data, fn = _fs(fs.gps_gpx, params)
    name = params.get("name") or fn
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    return Response(data, media_type="application/gpx+xml",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.get("/api/site/gpx-export")
def site_gpx_export(day: str, workers: str, mode: str = "one", project_id: str = "", project_name: str = ""):
    """전체·고른 근로자 GPX 내보내기 (한 파일에 사람별 트랙, 또는 사람별 파일 zip)"""
    from urllib.parse import quote
    from . import forest_server as fs
    ids = [int(x) for x in workers.split(",") if x.strip().isdigit()][:200]
    data, fn, ctype = _fs(fs.gps_export, day, project_id, ids, "zip" if mode == "zip" else "one", project_name)
    return Response(data, media_type=ctype, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fn)}"})


# ---- 폰 도면 (근로자 앱 도면 겹쳐 보기): 경계추출이 사업에 저장한 도면으로 만들어 NAS 에 올림 ----
def _dj(fn, *a):
    from . import forest_server as fs
    try:
        return _fs(fn, *a)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except fs.ServerError as e:  # _fs 밖에서 난 것
        raise HTTPException(e.status if 400 <= e.status < 600 else 502, str(e))


@app.get("/api/drawing/saved")
@_own_threads("drawing")
def drawing_saved(pid: str):
    from . import drawing_jobs as dj
    return {"drawings": _dj(dj.saved_drawings, pid)}


class DrawingOpen(BaseModel):
    pid: str
    fid: int


@app.post("/api/drawing/open")
@_own_threads("drawing")
def drawing_open(body: DrawingOpen):
    from . import drawing_jobs as dj
    return _dj(dj.open_job, body.pid, body.fid)


class DrawingPreview(BaseModel):
    epsg: int


@app.post("/api/drawing/{job}/preview")
@_own_threads("drawing")
def drawing_preview(job: str, body: DrawingPreview):
    from . import drawing_jobs as dj
    return _dj(dj.preview, job, body.epsg)


class DrawingPublish(BaseModel):
    job: str | None = None
    pid: str
    drawing_id: int | None = None
    name: str
    mode: str = "tiles"
    epsg: int | None = None
    styles: list[dict] = []
    worker_ids: list[int] = []


@app.post("/api/drawing/publish")
def drawing_publish(body: DrawingPublish):
    from . import drawing_jobs as dj
    req = body.model_dump()
    return {"run": _dj(dj.publish, req.pop("job"), req)}


@app.get("/api/drawing/progress/{run}")
def drawing_progress(run: str):
    from . import drawing_jobs as dj
    return dj.progress(run)


@app.post("/api/site-mapkey")
def site_mapkey():
    """근로자 앱 지도: 이 PC 의 브이월드 키를 NAS 서버에 저장"""
    from . import forest_server as fs
    return _fs(fs.push_map_key)


@app.api_route("/api/site/{path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"])
async def site_proxy(path: str, request: Request):
    from . import forest_server as fs
    body = None
    if request.method in ("POST", "PATCH", "PUT"):
        # 다른 웹사이트가 text/plain 으로 몰래 보내는 요청(사전 확인 없이 옴)을 막음: 이 화면은 늘 JSON 으로 보냄
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "JSON 으로 보내야 합니다")
        raw = await request.body()
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            raise HTTPException(400, "JSON 형식이 아닙니다")
    return _fs(fs.gps, request.method, path, dict(request.query_params), body)


@app.delete("/api/biz/projects/{pid}/files/{fid}")
def biz_delete_file(pid: str, fid: int):
    from . import forest_server as fs
    return _fs(fs.delete_file, pid, fid)


class BizSave(BaseModel):
    pid: str
    source: str  # boundary(경계추출) | design(사업분석)
    id: str      # 경계추출 작업 번호 또는 설계서 번호
    award_amount: int | None = None
    award_rate: float | None = None
    use: dict[str, float] = {}
    parcels: list[dict] | None = None  # 필지정보통합조회에서 고른 필지
    bid: dict | None = None            # 입찰정보 한 건 (파일 없이 연결만)
    site: dict | None = None           # 준공사진 현장 (파일 없이 연결만)


def _kind_for(p: Path) -> str:
    s = p.suffix.lower()
    if s in (".gpx", ".dxf", ".dwg", ".kml", ".shp"):
        return "경계"
    if s in (".html", ".md", ".pdf"):
        return "보고서"
    if s in (".xlsx", ".xlsm", ".xls"):
        return "설계서"
    return "기타"


DRAWING_MAX_BYTES = 300 * 1024 * 1024  # NAS 서버 올리기 한도(MAX_UPLOAD_MB)와 같게


def _drawing_files(j: dict, summary: dict) -> list[tuple[Path, str]]:
    """원본 도면 + <이름>.도면정보.json (현장관리 › 도면에서 폰 도면을 만들 때 씀). 너무 크면 빼고 요약에 적음"""
    src = Path(j.get("source") or "")
    if not src.is_file():
        return []
    if src.stat().st_size > DRAWING_MAX_BYTES:
        summary["drawing_skipped"] = "크기 초과"
        return []
    crs = (j.get("report") or {}).get("좌표계") or {}
    h = hashlib.sha256()
    with src.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    info = {"epsg": crs.get("epsg") if crs.get("확정") else None, "crs_summary": crs.get("판정", ""),
            "boundary_layers": list(j.get("boundary_layers") or []), "source": src.name, "sha256": h.hexdigest()}
    folder = Path(j["folder"]) / "도면정보"
    folder.mkdir(parents=True, exist_ok=True)
    ip = folder / (src.stem + ".도면정보.json")
    ip.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return [(src, "도면"), (ip, "도면")]


def biz_collect(req: BizSave) -> tuple[list[tuple[Path, str]], dict, str]:
    """저장할 파일 [(경로, 종류)], 사업 화면 요약(links 에 넣음), 만든 기능 이름"""
    stamp = time.strftime("%Y-%m-%d %H:%M")
    if req.source == "boundary":
        j = JOBS.get(req.id) or _404()
        out = Path(j["out"]) if j.get("out") else None
        if out is None or not out.is_dir():
            raise HTTPException(400, "먼저 점검을 실행하세요.")
        files = [(p, _kind_for(p)) for p in sorted(out.iterdir()) if p.is_file()]
        rep = j.get("report") or {}
        b = rep.get("경계") or {}
        summary = {"boundary": {"area": b.get("사업면적"), "zones": b.get("구역 수"), "gpx": rep.get("GPX"),
                                "dxf": rep.get("DXF"), "drawing": j.get("file"), "at": stamp}}
        files += _drawing_files(j, summary["boundary"])
        return files, summary, "경계추출"
    if req.source == "design":
        d = _design(req.id)
        book = d["book"]
        folder = Path(d["folder"])
        files = [(p, "설계서") for p in sorted(folder.iterdir())
                 if p.is_file() and p.suffix.lower() in (".xlsx", ".xlsm", ".xls") and not p.name.endswith(EXPORT_SUFFIX)]
        out, res = _export_design(d, AnalyzeReq(award_amount=req.award_amount, award_rate=req.award_rate, use=req.use))
        files.append((out, "보고서"))
        work = sum((p.work_m2 or 0) for p in book.parcels)
        summary = {"design": {"project": book.project, "contract": book.contract, "total_project": book.total_project,
                              "award_amount": req.award_amount, "contract_applied": round(res.get("contract_applied") or 0),
                              "margin_pct": round(res.get("margin_pct") or 0, 1), "parcels": len(book.parcels),
                              "work_ha": round(work / 10000, 2) if work else None, "site": book.site, "at": stamp}}
        return files, summary, "사업분석"
    if req.source == "parcels":
        from .parcelinfo import export_xlsx, xlsx_name
        ps = req.parcels or []
        if not ps:
            raise HTTPException(400, "필지를 먼저 고르세요.")
        tmp = HOME / "사업저장" / uuid.uuid4().hex[:10]
        tmp.mkdir(parents=True, exist_ok=True)
        x = tmp / xlsx_name(ps)
        x.write_bytes(_parcel_call(export_xlsx, ps))
        feats = [{"type": "Feature", "geometry": q.get("geometry"),
                  "properties": {"이름": q.get("name"), "pnu": q.get("pnu"), "지목": q.get("jimok"),
                                 "면적㎡": (q.get("area") or {}).get("m2"), "소유": (q.get("owner") or {}).get("kind")}}
                 for q in ps if q.get("geometry")]
        g = tmp / (x.stem + ".geojson")
        g.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False), encoding="utf-8")
        m2 = sum(((q.get("area") or {}).get("m2") or 0) for q in ps)
        owners: dict[str, int] = {}
        for q in ps:
            k = (q.get("owner") or {}).get("kind") or "미확인"
            owners[k] = owners.get(k, 0) + 1
        summary = {"parcels": {"count": len(ps), "area_ha": round(m2 / 10000, 4) if m2 else None, "owners": owners,
                               "names": [q.get("name") for q in ps[:3]], "xlsx": x.name, "at": stamp}}
        return [(x, "필지"), (g, "필지")], summary, "필지정보통합조회"
    if req.source == "bid":
        b = req.bid or {}
        if not b.get("bid_no"):
            raise HTTPException(400, "공고번호가 없는 공고입니다.")
        a = b.get("award") or {}
        summary = {"bid_no": b.get("bid_no"), "bid": {
            "no": b.get("bid_no"), "ord": b.get("bid_ord"), "name": b.get("name"), "org": b.get("org"),
            "close": b.get("close"), "presmpt": b.get("presmpt"), "url": b.get("url"),
            "winner": a.get("winner"), "amount": a.get("amount"), "rate": a.get("rate"),
            "participants": a.get("participants"), "at": stamp}}
        return [], summary, "입찰정보"
    if req.source == "photo":
        st = req.site or {}
        if not st.get("id"):
            raise HTTPException(400, "준공사진 현장을 먼저 고르세요.")
        summary = {"photo_site": {"id": st.get("id"), "name": st.get("name"), "year": st.get("year"), "at": stamp}}
        return [], summary, "준공사진"
    raise HTTPException(400, "알 수 없는 저장 종류")


@app.post("/api/biz/save")
def biz_save(req: BizSave):
    """사업분석·경계추출 결과를 NAS 사업에 저장 (같은 이름 파일은 새것으로 바꿈, 예전 것은 NAS 휴지통)"""
    from . import forest_server as fs
    files, summary, source = biz_collect(req)
    try:
        saved = [_fs(fs.upload_path, req.pid, p, kind, source, True) for p, kind in files]
    finally:
        for p, _ in files:  # 이 저장을 위해 잠깐 만든 파일은 지움
            if (HOME / "사업저장") in p.parents:
                shutil.rmtree(p.parent, ignore_errors=True)
    for _ in range(3):  # 다른 PC 가 그 사이 고쳤으면 새로 읽어 다시
        cur = _fs(fs.get, req.pid)
        links = dict(cur.get("links") or {}, **summary)
        try:
            proj = fs.update(req.pid, {"rev": cur["rev"], "links": links})
            break
        except fs.ServerError as e:
            if e.status != 409:
                raise HTTPException(e.status if 400 <= e.status < 600 else 502, str(e))
    else:
        raise HTTPException(409, "다른 PC 에서 계속 고치고 있어 요약을 저장하지 못했습니다. 파일은 저장됐습니다.")
    return {"files": [{"name": f["name"], "kind": f["kind"]} for f in saved], "project": proj}


# ---------- 설정 (브이월드 키는 이 PC 사용자 폴더에만 저장) ----------
class Settings(BaseModel):
    vworld_key: str = ""
    vworld_domain: str = ""
    koneps_key: str = ""
    koneps_award_key: str = ""
    google_key: str = ""


@app.get("/api/ping")
def ping():
    return {"ok": True}


@app.get("/api/settings")
def get_settings():
    from .vworld import load_key
    key, domain = load_key()
    from .koneps import has_own_award_key, load_award_key
    from .koneps import load_key as kk
    from .tiles import load_google_key as gk
    k2 = kk()
    return {"has_key": bool(key), "key_tail": key[-4:] if key else "", "domain": domain,
            "has_koneps": bool(k2), "koneps_tail": k2[-4:] if k2 else "",
            "has_koneps_award": has_own_award_key(), "koneps_award_tail": (load_award_key() or "")[-4:] if has_own_award_key() else "",
            "has_google": bool(gk()), "google_tail": (gk() or "")[-4:]}


@app.post("/api/settings")
def save_settings(s: Settings):
    if s.koneps_key.strip():
        from .koneps import save_key
        save_key(s.koneps_key)
    if s.koneps_award_key.strip():
        from .koneps import save_award_key
        save_award_key(s.koneps_award_key)
    if s.google_key.strip():
        from .tiles import save_google_key
        save_google_key(s.google_key)
    if not s.vworld_key.strip():  # 브이월드 키를 비워 보내면 기존 키 유지
        return get_settings()
    KEYFILE.parent.mkdir(parents=True, exist_ok=True)
    KEYFILE.write_text(f"{s.vworld_key.strip()}\n{s.vworld_domain.strip()}\n", encoding="utf-8")
    try:
        os.chmod(KEYFILE, 0o600)
    except OSError:
        pass
    return get_settings()


@app.post("/api/settings/test")
def test_settings():
    from .tiles import TileError, google_test, load_google_key
    from .vworld import VWorldError, self_test
    msgs, ok = [], True
    try:
        msgs.append(self_test(127.0, 37.5))
    except VWorldError as e:
        msgs.append(str(e)); ok = False
    if load_google_key():
        try:
            msgs.append(google_test())
        except TileError as e:
            msgs.append("구글: " + str(e)); ok = False
    return {"ok": ok, "message": " / ".join(msgs)}


# ---------- 지도 타일 (키는 여기서 붙인다) ----------
def _tile(fn, *a):
    from .tiles import TileError
    try:
        return fn(*a)
    except TileError as e:
        raise HTTPException(e.status if 400 <= e.status < 600 else 502, str(e))


@app.get("/api/basemaps")
def get_basemaps():
    from .tiles import DEFAULT_XYZ, load_basemaps
    return {"items": load_basemaps(), "defaults": DEFAULT_XYZ}


class BasemapsReq(BaseModel):
    items: list[dict]


@app.post("/api/basemaps")
def set_basemaps(req: BasemapsReq):
    from .tiles import save_basemaps
    try:
        return {"items": save_basemaps(req.items)}
    except ValueError as e:
        raise HTTPException(400, str(e))


def _saved_tile(path, ctype):
    """PC 에 보관된 바탕지도·지적도 그림은 줄 서지 않고 바로 (받는 중인 칸 뒤에서 기다리지 않게)"""
    from .tiles import saved
    got = saved(path)
    return Response(got, media_type=ctype, headers={"Cache-Control": "max-age=604800"}) if got else None


def _saved_vworld(layer: str, z: int, y: int, x: int):
    from .tiles import VW_LAYERS, vworld_path
    if layer not in VW_LAYERS:
        return None
    return _saved_tile(vworld_path(layer, z, y, x), "image/" + VW_LAYERS[layer])


def _saved_cadastral(z: int, x: int, y: int, labels: int = 0):
    from .tiles import cadastral_path
    return _saved_tile(cadastral_path(z, x, y, bool(labels)), "image/png")


@app.get("/api/tiles/vworld/{layer}/{z}/{y}/{x}")
@_own_threads("tiles", fast=lambda layer, z, y, x: _saved_vworld(layer, z, y, x))
def tile_vworld(layer: str, z: int, y: int, x: int):
    from .tiles import vworld_tile
    data, ctype = _tile(vworld_tile, layer, z, y, x)
    return Response(data, media_type=ctype, headers={"Cache-Control": "max-age=604800"})


def _saved_jibun(x: int, y: int):
    from .jibun_labels import saved
    got = saved(x, y)
    return Response(got, media_type="application/json", headers={"Cache-Control": "max-age=86400"}) if got else None


@app.get("/api/parcel/jibun/{x}/{y}")
@_own_threads("jibun", fast=_saved_jibun)
def parcel_jibun(x: int, y: int):
    """지도의 지번 글자: 16단계 칸 하나에 든 필지마다 글자 놓을 점 하나 (jibun_labels)"""
    from .jibun_labels import fetch
    from .vworld import VWorldError
    try:
        return Response(fetch(x, y), media_type="application/json", headers={"Cache-Control": "max-age=86400"})
    except VWorldError as e:
        raise HTTPException(502, str(e))


@app.get("/api/tiles/cadastral/{z}/{x}/{y}")
@_own_threads("tiles", fast=lambda z, x, y, labels=0: _saved_cadastral(z, x, y, labels))
def tile_cadastral(z: int, x: int, y: int, labels: int = 0):
    from .tiles import cadastral_tile
    data, ctype = _tile(cadastral_tile, z, x, y, bool(labels))
    return Response(data, media_type=ctype, headers={"Cache-Control": "max-age=604800"})


@app.get("/api/tiles/google/{z}/{x}/{y}")
@_own_threads("tiles")
def tile_google(z: int, x: int, y: int):
    from .tiles import google_tile
    data, ctype, cc = _tile(google_tile, z, x, y)
    return Response(data, media_type=ctype, headers={"Cache-Control": cc})


@app.get("/api/tiles/google-attribution")
def tile_google_attr(z: int, north: float, south: float, east: float, west: float):
    from .tiles import google_attribution
    return {"copyright": _tile(google_attribution, z, north, south, east, west)}


# 화면 파일은 새 버전을 깔면 바로 바뀌어야 한다.
# 프로그램 창(WebView2)이 예전 app.js 를 보관해 두고 쓰지 않도록, 파일 주소에 버전을 붙이고 보관하지 말라고 알린다.
def _index_html() -> Response:
    from . import __version__
    html = (Path(WEB) / "index.html").read_text(encoding="utf-8")
    html = re.sub(r'((?:src|href)="(?!https?:)[^"?]+\.(?:js|css))"', lambda m: f'{m.group(1)}?v={__version__}"', html)
    return Response(html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})


@app.get("/", include_in_schema=False)
def index_page():
    return _index_html()


@app.get("/index.html", include_in_schema=False)
def index_page2():
    return _index_html()


class _NoStaleWeb:
    """화면 파일(api 아닌 주소)에 '보관하지 말 것'을 붙인다.
    예전 @app.middleware("http") 방식은 모든 요청(지도 타일 수백 장 포함)을 한 번 더 감싸 느렸다 → 순수 ASGI 로."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)

        async def send2(msg):
            if msg["type"] == "http.response.start":
                hs = list(msg.get("headers", []))
                if not any(k.lower() == b"cache-control" for k, _ in hs):
                    hs.append((b"cache-control", b"no-cache"))
                msg = {**msg, "headers": hs}
            await send(msg)
        return await self.app(scope, receive, send2)


# 이 프로그램 화면에서 온 요청만 받음 — 다른 웹사이트가 몰래 부르거나(Origin),
# 자기 주소를 127.0.0.1 로 바꿔 응답을 읽는 것(DNS 리바인딩, Host)을 막는다
_OK_HOSTS = re.compile(r"^(127\.0\.0\.1|localhost|t[1-4]\.localhost|testserver)(:\d+)?$", re.I)
_OK_ORIGIN = re.compile(r"^https?://(127\.0\.0\.1|localhost|t[1-4]\.localhost)(:\d+)?$", re.I)


class _OnlyThisApp:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            hs = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
            origin = hs.get("origin")
            if not _OK_HOSTS.match(hs.get("host", "")) or (origin is not None and not _OK_ORIGIN.match(origin)):
                if scope["type"] != "http":
                    return
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
                await send({"type": "http.response.body", "body": "이 프로그램 화면에서만 쓸 수 있습니다".encode()})
                return
        return await self.app(scope, receive, send)


app.add_middleware(_NoStaleWeb)
app.add_middleware(_OnlyThisApp)
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")


def main(port: int = 8765, open_browser: bool = True) -> None:
    import uvicorn
    url = f"http://127.0.0.1:{port}"
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"산림사업 통합 프로그램 실행 중: {url}  (끝내려면 이 창을 닫으세요)")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main(int(os.environ.get("FOREST_PORT", 8765)), os.environ.get("FOREST_NO_BROWSER") != "1")
