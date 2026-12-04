"""산림기능구분도(브이월드 공간정보 다운로드 TB_FGDI_CNMP, SHP)를 PC 에 넣어 두고 필지별 산림기능을 찾는다.

- 넣기: zip(또는 shp) → ~/.boundary_mark/forestfn.sqlite (도형 WKB + R-tree 색인). 처음 한 번, 전국이면 몇 분.
- 찾기: 필지 경계(경위도)를 파일 좌표계로 바꿔 색인으로 근처 구역만 꺼내 겹친 면적 비율을 낸다 (필지당 수 ms).
- 갱신 확인: 브이월드 데이터 페이지의 날짜를 읽어 넣어 둔 파일 날짜와 비교 (PC 에서만 접속됨).
"""
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import sqlite3
import threading
import urllib.request
import zipfile
from pathlib import Path

DB = Path.home() / ".boundary_mark" / "forestfn.sqlite"
PAGE = "https://www.vworld.kr/dtmk/dtmk_ntads_s002.do?dsId=30131"
NAMES = ("목재생산림", "수원함양림", "산지재해방지림", "자연환경보전림", "산림휴양림", "생활환경보전림")
MAIN_HINT = re.compile(r"주기능|MAIN|FRFNC|FNC|기능", re.I)
SUB_HINT = re.compile(r"부기능|SUB", re.I)
STATE = {"building": False, "progress": 0.0, "message": "", "error": ""}
_lock = threading.Lock()


class ForestFnError(RuntimeError):
    pass


def _db_path() -> Path:
    return Path(os.environ.get("FORESTFN_DB", DB))


def _conn(path: Path | None = None) -> sqlite3.Connection:
    return sqlite3.connect(str(path or _db_path()), check_same_thread=False)


# ---------- 넣기 ----------
def _decode(raw: bytes, cpg: str | None) -> str:
    for enc in ([cpg] if cpg else []) + ["cp949", "utf-8"]:
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("cp949", "replace")


def _epsg_from_prj(prj: str | None) -> int:
    if not prj:
        return 5186  # 브이월드 산림기능구분도 기본 (GRS80 TM 중부)
    try:
        from pyproj import CRS
        e = CRS.from_wkt(prj).to_epsg(min_confidence=60)
        if e:
            return int(e)
    except Exception:
        pass
    p = prj.lower()
    if "central" in p or "중부" in prj:
        return 5186
    if "west" in p:
        return 5185
    if "east_sea" in p or "eastsea" in p:
        return 5188
    if "east" in p:
        return 5187
    if "utm-k" in p or "utmk" in p or "unified" in p:
        return 5179
    return 5186


def _pick_fields(fields: list[str], sample: list[list]) -> tuple[int | None, int | None]:
    """주기능·부기능 칸 번호. 값에 기능 이름(…림)이 들어 있는 칸, 이름(주/부)로 순서를 정한다."""
    hits = []
    for i, name in enumerate(fields):
        vals = [str(r[i]) for r in sample if i < len(r) and r[i] not in (None, "")]
        score = sum(1 for v in vals if any(n in v for n in NAMES) or re.search(r"[가-힣]+림$", v.strip()))
        if score:
            hits.append((i, name, score))
    if not hits:  # 기능 이름이 코드로만 있으면 이름으로 고른다
        hits = [(i, n, 1) for i, n in enumerate(fields) if MAIN_HINT.search(n)]
    if not hits:
        return None, None
    sub = next((i for i, n, _ in hits if SUB_HINT.search(n)), None)
    main = next((i for i, n, _ in hits if i != sub and not SUB_HINT.search(n)), None)
    if main is None:
        main = max(hits, key=lambda h: h[2])[0]
        sub = None if sub == main else sub
    if sub is None:
        sub = next((i for i, _n, _ in hits if i != main), None)
    return main, sub


def _shp_sets(zf: zipfile.ZipFile) -> list[str]:
    names = zf.namelist()
    low = {n.lower(): n for n in names}
    out = []
    for n in names:
        if n.lower().endswith(".shp"):
            stem = n[:-4]
            if (stem + ".dbf").lower() in low:
                out.append(stem)
    return out


def _open_sets(src: Path):
    """[(이름, shp, shx, dbf, prj 글, cpg 글, 파일 날짜)] — zip 안의 zip 도 연다 (시·도별 묶음)."""
    sets = []

    def from_zip(zf: zipfile.ZipFile, label: str):
        low = {n.lower(): n for n in zf.namelist()}
        for stem in _shp_sets(zf):
            def rd(ext):
                n = low.get((stem + ext).lower())
                return zf.read(n) if n else None
            info = zf.getinfo(low[(stem + ".shp").lower()])
            when = dt.datetime(*info.date_time).date().isoformat()
            prj, cpg = rd(".prj"), rd(".cpg")
            sets.append((f"{label}/{stem}", io.BytesIO(rd(".shp")), io.BytesIO(rd(".shx")) if rd(".shx") else None,
                         io.BytesIO(rd(".dbf")), prj.decode("latin-1") if prj else None,
                         cpg.decode("latin-1").strip() if cpg else None, when))
        for n in zf.namelist():
            if n.lower().endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(zf.read(n))) as inner:
                    from_zip(inner, n)

    if src.suffix.lower() == ".zip":
        with zipfile.ZipFile(src) as zf:
            from_zip(zf, src.name)
    elif src.suffix.lower() == ".shp":
        stem = src.with_suffix("")

        def rd(ext):
            p = stem.with_suffix(ext)
            return p.read_bytes() if p.exists() else None
        prj, cpg = rd(".prj"), rd(".cpg")
        when = dt.date.fromtimestamp(src.stat().st_mtime).isoformat()
        sets.append((src.name, io.BytesIO(rd(".shp")), io.BytesIO(rd(".shx")) if rd(".shx") else None, io.BytesIO(rd(".dbf")),
                     prj.decode("latin-1") if prj else None, cpg.decode("latin-1").strip() if cpg else None, when))
    if not sets:
        raise ForestFnError("zip 안에 SHP(.shp·.dbf) 파일이 없습니다. 브이월드에서 받은 산림기능구분도 zip 을 넣어 주세요.")
    return sets


def import_file(src: str | Path, progress=None, db: Path | None = None, name: str | None = None) -> dict:
    """산림기능구분도 SHP/zip → sqlite. 끝나면 status() 와 같은 dict."""
    import shapefile
    from shapely.geometry import shape

    src = Path(src)
    db = Path(db or _db_path())
    sets = _open_sets(src)
    db.parent.mkdir(parents=True, exist_ok=True)
    tmp = db.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    con = _conn(tmp)
    con.executescript("""
        CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE feat (id INTEGER PRIMARY KEY, main TEXT, sub TEXT, wkb BLOB);
        CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
    """)
    total = 0
    readers = []
    for fname, shp, shx, dbf, prj, cpg, when in sets:
        r = shapefile.Reader(shp=shp, shx=shx, dbf=dbf, encoding="latin-1", encodingErrors="replace")
        readers.append((fname, r, prj, cpg, when))
        total += len(r)
    done = n = 0
    epsg = None
    fields_used = []
    dates = []
    for fname, r, prj, cpg, when in readers:
        e = _epsg_from_prj(prj)
        if epsg is None:
            epsg = e
        elif e != epsg:
            raise ForestFnError(f"파일마다 좌표계가 다릅니다 ({epsg}, {e}).")
        fields = [f[0] for f in r.fields[1:]]
        fix = lambda v: _decode(v.encode("latin-1"), cpg).strip() if isinstance(v, str) else v  # noqa: E731
        sample = [[fix(v) for v in rec] for rec in r.iterRecords(start=0, stop=min(len(r), 300))]
        mi, si = _pick_fields(fields, sample)
        if mi is None:
            raise ForestFnError("주기능 칸을 찾지 못했습니다. 칸 이름: " + ", ".join(fields))
        fields_used.append({"file": fname, "main": fields[mi], "sub": fields[si] if si is not None else ""})
        dates.append(when)
        batch_f, batch_i = [], []
        for sr in r.iterShapeRecords():
            done += 1
            if sr.shape.shapeType == 0 or not sr.shape.points:
                continue
            try:
                g = shape(sr.shape.__geo_interface__)
                if not g.is_valid:
                    g = g.buffer(0)
            except Exception:
                continue
            if g.is_empty:
                continue
            rec = sr.record
            n += 1
            main = fix(rec[mi])
            sub = fix(rec[si]) if si is not None else ""
            batch_f.append((n, str(main or ""), str(sub or ""), g.wkb))
            x0, y0, x1, y1 = g.bounds
            batch_i.append((n, x0, x1, y0, y1))
            if len(batch_f) >= 2000:
                con.executemany("INSERT INTO feat VALUES (?,?,?,?)", batch_f)
                con.executemany("INSERT INTO idx VALUES (?,?,?,?,?)", batch_i)
                batch_f, batch_i = [], []
                if progress:
                    progress(done / max(total, 1))
        con.executemany("INSERT INTO feat VALUES (?,?,?,?)", batch_f)
        con.executemany("INSERT INTO idx VALUES (?,?,?,?,?)", batch_i)
    if not n:
        raise ForestFnError("도형이 없습니다.")
    meta = {"epsg": str(epsg), "count": str(n), "source": name or src.name, "file_date": max(dates),
            "imported_at": dt.datetime.now().isoformat(timespec="seconds"), "fields": json.dumps(fields_used, ensure_ascii=False)}
    con.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
    con.commit()
    con.close()
    os.replace(tmp, db)
    _reset_cache()
    try:  # 필지 상세 캐시에 예전 결과가 남지 않게
        from . import parcelinfo
        with parcelinfo._lock:
            parcelinfo._cache.clear()
    except Exception:
        pass
    if progress:
        progress(1.0)
    return status(db)


# ---------- 찾기 ----------
_cache: dict = {}


def _reset_cache():
    with _lock:
        c = _cache.pop("con", None)
        _cache.clear()
    if c:
        c.close()


def _meta(con) -> dict:
    return dict(con.execute("SELECT k, v FROM meta").fetchall())


def _get_con():
    with _lock:
        if "con" not in _cache:
            p = _db_path()
            if not p.exists():
                return None, None
            con = _conn(p)
            _cache["con"], _cache["meta"] = con, _meta(con)
        return _cache["con"], _cache["meta"]


def lookup(geometry: dict | None) -> list[dict] | None:
    """필지 경계(경위도 GeoJSON) → [{main, sub, pct}] (겹친 면적 큰 순). 자료가 없으면 None."""
    if not geometry:
        return None
    con, meta = _get_con()
    if con is None:
        return None
    from shapely import wkb
    from shapely.geometry import shape
    from shapely.ops import transform

    from .crs import transformer
    t = transformer(4326, int(meta["epsg"]))
    g = transform(lambda x, y, z=None: t.transform(x, y), shape(geometry))
    if not g.is_valid:
        g = g.buffer(0)
    x0, y0, x1, y1 = g.bounds
    with _lock:
        rows = con.execute("SELECT f.main, f.sub, f.wkb FROM idx JOIN feat f ON f.id = idx.id "
                           "WHERE idx.minx <= ? AND idx.maxx >= ? AND idx.miny <= ? AND idx.maxy >= ?",
                           (x1, x0, y1, y0)).fetchall()
    area = {}
    for main, sub, blob in rows:
        z = wkb.loads(blob)
        a = z.intersection(g).area if z.intersects(g) else 0
        if a > 0:
            area[(main, sub)] = area.get((main, sub), 0) + a
    tot = g.area or 1
    out = [{"main": m, "sub": s, "pct": round(a / tot * 100)} for (m, s), a in sorted(area.items(), key=lambda kv: -kv[1])]
    return [o for o in out if o["pct"] >= 1] or out[:1]


def status(db: Path | None = None) -> dict:
    p = Path(db or _db_path())
    st = {"ready": False, "building": STATE["building"], "progress": STATE["progress"], "message": STATE["message"],
          "error": STATE["error"], "page": PAGE}
    if p.exists():
        try:
            con = _conn(p)
            m = _meta(con)
            con.close()
            st.update(ready=True, count=int(m.get("count", 0)), source=m.get("source", ""), file_date=m.get("file_date", ""),
                      imported_at=m.get("imported_at", ""), epsg=int(m.get("epsg", 0)),
                      fields=json.loads(m.get("fields", "[]")))
        except sqlite3.Error as e:
            st["error"] = f"저장된 자료를 읽지 못했습니다: {e}"
    return st


def start_import(src: Path, name: str | None = None) -> None:
    """백그라운드로 넣기 (화면은 status() 로 진행률을 본다)."""
    if STATE["building"]:
        raise ForestFnError("이미 넣는 중입니다.")
    STATE.update(building=True, progress=0.0, message="읽는 중", error="")

    def run():
        try:
            import_file(src, progress=lambda f: STATE.update(progress=round(f, 3), message="넣는 중"), name=name)
            STATE.update(message="완료")
        except Exception as e:  # 화면에 이유를 보여 준다
            STATE.update(error=str(e) or e.__class__.__name__, message="")
        finally:
            STATE["building"] = False
            try:
                src.unlink()
            except OSError:
                pass
    threading.Thread(target=run, daemon=True).start()


# ---------- 갱신 확인 ----------
DATE_RE = re.compile(r"(20\d\d)[.\-/년]\s*(\d{1,2})[.\-/월]\s*(\d{1,2})")
LABEL_RE = re.compile(r"(수정일|갱신일|기준일|등록일|데이터\s*기준|최종\s*수정|업데이트)")


def page_dates(html: str) -> list[str]:
    """데이터 페이지에서 날짜 라벨(수정일·기준일 등) 근처의 날짜들 (YYYY-MM-DD)."""
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    out = []
    for m in LABEL_RE.finditer(text):
        for d in DATE_RE.finditer(text[m.end(): m.end() + 80]):
            y, mo, da = map(int, d.groups())
            try:
                out.append(dt.date(y, mo, da).isoformat())
            except ValueError:
                pass
            break
    return out


def check_update(fetch=None) -> dict:
    """브이월드 페이지의 가장 늦은 날짜와 넣어 둔 파일 날짜를 비교."""
    st = status()
    if fetch is None:
        def fetch(url):
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 forest-suite"})
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.read().decode("utf-8", "replace")
    try:
        dates = page_dates(fetch(PAGE))
    except Exception as e:
        return {"ok": False, "error": f"브이월드 페이지를 열지 못했습니다: {e}", "page": PAGE}
    if not dates:
        return {"ok": False, "error": "브이월드 페이지에서 날짜를 찾지 못했습니다.", "page": PAGE}
    latest = max(dates)
    mine = st.get("file_date") or ""
    return {"ok": True, "latest": latest, "file_date": mine, "newer": bool(mine) and latest > mine,
            "missing": not st["ready"], "page": PAGE}
