"""회사 NAS 서버 연결 공용 부분 (준공사진 서버 · 산림사업 서버가 같이 씀)

비밀번호는 저장하지 않고 서버가 준 로그인 표(토큰)와 주소만 PC 설정 폴더에 둔다.
통합 프로그램의 로컬 서버가 대신 요청하므로 브라우저 보안 제한(CORS)에 걸리지 않는다."""
from __future__ import annotations

import json
import os
import re
import secrets
import urllib.error
import urllib.request
from pathlib import Path


class HTTPFail(Exception):
    """서버가 오류 번호로 답함. detail 은 서버가 준 설명 (글자 또는 dict)"""
    def __init__(self, code: int, detail):
        super().__init__(str(detail))
        self.code, self.detail = code, detail


class ConnFail(Exception):
    """서버에 닿지 못함"""
    def __init__(self, base: str, why: str):
        hint = " 주소를 http:// 로 시작해 보세요." if base.startswith("https://") and "WRONG_VERSION_NUMBER" in why else ""
        super().__init__(f"({base}): {why}.{hint}")


def normalize_url(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    if u and not re.match(r"^https?://", u):
        u = "https://" + u
    return re.sub(r"/(admin|api|m)(/.*)?$", "", u)  # 관리자 화면 주소를 붙여 넣어도 서버 주소로


def load_conf(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_conf(path: Path, conf: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(conf, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def multipart(fields: dict, file_field: str, filename: str, data: bytes) -> tuple[bytes, str]:
    """파일 올리기 본문 (표준 라이브러리만)"""
    b = "----forest" + secrets.token_hex(12)
    out = []
    for k, v in fields.items():
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    fn = filename.replace('"', "_").replace("\r", "").replace("\n", "")
    out.append(f'--{b}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{fn}"\r\n'
               f"Content-Type: application/octet-stream\r\n\r\n".encode())
    out.append(data)
    out.append(f"\r\n--{b}--\r\n".encode())
    return b"".join(out), "multipart/form-data; boundary=" + b


def request(base: str, method: str, path: str, *, body=None, token: str | None = None, raw: bool = False,
            data: bytes | None = None, ctype: str | None = None, timeout: float = 30):
    """JSON 요청 → 답(JSON) 또는 raw=True 면 (바이트, Content-Type).
    HTTPFail(서버 오류) · ConnFail(연결 안 됨)"""
    headers = {}
    if body is not None:
        data, ctype = json.dumps(body).encode(), "application/json"
    if ctype:
        headers["Content-Type"] = ctype
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read()
            return (payload, r.headers.get("Content-Type", "")) if raw else json.loads(payload or b"null")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail")
        except Exception:
            detail = None
        raise HTTPFail(e.code, detail)
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise ConnFail(base, str(getattr(e, "reason", e)))
