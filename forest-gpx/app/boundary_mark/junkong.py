"""준공사진 서버(회사 NAS, junkong-photo/server) 연결.

준공사진 앱(내부용)과 같은 서버·같은 직원 계정을 쓴다. 연결 공용 부분은 nas.py.
"""
from __future__ import annotations

import re
import urllib.parse
from pathlib import Path

from . import nas
from .paths import CONF as _CONF

CONF = _CONF / "junkong.json"
STAGE = {"BEFORE": "작업 전", "DURING": "작업 중", "AFTER": "작업 후"}


class JunkongError(RuntimeError):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def load() -> dict:
    return nas.load_conf(CONF)


def _save(conf: dict) -> None:
    nas.save_conf(CONF, conf)


normalize_url = nas.normalize_url


def _call(method: str, path: str, body: dict | None = None, raw: bool = False, conf: dict | None = None, url: str | None = None):
    conf = conf if conf is not None else load()
    base = url or conf.get("url")
    if not base:
        raise JunkongError(400, "준공사진 서버 주소를 넣고 로그인하세요.")
    token = conf.get("token") if url is None else None
    try:
        return nas.request(base, method, path, body=body, token=token, raw=raw)
    except nas.HTTPFail as e:
        if e.code == 401 and url is None:
            conf.pop("token", None)
            _save(conf)
            raise JunkongError(401, "준공사진 서버 로그인이 끝났습니다. 다시 로그인하세요.")
        if e.code == 503:
            raise JunkongError(503, e.detail or "서버가 미리보기를 만드는 중입니다. 잠시 뒤 다시 시도하세요.")
        raise JunkongError(e.code, e.detail or f"준공사진 서버 응답 {e.code}")
    except nas.ConnFail as e:
        raise JunkongError(502, f"준공사진 서버에 연결하지 못했습니다 {e}")


def status() -> dict:
    c = load()
    return {"url": c.get("url", ""), "logged_in": bool(c.get("token")), "user": c.get("user")}


def login(url: str, username: str, password: str) -> dict:
    url = normalize_url(url)
    if not url:
        raise JunkongError(400, "서버 주소를 넣으세요. 예: https://회사주소.myds.me:5443")
    health = _call("GET", "/api/health", url=url, conf={})
    res = _call("POST", "/api/login", {"username": username, "password": password, "device": "산림사업 통합 프로그램"},
                url=url, conf={})
    _save({"url": url, "token": res["token"], "user": res.get("user"), "server_version": (health or {}).get("version")})
    return status()


# ---- 관리자 기능 (준공사진 서버의 /admin 화면과 같은 것을 통합 프로그램에서) ----
# 준공사진 서버는 고치지 않고, 서버에 이미 있는 관리자 주소만 이 목록대로 전달
_ADMIN = [
    ("GET", r"admin/users"), ("POST", r"admin/users"), ("PATCH", r"admin/users/\d+"),
    ("GET", r"admin/trash"), ("POST", r"admin/photos/\d+/restore"),
    ("GET", r"admin/permissions"), ("POST", r"admin/permissions/repair"), ("POST", r"admin/rescan"),
    ("POST", r"me/password"),
]


def admin_allowed(method: str, path: str) -> bool:
    return any(method == m and re.fullmatch(p, path) for m, p in _ADMIN)


def admin(method: str, path: str, body: dict | None = None):
    if not admin_allowed(method, path):
        raise JunkongError(404, "없는 관리 기능입니다")
    try:
        return _call(method, "/api/" + path, body if method != "GET" else None)
    except JunkongError as e:
        if e.status == 403:
            raise JunkongError(403, "준공사진 관리자 계정으로 로그인해야 쓸 수 있습니다 (지금 계정은 직원).") from e
        raise


def logout() -> dict:
    c = load()
    if c.get("token"):
        try:
            _call("POST", "/api/logout", {}, conf=c)
        except JunkongError:
            pass
    c.pop("token", None)
    c.pop("user", None)
    _save(c)
    return status()


def years() -> list:
    return _call("GET", "/api/years")


def sites(year: int | None = None) -> list:
    q = f"?year={int(year)}" if year else ""
    return _call("GET", "/api/sites" + q)["sites"]


def photos(site_id: int) -> list:
    rows = _call("GET", f"/api/sites/{int(site_id)}/photos")["photos"]
    for p in rows:
        p["stage_name"] = STAGE.get(p.get("stage"), p.get("stage"))
    return [p for p in rows if not p.get("deleted")]


def image(photo_id: int, size: str = "s", cache_dir: Path | None = None) -> tuple[bytes, str]:
    """미리보기(s/m) 또는 원본 크기(full). 사진 번호마다 내용이 바뀌지 않아 PC 에 받아 둔다."""
    path = f"/api/photos/{int(photo_id)}/file" if size == "full" else f"/api/photos/{int(photo_id)}/thumb?size={size}"
    cf = None
    if cache_dir is not None and size != "full":
        host = re.sub(r"[^\w.-]", "_", urllib.parse.urlparse(load().get("url", "")).netloc)
        cf = cache_dir / host / f"{int(photo_id)}_{size}.jpg"
        if cf.exists():
            return cf.read_bytes(), "image/jpeg"
    data, ctype = _call("GET", path, raw=True)
    if cf is not None:
        cf.parent.mkdir(parents=True, exist_ok=True)
        cf.write_bytes(data)
    return data, ctype or "image/jpeg"


def site_gpx(site: dict, rows: list) -> str:
    """현장 사진 위치를 웨이포인트로 (경계 GPX 와 함께 현장 확인용)."""
    from xml.sax.saxutils import escape
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<gpx version="1.1" creator="forest-suite" xmlns="http://www.topografix.com/GPX/1/1">',
           f"  <metadata><name>{escape(site.get('name', ''))} 준공사진</name></metadata>"]
    for p in rows:
        if p.get("lat") is None or p.get("lon") is None:
            continue
        name = escape(p.get("file_name", ""))
        desc = escape(f"{p.get('stage_name', '')} {p.get('set_no') or ''}세트 {p.get('taken_at', '')} {p.get('author_name') or ''}")
        out.append(f'  <wpt lat="{p["lat"]:.8f}" lon="{p["lon"]:.8f}"><name>{name}</name><desc>{desc}</desc></wpt>')
    out.append("</gpx>")
    return "\n".join(out) + "\n"


def match_site(name: str, cands: list) -> dict | None:
    """사업명과 가장 비슷한 현장 (글자 조각 겹침). 연도·'사업' 같은 흔한 말은 빼고 비교."""
    def tokens(s):
        s = re.sub(r"20\d\d년?|사업|하반기|상반기|통합|[()\-·\s]", " ", s or "")
        return {w for w in s.split() if len(w) >= 2} | {s.replace(" ", "")[i:i + 2] for i in range(max(0, len(s.replace(" ", "")) - 1))}
    t = tokens(name)
    if not t:
        return None
    best = max(cands, key=lambda c: len(t & tokens(c.get("name", ""))) / max(len(t), 1), default=None)
    if best and len(t & tokens(best.get("name", ""))) / max(len(t), 1) >= 0.35:
        return best
    return None


def create_site(name: str, year: int | None = None) -> dict:
    """준공사진 현장(폴더) 만들기. 같은 해 같은 이름 현장이 있으면 서버가 그 현장을 돌려줌 (두 번 생기지 않음)."""
    body = {"name": name}
    if year:
        body["year"] = int(year)
    return _call("POST", "/api/sites", body)
