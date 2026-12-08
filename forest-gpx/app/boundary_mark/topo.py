"""수치지형도(국토지리정보원) 등고선·표고점을 PC 에 넣어 두고 쓴다.

- 넣기: 국토정보플랫폼에서 받은 zip (도엽별 SHP zip 묶음, 또는 NGI/NDA) → ~/.산림사업 통합/topo.sqlite
  · SHP: 도엽 zip 안의 N?L_F0010000(등고선: 구분·등고수치), N?P_F0020000(표고점: 수치). N1=1:1,000, N2=1:2,500, N3=1:5,000
  · NGI: 같은 레이어 코드("F0010000", "F0020000"), 속성은 .nda
  · 같은 도엽을 다시 넣으면 바꿔 넣는다. 여러 지역 zip 을 계속 더 넣을 수 있다.
- 좌표는 모두 UTM-K(EPSG:5179)로 바꿔 저장 (도엽마다 좌표계가 달라도 한 곳에서 찾게).
- 찾기: 범위 안에서 큰 축척(1:1,000 → 1:2,500 → 1:5,000) 도엽부터 쓰고, 남는 곳을 알려 준다 (그곳은 추정 등고선).
"""
from __future__ import annotations

import datetime as dt
import io
import os
import re
import sqlite3
import threading
import zipfile
from pathlib import Path

from .forestfn import _decode, _epsg_from_prj
from .paths import CONF

DB = CONF / "topo.sqlite"
STORE = 5179
PREFIX_SCALE = {"N1": 1000, "N2": 2500, "N3": 5000}
STATE = {"building": False, "progress": 0.0, "message": "", "error": "", "added": 0}
_lock = threading.Lock()


class TopoError(RuntimeError):
    pass


def _db_path() -> Path:
    return Path(os.environ.get("TOPO_DB", DB))


SCHEMA = """
CREATE TABLE IF NOT EXISTS sheet (id INTEGER PRIMARY KEY, scale INT, sheet TEXT, file_date TEXT, source TEXT,
    n_line INT, n_pt INT, cover BLOB, minx REAL, miny REAL, maxx REAL, maxy REAL, UNIQUE(scale, sheet));
CREATE TABLE IF NOT EXISTS line (id INTEGER PRIMARY KEY, sheet_id INT, elev REAL, kind TEXT, wkb BLOB);
CREATE VIRTUAL TABLE IF NOT EXISTS line_idx USING rtree(id, minx, maxx, miny, maxy);
CREATE TABLE IF NOT EXISTS pt (id INTEGER PRIMARY KEY, sheet_id INT, elev REAL, x REAL, y REAL);
CREATE VIRTUAL TABLE IF NOT EXISTS pt_idx USING rtree(id, minx, maxx, miny, maxy);
CREATE INDEX IF NOT EXISTS line_sheet ON line(sheet_id);
CREATE INDEX IF NOT EXISTS pt_sheet ON pt(sheet_id);
"""


def _conn() -> sqlite3.Connection:
    p = _db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p), check_same_thread=False)
    con.executescript(SCHEMA)
    return con


def _zname(info: zipfile.ZipInfo) -> str:
    """zip 안 이름 (한글 이름이 cp949 로 들어 있는 경우 바로잡기)."""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp949")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


# ---------- 도엽 하나 읽기 ----------
class Sheet:
    def __init__(self, sheet: str, scale: int, epsg: int, date: str, source: str):
        self.sheet, self.scale, self.epsg, self.date, self.source = sheet, scale, epsg, date, source
        self.lines: list[tuple[float, str, list]] = []   # (표고, 구분, [(x, y)…]) 원래 좌표
        self.pts: list[tuple[float, float, float]] = []  # (x, y, 표고)
        self.bounds: list[float] | None = None            # 도엽 범위 (원래 좌표)

    def grow(self, b):
        if b and all(v == v for v in b) and b[2] > b[0] and b[3] > b[1]:
            self.bounds = list(b) if self.bounds is None else [min(self.bounds[0], b[0]), min(self.bounds[1], b[1]),
                                                               max(self.bounds[2], b[2]), max(self.bounds[3], b[3])]


def _scale_hint(path: str) -> int | None:
    m = re.search(r"MAP\s*(1000|2500|5000|25000)", path, re.I)
    return int(m.group(1)) if m else None


def read_shp_sheet(files: dict[str, bytes], sheet: str, path: str, date: str) -> Sheet | None:
    """도엽 zip 하나의 파일들 {이름: 바이트} → Sheet (등고선이 없으면 None)."""
    import shapefile
    low = {k.lower(): k for k in files}
    cont = next((k for k in files if re.search(r"^N\d[L]_F0010000\.shp$", Path(k).name, re.I)), None)
    if not cont:
        return None
    stem = cont[:-4]

    def rd(st, ext):
        k = low.get((st + ext).lower())
        return files[k] if k else None
    prefix = Path(cont).name[:2].upper()
    scale = PREFIX_SCALE.get(prefix) or _scale_hint(path) or 5000
    prj = rd(stem, ".prj")
    epsg = _epsg_from_prj(prj.decode("latin-1") if prj else None)
    cpg = (rd(stem, ".cpg") or b"").decode("latin-1").strip() or None
    sh = Sheet(sheet, scale, epsg, date, path)

    def reader(st):
        return shapefile.Reader(shp=io.BytesIO(rd(st, ".shp")), shx=io.BytesIO(rd(st, ".shx")) if rd(st, ".shx") else None,
                                dbf=io.BytesIO(rd(st, ".dbf")), encoding="latin-1", encodingErrors="replace")
    fix = lambda v: _decode(v.encode("latin-1"), cpg).strip() if isinstance(v, str) else v  # noqa: E731
    r = reader(stem)
    names = [fix(f[0]) for f in r.fields[1:]]
    ei = _field(names, ("등고수치", "CONT", "ELEV", "HEIGHT", "수치"))
    ki = _field(names, ("구분", "KIND", "DIVI"))
    if ei is None:
        raise TopoError(f"{sheet}: 등고선 높이 칸을 찾지 못했습니다 ({', '.join(names)})")
    sh.grow(r.bbox)
    for sr in r.iterShapeRecords():
        try:
            elev = float(sr.record[ei])
        except (TypeError, ValueError):
            continue
        pts = sr.shape.points
        parts = list(sr.shape.parts) + [len(pts)]
        for a, b in zip(parts[:-1], parts[1:]):
            if b - a >= 2:
                sh.lines.append((elev, fix(sr.record[ki]) if ki is not None else "", [tuple(p[:2]) for p in pts[a:b]]))
    # 다른 레이어 범위로 도엽 범위를 넓힌다 (등고선이 가장자리에 없을 수 있음)
    for k in files:
        if k.lower().endswith(".shp") and k != cont:
            try:
                sh.grow(shapefile.Reader(shp=io.BytesIO(files[k])).bbox)
            except Exception:
                pass
    spot = next((k[:-4] for k in files if re.search(r"^N\d[P]_F0020000\.shp$", Path(k).name, re.I)), None)
    if spot:
        p = reader(spot)
        pn = [fix(f[0]) for f in p.fields[1:]]
        vi = _field(pn, ("수치", "표고", "ELEV", "HEIGHT"))
        if vi is not None:
            for sr in p.iterShapeRecords():
                try:
                    sh.pts.append((sr.shape.points[0][0], sr.shape.points[0][1], float(sr.record[vi])))
                except (TypeError, ValueError, IndexError):
                    pass
    return sh


def _field(names, hints):
    for h in hints:
        for i, n in enumerate(names):
            if n.upper() == h.upper():
                return i
    for h in hints:
        for i, n in enumerate(names):
            if h.upper() in n.upper():
                return i
    return None


# ---------- NGI ----------
def _ngi_layers(text: str) -> dict[str, str]:
    out = {}
    for m in re.finditer(r"<LAYER_START>(.*?)<LAYER_END>", text, re.S):
        body = m.group(1)
        n = re.search(r'\$LAYER_NAME\s*"([^"]+)"', body)
        if n:
            out[n.group(1)] = body
    return out


def _ngi_bounds(body: str):
    m = re.search(r"BOUND\(([-\d.]+),\s*([-\d.]+),\s*([-\d.]+),\s*([-\d.]+)\)", body)
    return [float(v) for v in m.groups()] if m else None


def _ngi_geoms(body: str) -> dict[int, tuple[str, list]]:
    """{레코드 번호: (종류, 점들)} — LINESTRING·POINT 만."""
    data = body.split("<DATA>", 1)[-1]
    out = {}
    lines = data.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i].strip()
        if ln.startswith("$RECORD"):
            rid = int(ln.split()[1])
            kind = lines[i + 1].strip().upper() if i + 1 < len(lines) else ""
            if kind == "LINESTRING":
                n = int(lines[i + 2])
                pts = [tuple(map(float, lines[i + 3 + k].split()[:2])) for k in range(n)]
                out[rid] = ("L", pts)
                i += 3 + n
                continue
            if kind == "POINT":
                out[rid] = ("P", [tuple(map(float, lines[i + 2].split()[:2]))])
                i += 3
                continue
        i += 1
    return out


def _nda_records(body: str) -> tuple[list[str], dict[int, list[str]]]:
    names = re.findall(r'ATTRIB\("([^"]+)"', body)
    data = body.split("<DATA>", 1)[-1]
    out = {}
    cur = None
    for ln in data.splitlines():
        s = ln.strip()
        if s.startswith("$RECORD"):
            cur = int(s.split()[1])
        elif cur is not None and s:
            out[cur] = [v.strip().strip('"') for v in re.findall(r'"[^"]*"|[^,]+', s)]
            cur = None
    return names, out


def _belt_epsg(sheet: str, bounds) -> int:
    """NGI 는 좌표계 파일이 없다 → 도엽번호의 경도 자리로 띠를 정하고 범위로 확인 (GRS80, 2010 원점)."""
    from .crs import transformer
    d = sheet[2:3]
    guess = {"4": 5185, "5": 5185, "6": 5186, "7": 5186, "8": 5187, "9": 5187, "0": 5188, "1": 5188}.get(d, 5186)
    order = [guess] + [e for e in (5186, 5187, 5185, 5188) if e != guess]
    if not bounds:
        return guess
    cx, cy = (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2
    for e in order:
        lon, lat = transformer(e, 4326).transform(cx, cy)
        if 32 < lat < 39.5 and 124 < lon < 132 and (not d.isdigit() or int(lon) % 10 == int(d)):
            return e
    return guess


def read_ngi_sheet(ngi: bytes, nda: bytes | None, sheet: str, path: str, date: str) -> Sheet | None:
    text = _decode(ngi, "cp949")
    layers = _ngi_layers(text)
    if "F0010000" not in layers:
        return None
    alayers = _ngi_layers(_decode(nda, "cp949")) if nda else {}
    bounds = None
    for body in layers.values():
        b = _ngi_bounds(body)
        if b:
            bounds = b if bounds is None else [min(bounds[0], b[0]), min(bounds[1], b[1]), max(bounds[2], b[2]), max(bounds[3], b[3])]
    sh = Sheet(sheet, _scale_hint(path) or 5000, _belt_epsg(sheet, bounds), date, path)
    sh.grow(bounds)
    names, recs = _nda_records(alayers.get("F0010000", ""))
    ei, ki = _field(names, ("등고수치", "수치")), _field(names, ("구분",))
    for rid, (k, pts) in _ngi_geoms(layers["F0010000"]).items():
        r = recs.get(rid)
        if k != "L" or not r or ei is None:
            continue
        try:
            sh.lines.append((float(r[ei]), r[ki] if ki is not None else "", pts))
        except (ValueError, IndexError):
            continue
    if "F0020000" in layers:
        names, recs = _nda_records(alayers.get("F0020000", ""))
        vi = _field(names, ("수치", "표고"))
        for rid, (k, pts) in _ngi_geoms(layers["F0020000"]).items():
            r = recs.get(rid)
            if k == "P" and r and vi is not None:
                try:
                    sh.pts.append((pts[0][0], pts[0][1], float(r[vi])))
                except (ValueError, IndexError):
                    pass
    return sh


def iter_sheets(src: Path):
    """zip(안의 zip 포함)·폴더에서 도엽을 하나씩 (Sheet, 진행 비율)."""
    def walk_zip(zf: zipfile.ZipFile, label: str, depth: int, frac0: float, frac1: float):
        infos = [i for i in zf.infolist() if not i.is_dir()]
        names = {_zname(i): i for i in infos}
        shp_dirs: dict[str, dict] = {}
        for n, i in names.items():
            if re.search(r"N\d[LP]_F00[12]0000\.(shp|shx|dbf|prj|cpg)$", n, re.I) or re.search(r"N\d[ALP]_\w+\.shp$", n, re.I):
                shp_dirs.setdefault(str(Path(n).parent), {})[n] = i
        ngis = sorted(n for n in names if n.lower().endswith(".ngi"))
        inner = sorted(n for n in names if n.lower().endswith(".zip"))
        total = len(shp_dirs) + len(ngis) + len(inner) or 1
        k = 0
        for d, fs in shp_dirs.items():
            files = {Path(n).name: zf.read(i) for n, i in fs.items()}
            date = max(dt.datetime(*i.date_time).date().isoformat() for i in fs.values())
            name = Path(d).name if d not in ("", ".") else Path(label).stem
            sh = read_shp_sheet(files, name, f"{label}/{d}", date)
            k += 1
            if sh:
                yield sh, frac0 + (frac1 - frac0) * k / total
        for n in ngis:
            nda = next((m for m in names if m.lower() == n[:-4].lower() + ".nda"), None)
            i = names[n]
            sh = read_ngi_sheet(zf.read(i), zf.read(names[nda]) if nda else None, Path(n).stem, f"{label}/{n}",
                                dt.datetime(*i.date_time).date().isoformat())
            k += 1
            if sh:
                yield sh, frac0 + (frac1 - frac0) * k / total
        for n in inner:
            a = frac0 + (frac1 - frac0) * k / total
            k += 1
            b = frac0 + (frac1 - frac0) * k / total
            if depth < 3:
                with zipfile.ZipFile(io.BytesIO(zf.read(names[n]))) as z2:
                    yield from walk_zip(z2, f"{label}/{n}", depth + 1, a, b)

    if src.suffix.lower() == ".zip":
        with zipfile.ZipFile(src) as zf:
            yield from walk_zip(zf, src.name, 0, 0.0, 1.0)
    else:
        raise TopoError("국토정보플랫폼에서 받은 수치지형도 zip 파일을 넣어 주세요.")


# ---------- 넣기 ----------
def import_file(src: str | Path, progress=None) -> dict:
    from shapely.geometry import LineString, box
    from shapely.ops import transform

    from .crs import transformer
    src = Path(src)
    con = _conn()
    added = 0
    try:
        for sh, frac in iter_sheets(src):
            t = transformer(sh.epsg, STORE)
            f = lambda x, y, z=None: t.transform(x, y)  # noqa: E731
            cover = transform(f, box(*sh.bounds).segmentize(max(sh.bounds[2] - sh.bounds[0], 1) / 8)) if sh.bounds else None
            old = con.execute("SELECT id FROM sheet WHERE scale=? AND sheet=?", (sh.scale, sh.sheet)).fetchone()
            if old:
                _drop_sheet(con, old[0])
            cb = cover.bounds if cover is not None else (0, 0, 0, 0)
            cur = con.execute("INSERT INTO sheet (scale, sheet, file_date, source, n_line, n_pt, cover, minx, miny, maxx, maxy) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (sh.scale, sh.sheet, sh.date, sh.source, len(sh.lines), len(sh.pts),
                                                                 cover.wkb if cover is not None else None, *cb))
            sid = cur.lastrowid
            for elev, kind, pts in sh.lines:
                if len(pts) < 2:
                    continue
                xs, ys = t.transform([p[0] for p in pts], [p[1] for p in pts])
                g = LineString(list(zip(xs, ys)))
                c = con.execute("INSERT INTO line (sheet_id, elev, kind, wkb) VALUES (?,?,?,?)", (sid, elev, kind, g.wkb))
                x0, y0, x1, y1 = g.bounds
                con.execute("INSERT INTO line_idx VALUES (?,?,?,?,?)", (c.lastrowid, x0, x1, y0, y1))
            for x, y, elev in sh.pts:
                X, Y = t.transform(x, y)
                c = con.execute("INSERT INTO pt (sheet_id, elev, x, y) VALUES (?,?,?,?)", (sid, elev, X, Y))
                con.execute("INSERT INTO pt_idx VALUES (?,?,?,?,?)", (c.lastrowid, X, X, Y, Y))
            added += 1
            if progress:
                progress(frac, f"넣는 중 ({added}도엽)")
            if added % 20 == 0:
                con.commit()
        con.commit()
    finally:
        con.close()
    if not added:
        raise TopoError("zip 안에서 등고선(F0010000)이 든 도엽을 찾지 못했습니다. 국토정보플랫폼 수치지도(SHP 또는 NGI) zip 을 넣어 주세요.")
    if progress:
        progress(1.0, "완료")
    st = status()
    st["added"] = added
    return st


def _drop_sheet(con, sid):
    con.execute("DELETE FROM line_idx WHERE id IN (SELECT id FROM line WHERE sheet_id=?)", (sid,))
    con.execute("DELETE FROM line WHERE sheet_id=?", (sid,))
    con.execute("DELETE FROM pt_idx WHERE id IN (SELECT id FROM pt WHERE sheet_id=?)", (sid,))
    con.execute("DELETE FROM pt WHERE sheet_id=?", (sid,))
    con.execute("DELETE FROM sheet WHERE id=?", (sid,))


def clear() -> None:
    p = _db_path()
    if p.exists():
        p.unlink()


def status() -> dict:
    st = {"building": STATE["building"], "progress": STATE["progress"], "message": STATE["message"], "error": STATE["error"],
          "ready": False, "scales": []}
    if not _db_path().exists():
        return st
    con = _conn()
    try:
        rows = con.execute("SELECT scale, COUNT(*), MIN(file_date), MAX(file_date), SUM(n_line) FROM sheet GROUP BY scale ORDER BY scale").fetchall()
    finally:
        con.close()
    st["scales"] = [{"scale": s, "sheets": n, "date_from": a, "date_to": b, "lines": ln} for s, n, a, b, ln in rows]
    st["ready"] = bool(rows)
    return st


def start_import(paths: list[Path]) -> None:
    if STATE["building"]:
        raise TopoError("이미 넣는 중입니다.")
    STATE.update(building=True, progress=0.0, message="읽는 중", error="", added=0)

    def run():
        try:
            for i, p in enumerate(paths):
                def prog(f, msg, i=i):
                    STATE.update(progress=round((i + f) / len(paths), 3), message=msg)
                try:
                    r = import_file(p, prog)
                    STATE["added"] += r["added"]
                except TopoError as e:
                    STATE.update(error=f"{p.name}: {e}")
            STATE.update(message=f"완료 ({STATE['added']}도엽)")
        except Exception as e:
            STATE.update(error=str(e) or e.__class__.__name__, message="")
        finally:
            STATE["building"] = False
            for p in paths:
                try:
                    p.unlink()
                except OSError:
                    pass
    threading.Thread(target=run, daemon=True).start()


# ---------- 찾기 ----------
def find(area, epsg: int, interval: float, simplify: float = 0.0) -> dict | None:
    """area(TM 좌표 shapely 도형, epsg) 안의 수치지형도 등고선.

    → {"parts": [{"scale", "sheets", "date", "lines": [(표고, [LineString…])], "points": [(x, y, 표고)]}],
       "rest": 수치지형도가 없는 남은 범위(같은 좌표, 없으면 None)}  /  넣은 자료가 없으면 None
    """
    if not _db_path().exists():
        return None
    from shapely import wkb
    from shapely.geometry import LineString, Point
    from shapely.ops import transform, unary_union

    from .crs import transformer
    to = transformer(epsg, STORE)
    back = transformer(STORE, epsg)
    a = transform(lambda x, y, z=None: to.transform(x, y), area)
    x0, y0, x1, y1 = a.bounds
    con = _conn()
    try:
        sheets = con.execute("SELECT id, scale, sheet, file_date, cover FROM sheet WHERE minx<=? AND maxx>=? AND miny<=? AND maxy>=? "
                             "ORDER BY scale", (x1, x0, y1, y0)).fetchall()
        if not sheets:
            return {"parts": [], "rest": area}
        rest = a
        parts = []
        for scale in sorted({s[1] for s in sheets}):
            group = [s for s in sheets if s[1] == scale and s[4]]
            cov = unary_union([wkb.loads(s[4]) for s in group]).intersection(rest)
            if cov.is_empty or cov.area < 1:
                continue
            ids = [s[0] for s in group]
            q = ",".join("?" * len(ids))
            rows = con.execute(f"SELECT l.elev, l.wkb FROM line_idx i JOIN line l ON l.id=i.id WHERE i.minx<=? AND i.maxx>=? AND i.miny<=? "
                               f"AND i.maxy>=? AND l.sheet_id IN ({q})", (x1, x0, y1, y0, *ids)).fetchall()
            by: dict[float, list] = {}
            rows = [(e, b) for e, b in rows if abs(e / interval - round(e / interval)) <= 1e-6]
            if rows:  # 선 줄이기·자르기·좌표 바꾸기를 한꺼번에 (하나씩 하면 화면 한 번에 0.3~0.4초)
                import numpy as np
                import shapely
                gs = shapely.from_wkb([b for _, b in rows])
                if simplify:
                    gs = shapely.simplify(gs, simplify)
                shapely.prepare(cov)
                cuts = shapely.intersection(gs, cov)
                fwd = lambda xy: np.column_stack(back.transform(xy[:, 0], xy[:, 1]))  # noqa: E731
                for (elev, _), cut in zip(rows, cuts):
                    for p in ([cut] if isinstance(cut, LineString) else getattr(cut, "geoms", [])):
                        if isinstance(p, LineString) and p.length > 0.5:
                            by.setdefault(elev, []).append(shapely.transform(p, fwd))
            pts = []
            for elev, x, y in con.execute(f"SELECT p.elev, p.x, p.y FROM pt_idx i JOIN pt p ON p.id=i.id WHERE i.minx<=? AND i.maxx>=? "
                                          f"AND i.miny<=? AND i.maxy>=? AND p.sheet_id IN ({q})", (x1, x0, y1, y0, *ids)):
                if cov.contains(Point(x, y)):
                    bx, by_ = back.transform(x, y)
                    pts.append((bx, by_, elev))
            used = [s for s in group if not wkb.loads(s[4]).intersection(cov).is_empty]
            parts.append({"scale": scale, "sheets": [s[2] for s in used], "date": max((s[3] or "") for s in used),
                          "lines": sorted(by.items()), "points": pts,
                          "cover": transform(lambda x, y, z=None: back.transform(x, y), cov)})
            rest = rest.difference(cov)
            if rest.is_empty or rest.area < 1:
                break
        rest_tm = None if rest.is_empty or rest.area < 1 else transform(lambda x, y, z=None: back.transform(x, y), rest)
        return {"parts": parts, "rest": rest_tm}
    finally:
        con.close()


def label(part: dict) -> str:
    """'수치지형도 1:5,000 (2025-07-22, 도엽 38714045 외 2)'."""
    sh = part["sheets"]
    more = f" 외 {len(sh) - 1}" if len(sh) > 1 else ""
    return f"수치지형도 1:{part['scale']:,} ({part['date']}, 도엽 {sh[0] if sh else ''}{more})"


__all__ = ["TopoError", "import_file", "start_import", "status", "find", "label", "clear", "STATE"]
