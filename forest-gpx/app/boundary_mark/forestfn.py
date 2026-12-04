"""산림기능구분도(브이월드 공간정보 다운로드 TB_FGDI_CNMP, SHP)를 PC 에 넣어 두고 필지별 산림기능을 찾는다.

- 넣기: zip(또는 shp) → ~/.boundary_mark/forestfn.sqlite (도형 WKB + R-tree 색인). 처음 한 번, 전국이면 몇 분.
- 찾기: 필지 경계(경위도)를 파일 좌표계로 바꿔 색인으로 근처 구역만 꺼내 겹친 면적 비율을 낸다 (필지당 수 ms).
- 갱신 확인: 브이월드 데이터 페이지의 날짜를 읽어 넣어 둔 파일 날짜와 비교 (PC 에서만 접속됨).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path

DB = Path.home() / ".boundary_mark" / "forestfn.sqlite"
PAGE = "https://www.vworld.kr/dtmk/dtmk_ntads_s002.do?dsId=30131"
NAMES = ("목재생산림", "수원함양림", "산지재해방지림", "자연환경보전림", "산림휴양림", "생활환경보전림")
ALIAS = {"산림재해방지": "산지재해방지림", "산림재해방지림": "산지재해방지림", "산지재해방지": "산지재해방지림"}
SIMPLIFY_M = 1.0  # 넣을 때 경계를 1m 안쪽으로 단순화 (전국 1.6GB → 0.45GB, 1:25,000 도면이라 차이 없음)
MAIN_HINT = re.compile(r"주기능|MAIN|FRFNC|FNC|기능", re.I)  # 실제 파일: MAIN_FNCTN / SUB_FNCTN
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
        score = sum(1 for v in vals if _is_fn(v))
        if score:
            hits.append((i, name, score))
    if not hits:  # 기능 이름이 코드로만 있으면 이름으로 고른다
        hits = [(i, n, 1) for i, n in enumerate(fields) if MAIN_HINT.search(n)]
    if not hits:
        return None, None
    sub = next((i for i, n, _ in hits if SUB_HINT.search(n)), None)
    main = next((i for i, n, _ in hits if i != sub and re.search(r"주기능|MAIN", n, re.I)), None)
    if main is None:
        main = next((i for i, n, _ in hits if i != sub and not SUB_HINT.search(n)), None)
    if main is None:
        main = max(hits, key=lambda h: h[2])[0]
        sub = None if sub == main else sub
    if sub is None:
        sub = next((i for i, _n, _ in hits if i != main), None)
    return main, sub


def norm_fn(v) -> str:
    """기능 이름을 산림청 6대 기능 이름으로 ('목재생산' → '목재생산림', 옛 이름 '산림재해방지' → '산지재해방지림')."""
    v = str(v or "").strip()
    if not v or v in ("0", "None"):
        return ""
    v = ALIAS.get(v, v)
    return v if v.endswith("림") else v + "림"


def _is_fn(v: str) -> bool:
    v = str(v or "").strip()
    return bool(v) and (norm_fn(v) in NAMES or bool(re.search(r"[가-힣]+림$", v)))


def _xml_date(xml: bytes | None) -> str | None:
    """ArcGIS 메타데이터(.shp.xml)의 수정일 (ModDate → SyncDate → CreaDate)."""
    if not xml:
        return None
    t = xml.decode("utf-8", "replace")
    for tag in ("ModDate", "SyncDate", "CreaDate"):
        m = re.search(rf"<{tag}>\s*(\d{{4}})(\d{{2}})(\d{{2}})", t)
        if m:
            try:
                return dt.date(*map(int, m.groups())).isoformat()
            except ValueError:
                pass
    return None


UNZIP_SHARE = 0.2  # 진행 막대에서 압축 풀기가 차지하는 몫


def _copy(fi, fo, done: list, total: int, progress):
    while True:
        b = fi.read(8 << 20)
        if not b:
            return
        fo.write(b)
        done[0] += len(b)
        if progress:
            progress(min(done[0] / max(total, 1), 1.0) * UNZIP_SHARE, "압축 푸는 중")


def _open_sets(src: Path, work: Path, progress=None):
    """[(이름, shp 경로, shx 경로|None, dbf 경로, prj 글, cpg 글, 파일 날짜)].

    zip 은 work 폴더에 풀어서 읽는다 (전국 파일은 shp 만 1.7GB 라 메모리에 올리면 안 된다). zip 안의 zip 도 연다.
    """
    sets = []

    def txt(p: Path | None, enc="latin-1"):
        return p.read_text(encoding=enc).strip() if p and p.exists() else None

    def add(stem: Path, label: str, when: str):
        def f(ext):
            for c in (stem.with_name(stem.name + ext), stem.with_name(stem.name + ext.upper())):
                if c.exists():
                    return c
            return None
        xml = f(".shp.xml")
        sets.append((label, f(".shp"), f(".shx"), f(".dbf"), txt(f(".prj")), txt(f(".cpg")),
                     _xml_date(xml.read_bytes() if xml else None) or when))

    done = [0]

    def from_zip(zpath: Path, label: str, depth=0):
        with zipfile.ZipFile(zpath) as zf:
            infos = zf.infolist()
            total = sum(i.file_size for i in infos) if depth == 0 else 0
            low = {i.filename.lower() for i in infos}
            stems = [i.filename[:-4] for i in infos if i.filename.lower().endswith(".shp") and (i.filename[:-4] + ".dbf").lower() in low]
            want = tuple(e for e in (".shp", ".shx", ".dbf", ".prj", ".cpg", ".shp.xml"))
            out = work / f"z{len(list(work.iterdir()))}"
            out.mkdir()
            for i in infos:
                n = i.filename.lower()
                if any(n.endswith(e) for e in want) and any(n.startswith(st.lower() + ".") for st in stems):
                    name = Path(i.filename).name  # 폴더 구조는 버린다 (경로 넘어가기 방지)
                    with zf.open(i) as fi, open(out / name, "wb") as fo:
                        _copy(fi, fo, done, total, progress if depth == 0 else None)
            for st in stems:
                when = dt.datetime(*zf.getinfo(st + ".shp").date_time).date().isoformat() if (st + ".shp") in zf.namelist() else ""
                add(out / Path(st).name, f"{label}/{Path(st).name}", when)
            if depth < 2:
                for i in infos:
                    if i.filename.lower().endswith(".zip"):
                        inner = out / f"inner{len(list(out.iterdir()))}.zip"
                        with zf.open(i) as fi, open(inner, "wb") as fo:
                            shutil.copyfileobj(fi, fo, 8 << 20)
                        from_zip(inner, i.filename, depth + 1)
                        inner.unlink()

    if src.suffix.lower() == ".zip":
        from_zip(src, src.name)
    elif src.suffix.lower() == ".shp":
        add(src.with_suffix(""), src.name, dt.date.fromtimestamp(src.stat().st_mtime).isoformat())
    sets = [x for x in sets if x[1] and x[3]]
    if not sets:
        raise ForestFnError("zip 안에 SHP(.shp·.dbf) 파일이 없습니다. 브이월드에서 받은 산림기능구분도 zip 을 넣어 주세요.")
    return sets


def import_file(src: str | Path, progress=None, db: Path | None = None, name: str | None = None) -> dict:
    """산림기능구분도 SHP/zip → sqlite. 끝나면 status() 와 같은 dict."""
    src = Path(src)
    db = Path(db or _db_path())
    db.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="forestfn_", dir=db.parent))
    try:
        if progress:
            progress(0.0, "압축 푸는 중")
        sets = _open_sets(src, work, progress)
        inner = (lambda f, m="넣는 중": progress(UNZIP_SHARE + f * (1 - UNZIP_SHARE) if f < 1 else 1.0, m)) if progress else None
        return _build(sets, db, name or src.name, inner)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _build(sets, db: Path, source: str, progress=None) -> dict:
    import shapefile
    from shapely.geometry import shape

    tmp = db.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    con = _conn(tmp)
    con.executescript("""
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE feat (id INTEGER PRIMARY KEY, main TEXT, sub TEXT, wkb BLOB);
        CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
    """)
    readers = []
    handles = []  # pyshp 는 넘겨받은 파일을 닫지 않는다 → 직접 닫아야 윈도우에서 푼 파일이 지워진다

    def op(path):
        if not path:
            return None
        h = open(path, "rb")
        handles.append(h)
        return h
    total = 0
    try:
        for fname, shp, shx, dbf, prj, cpg, when in sets:
            r = shapefile.Reader(shp=op(shp), shx=op(shx), dbf=op(dbf), encoding="latin-1", encodingErrors="replace")
            readers.append((fname, r, prj, cpg, when))
            total += len(r)
        done = n = 0
        epsg = None
        fields_used, dates = [], []
        for fname, r, prj, cpg, when in readers:
            e = _epsg_from_prj(prj)
            if epsg is None:
                epsg = e
            elif e != epsg:
                raise ForestFnError(f"파일마다 좌표계가 다릅니다 ({epsg}, {e}).")
            fields = [f[0] for f in r.fields[1:]]
            fix = lambda v: _decode(v.encode("latin-1"), cpg).strip() if isinstance(v, str) else v  # noqa: E731
            sample = [[fix(v) for v in rec] for rec in r.iterRecords(start=0, stop=min(len(r), 500))]
            mi, si = _pick_fields(fields, sample)
            if mi is None:
                raise ForestFnError("주기능 칸을 찾지 못했습니다. 칸 이름: " + ", ".join(fields))
            fields_used.append({"file": fname, "main": fields[mi], "sub": fields[si] if si is not None else ""})
            if when:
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
                    if SIMPLIFY_M and epsg != 4326:
                        g = g.simplify(SIMPLIFY_M)
                except Exception:
                    continue
                if g.is_empty:
                    continue
                rec = sr.record
                n += 1
                batch_f.append((n, norm_fn(fix(rec[mi])), norm_fn(fix(rec[si])) if si is not None else "", g.wkb))
                x0, y0, x1, y1 = g.bounds
                batch_i.append((n, x0, x1, y0, y1))
                if len(batch_f) >= 2000:
                    con.executemany("INSERT INTO feat VALUES (?,?,?,?)", batch_f)
                    con.executemany("INSERT INTO idx VALUES (?,?,?,?,?)", batch_i)
                    batch_f, batch_i = [], []
                    if progress:
                        progress(done / max(total, 1), "넣는 중")
            con.executemany("INSERT INTO feat VALUES (?,?,?,?)", batch_f)
            con.executemany("INSERT INTO idx VALUES (?,?,?,?,?)", batch_i)
        if not n:
            raise ForestFnError("도형이 없습니다.")
        meta = {"epsg": str(epsg), "count": str(n), "source": source, "file_date": max(dates) if dates else "",
                "imported_at": dt.datetime.now().isoformat(timespec="seconds"), "fields": json.dumps(fields_used, ensure_ascii=False)}
        con.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
        con.commit()
    except BaseException:
        con.close()
        for h in handles:
            h.close()
        tmp.unlink(missing_ok=True)
        raise
    con.close()
    for h in handles:
        h.close()
    _reset_cache()
    os.replace(tmp, db)
    try:  # 필지 상세 캐시에 예전 결과가 남지 않게
        from . import parcelinfo
        with parcelinfo._lock:
            parcelinfo._cache.clear()
    except Exception:
        pass
    if progress:
        progress(1.0, "완료")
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


NODATA_M = 1000  # 필지 둘레 이 거리 안에 구분도 도형이 하나도 없으면 '자료 없는 지역'(접경지역 등 공개에서 빠진 곳)


def lookup(geometry: dict | None) -> list[dict] | None:
    """필지 경계(경위도 GeoJSON) → [{main, sub, pct}] (겹친 면적 큰 순). 자료가 없으면 None."""
    return lookup_ex(geometry)[0]


def lookup_ex(geometry: dict | None) -> tuple[list[dict] | None, bool]:
    """(lookup 결과, 자료 없는 지역인지). 겹치는 도형이 없고 둘레 NODATA_M 안에도 없으면 True."""
    if not geometry:
        return None, False
    con, meta = _get_con()
    if con is None:
        return None, False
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
    if not area:
        d = NODATA_M
        with _lock:
            near = con.execute("SELECT 1 FROM idx WHERE minx <= ? AND maxx >= ? AND miny <= ? AND maxy >= ? LIMIT 1",
                               (x1 + d, x0 - d, y1 + d, y0 - d)).fetchone()
        return [], near is None
    tot = g.area or 1
    out = [{"main": m, "sub": s, "pct": round(a / tot * 100)} for (m, s), a in sorted(area.items(), key=lambda kv: -kv[1])]
    return [o for o in out if o["pct"] >= 1] or out[:1], False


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
            import_file(src, progress=lambda f, msg="넣는 중": STATE.update(progress=round(f, 3), message=msg), name=name)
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
