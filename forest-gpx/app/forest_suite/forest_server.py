"""NAS 산림사업 서버(forest-gpx/server) 연결 — 사무실 PC 여러 대가 같은 사업 목록·사업 파일을 씀.

준공사진 서버와 같은 방식(nas.py). 로그인 표와 주소만 ~/.산림사업 통합/forest_server.json 에 둔다."""
from __future__ import annotations

import socket
import urllib.parse
from pathlib import Path

from . import nas
from .paths import CONF as _CONF

CONF = _CONF / "forest_server.json"
NAME = "산림사업 서버"


class ServerError(RuntimeError):
    def __init__(self, status: int, msg: str, detail=None):
        super().__init__(msg)
        self.status, self.detail = status, detail


def load() -> dict:
    return nas.load_conf(CONF)


def _save(conf: dict) -> None:
    nas.save_conf(CONF, conf)


def _device() -> str:
    try:
        return "PC " + socket.gethostname()[:40]
    except OSError:
        return "PC"


def _call(method: str, path: str, *, body=None, raw=False, data=None, ctype=None, conf=None, url=None, timeout=30):
    conf = conf if conf is not None else load()
    base = url or conf.get("url")
    if not base:
        raise ServerError(400, f"{NAME} 주소를 넣고 로그인하세요.")
    token = conf.get("token") if url is None else None
    try:
        return nas.request(base, method, path, body=body, token=token, raw=raw, data=data, ctype=ctype,
                           timeout=timeout)
    except nas.HTTPFail as e:
        if e.code == 401 and url is None:
            conf.pop("token", None)
            _save(conf)
            raise ServerError(401, f"{NAME} 로그인이 끝났습니다. 다시 로그인하세요.")
        d = e.detail
        msg = d.get("message") if isinstance(d, dict) else d
        raise ServerError(e.code, msg or f"{NAME} 응답 {e.code}", d if isinstance(d, dict) else None)
    except nas.ConnFail as e:
        raise ServerError(502, f"{NAME}에 연결하지 못했습니다 {e}")


def status() -> dict:
    c = load()
    return {"url": c.get("url", ""), "logged_in": bool(c.get("token")), "user": c.get("user"),
            "server_version": c.get("server_version")}


def login(url: str, username: str, password: str) -> dict:
    url = nas.normalize_url(url)
    if not url:
        raise ServerError(400, "서버 주소를 넣으세요. 예: https://회사주소.myds.me:5444")
    health = _call("GET", "/api/health", url=url, conf={}) or {}
    if health.get("name") != NAME:
        raise ServerError(400, f"이 주소는 {NAME}가 아닙니다 (준공사진 서버 주소와 포트가 다릅니다. 예: …:5444)")
    res = _call("POST", "/api/login", body={"username": username, "password": password, "device": _device()},
                url=url, conf={})
    _save({"url": url, "token": res["token"], "user": res.get("user"), "server_version": health.get("version")})
    return status()


def logout() -> dict:
    c = load()
    if c.get("token"):
        try:
            _call("POST", "/api/logout", body={}, conf=c)
        except ServerError:
            pass
    c.pop("token", None)
    c.pop("user", None)
    _save(c)
    return status()


def _q(params: dict) -> str:
    p = {k: v for k, v in params.items() if v not in (None, "")}
    return ("?" + urllib.parse.urlencode(p)) if p else ""


def _pid(pid: str) -> str:
    return urllib.parse.quote(str(pid), safe="")


def years() -> list:
    return _call("GET", "/api/projects/years")


def projects(year=None, status=None, q="") -> dict:
    return _call("GET", "/api/projects" + _q({"year": year, "status": status, "q": q}))


def match(name: str, year=None) -> list:
    return _call("GET", "/api/projects/match" + _q({"name": name, "year": year}))["items"]


def create(fields: dict) -> dict:
    return _call("POST", "/api/projects", body=fields)


def get(pid: str) -> dict:
    return _call("GET", f"/api/projects/{_pid(pid)}")


def update(pid: str, fields: dict) -> dict:
    return _call("PATCH", f"/api/projects/{_pid(pid)}", body=fields)


def delete(pid: str) -> dict:
    return _call("DELETE", f"/api/projects/{_pid(pid)}")


def files(pid: str) -> list:
    return _call("GET", f"/api/projects/{_pid(pid)}/files")


def upload(pid: str, filename: str, data: bytes, kind: str = "기타", source: str = "", replace: bool = False) -> dict:
    body, ctype = nas.multipart({"kind": kind, "source": source, "device": _device(),
                                 "replace": "true" if replace else "false"}, "file", filename, data)
    return _call("POST", f"/api/projects/{_pid(pid)}/files", data=body, ctype=ctype, timeout=300)


def upload_path(pid: str, path: Path, kind: str = "기타", source: str = "", replace: bool = False) -> dict:
    path = Path(path)
    return upload(pid, path.name, path.read_bytes(), kind, source, replace)


def download(pid: str, fid: int) -> tuple[bytes, str]:
    return _call("GET", f"/api/projects/{_pid(pid)}/files/{int(fid)}", raw=True, timeout=300)


def delete_file(pid: str, fid: int) -> dict:
    return _call("DELETE", f"/api/projects/{_pid(pid)}/files/{int(fid)}")


# ---- 사업 경계 (경계추출 결과를 사업에 저장한 GPX) → 동선 보기 지도 ----
_bcache: dict = {}


def parse_boundary_gpx(data: bytes) -> list[dict]:
    """GPX 의 트랙(구역)마다 {name, coords:[[위도, 경도], ...]}"""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(data)
    local = lambda el: el.tag.rsplit("}", 1)[-1]  # noqa: E731
    out = []
    for trk in [e for e in root.iter() if local(e) in ("trk", "rte")]:
        nm = next((c.text or "" for c in trk if local(c) == "name"), "")
        pts = [e for e in trk.iter() if local(e) in ("trkpt", "rtept")]
        coords = []
        for p in pts:
            try:
                coords.append([round(float(p.get("lat")), 7), round(float(p.get("lon")), 7)])
            except (TypeError, ValueError):
                pass
        if len(coords) >= 2:
            out.append({"name": nm.strip(), "coords": coords})
    return out


def boundary(pid: str) -> dict:
    """사업 파일 중 종류 '경계'인 GPX 를 읽어 구역 선들 (같은 파일은 PC 메모리에 기억)"""
    gs = [f for f in files(pid) if f.get("kind") == "경계" and str(f.get("name", "")).lower().endswith(".gpx")]
    tracks = []
    for f in gs[:10]:
        key = (pid, f.get("id"), f.get("size"), f.get("sha256") or f.get("uploaded_at") or f.get("created_at"))
        if key not in _bcache:
            data, _ = download(pid, f["id"])
            try:
                _bcache[key] = parse_boundary_gpx(data)
            except Exception:  # noqa: BLE001  깨진 GPX 는 건너뜀
                _bcache[key] = []
            if len(_bcache) > 200:
                _bcache.pop(next(iter(_bcache)))
        tracks += [dict(t, file=f["name"], key=f"{f['name']}#{i}") for i, t in enumerate(_bcache[key])]  # key 는 NAS 서버와 같음 (작업구역)
    return {"tracks": tracks}


# ---------- 현장관리 (근로자·배정·동선) : 화면이 부르는 서버 주소 중 허용된 것만 그대로 전달 ----------
_GPS_PATHS = [
    (r"workers", {"GET", "POST"}),
    (r"workers/\d+", {"PATCH"}),
    (r"workers/\d+/(code|disconnect)", {"POST"}),
    (r"projects/[\w-]{1,64}/assignments", {"GET", "POST"}),
    (r"assignments/\d+", {"DELETE"}),
    (r"assignments/\d+/zones", {"PUT"}),          # 작업구역 (서버 0.4.0)
    (r"assignments/\d+/group", {"PUT"}),          # 작업조 (서버 0.4.1)
    (r"projects/[\w-]{1,64}/groups", {"GET", "POST"}),
    (r"groups/\d+", {"PATCH", "DELETE"}),
    (r"projects/[\w-]{1,64}/zone-notes", {"GET", "PUT"}),  # 구역 메모 (서버 0.4.2)
    (r"projects/[\w-]{1,64}/drawings", {"GET"}),  # 폰 도면 (서버 0.5.0). 올리기는 drawing_jobs 로만
    (r"drawings/\d+", {"PATCH", "DELETE"}),
    (r"drawings/\d+/workers", {"PUT"}),
    (r"admin/vworld-key", {"GET"}),               # NAS 에 브이월드 키가 있는지만 (키 값은 안 옴)
    (r"gps/(sessions|today)", {"GET"}),
    (r"gps/sessions/[\w-]{8,64}/points", {"GET"}),
    # 계정 (직원 계정 관리는 서버가 관리자만 허용)
    (r"me", {"GET"}),
    (r"me/password", {"POST"}),
    (r"admin/users", {"GET", "POST"}),
    (r"admin/users/\d+", {"PATCH"}),
]
_GPS_QUERY = {"day", "project_id", "worker_id", "session"}


def gps_allowed(method: str, path: str) -> bool:
    import re
    return any(re.fullmatch(p, path) and method in ms for p, ms in _GPS_PATHS)


def gps(method: str, path: str, params: dict | None = None, body=None):
    if not gps_allowed(method, path):
        raise ServerError(404, "현장관리에서 쓰지 않는 주소입니다")
    q = _q({k: v for k, v in (params or {}).items() if k in _GPS_QUERY})
    return _call(method, "/api/" + path + q, body=body if method in ("POST", "PATCH", "PUT") else None)


# ---- 폰 도면 (근로자 앱 도면 겹쳐 보기, 서버 0.5.0) ----
def drawings(pid: str) -> dict:
    return _call("GET", f"/api/projects/{_pid(pid)}/drawings")


def drawing_create(pid: str, body: dict) -> dict:
    return _call("POST", f"/api/projects/{_pid(pid)}/drawings", body=body)


def drawing_patch(did: int, body: dict) -> dict:
    return _call("PATCH", f"/api/drawings/{int(did)}", body=body)


def drawing_content(did: int, mode: str, data: bytes) -> dict:
    ctype = "application/zip" if mode == "tiles" else "application/geo+json"
    return _call("PUT", f"/api/drawings/{int(did)}/content?mode={'tiles' if mode == 'tiles' else 'vector'}",
                 data=data, ctype=ctype, timeout=900)


def drawing_workers(did: int, worker_ids: list[int]) -> dict:
    return _call("PUT", f"/api/drawings/{int(did)}/workers", body={"worker_ids": [int(w) for w in worker_ids]})


def drawing_delete(did: int) -> dict:
    return _call("DELETE", f"/api/drawings/{int(did)}")


def sketch_put(name: str, geojson: dict) -> dict:
    """필지정보통합조회에서 그린 것을 폰 웹 「필지」에서 보이게 올림 (같은 이름이면 바꿔 씀)"""
    return _call("PUT", "/api/m/sketches", body={"name": name, "geojson": geojson})


def sketch_list() -> dict:
    """폰 웹에 올린 그림 목록 (이름·개수·올린 때·올린 사람)"""
    return _call("GET", "/api/m/sketches")


def sketch_delete(sid: str) -> dict:
    if not (len(sid) == 16 and all(c in "0123456789abcdef" for c in sid)):
        raise ValueError("그림 번호가 이상합니다")
    return _call("DELETE", f"/api/m/sketches/{sid}")


def push_map_key() -> dict:
    """이 PC 의 브이월드 키를 NAS 서버에 저장 (근로자 앱 지번·리 경계용). 키는 화면에 오가지 않음"""
    from .vworld import load_key
    key, domain = load_key()
    if not key:
        raise ServerError(400, "이 PC 에 브이월드 키가 없습니다. 설정에서 먼저 넣으세요")
    return _call("PUT", "/api/admin/vworld-key", body={"key": key, "domain": domain or ""})


def gps_gpx(params: dict) -> tuple[bytes, str]:
    """GPX 내려받기 → (내용, 파일 이름)"""
    q = _q({k: v for k, v in params.items() if k in _GPS_QUERY})
    data, _ = _call("GET", "/api/gps/gpx" + q, raw=True, timeout=120)
    day = str(params.get("day") or "").replace("-", "")
    return data, f"{day or '동선'}_근로자{params.get('worker_id') or ''}.gpx"


def _gpx_tracks(text: str) -> list[str]:
    import re
    return re.findall(r"<trk>.*?</trk>", text, re.S)


def gps_export(day: str, project_id: str, workers: list[int], mode: str, project_name: str = "") -> tuple[bytes, str, str]:
    """여러 근로자 GPX 내보내기 → (내용, 파일 이름, 종류). mode: one(한 파일, 사람별 트랙) · zip(사람별 파일)"""
    import io
    import re
    import zipfile
    if not workers:
        raise ServerError(400, "내보낼 근로자를 고르세요")
    safe = re.sub(r'[\\/:*?"<>|]', "_", project_name or "전체사업")
    stem = str(day).replace("-", "") + "_" + safe
    files, empty = [], []
    for wid in workers:
        try:
            data, _ = gps_gpx({"day": day, "worker_id": wid, "project_id": project_id})
            files.append((wid, data.decode("utf-8")))
        except ServerError as e:
            if e.status != 404:
                raise
            empty.append(wid)  # 그날 기록 없음
    if not files:
        raise ServerError(404, "고른 근로자의 그날 기록이 없습니다")
    if mode == "zip":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for wid, text in files:
                z.writestr(f"{stem}_{wid}.gpx", text)
        return buf.getvalue(), f"{stem}_근로자{len(files)}명.zip", "application/zip"
    first = files[0][1]
    head = first[:first.index("<trk>")] if "<trk>" in first else first[:first.rindex("</gpx>")]
    body = head + "".join("  " + t + "\n" for _, text in files for t in _gpx_tracks(text)) + "</gpx>\n"
    return body.encode("utf-8"), f"{stem}_근로자{len(files)}명.gpx", "application/gpx+xml"
