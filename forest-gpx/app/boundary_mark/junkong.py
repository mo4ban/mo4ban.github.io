"""준공사진 서버(회사 NAS, junkong-photo/server) 연결.

준공사진 앱(내부용)과 같은 서버·같은 직원 계정을 쓴다. 비밀번호는 저장하지 않고, 서버가 준 로그인 표(토큰)와
서버 주소만 이 PC 사용자 폴더에 둔다. 통합 프로그램의 로컬 서버가 대신 요청하므로 브라우저 보안 제한(CORS)에 걸리지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CONF = Path.home() / ".boundary_mark" / "junkong.json"
STAGE = {"BEFORE": "작업 전", "DURING": "작업 중", "AFTER": "작업 후"}


class JunkongError(RuntimeError):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def load() -> dict:
    try:
        return json.loads(CONF.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(conf: dict) -> None:
    CONF.parent.mkdir(parents=True, exist_ok=True)
    CONF.write_text(json.dumps(conf, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(CONF, 0o600)
    except OSError:
        pass


def normalize_url(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    if u and not re.match(r"^https?://", u):
        u = "https://" + u
    return re.sub(r"/(admin|api)(/.*)?$", "", u)  # 관리자 화면 주소를 붙여 넣어도 서버 주소로


def _call(method: str, path: str, body: dict | None = None, raw: bool = False, conf: dict | None = None, url: str | None = None):
    conf = conf if conf is not None else load()
    base = url or conf.get("url")
    if not base:
        raise JunkongError(400, "준공사진 서버 주소를 넣고 로그인하세요.")
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    if conf.get("token") and url is None:
        headers["Authorization"] = "Bearer " + conf["token"]
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            payload = r.read()
            return (payload, r.headers.get("Content-Type", "")) if raw else json.loads(payload or b"null")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail")
        except Exception:
            detail = None
        if e.code == 401 and url is None:
            conf.pop("token", None)
            _save(conf)
            raise JunkongError(401, "준공사진 서버 로그인이 끝났습니다. 다시 로그인하세요.")
        if e.code == 503:
            raise JunkongError(503, detail or "서버가 미리보기를 만드는 중입니다. 잠시 뒤 다시 시도하세요.")
        raise JunkongError(e.code, detail or f"준공사진 서버 응답 {e.code}")
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        why = str(getattr(e, "reason", e))
        hint = " 주소를 http:// 로 시작해 보세요." if base.startswith("https://") and "WRONG_VERSION_NUMBER" in why else ""
        raise JunkongError(502, f"준공사진 서버에 연결하지 못했습니다 ({base}): {why}.{hint}")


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
