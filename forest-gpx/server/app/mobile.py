"""관리자 휴대폰 화면 (/m) — 홈 화면에 추가해 앱처럼 쓰는 웹앱. 파일은 app/m/ 에 있음"""
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, RedirectResponse

router = APIRouter()
ROOT = Path(__file__).parent / "m"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".png": "image/png", ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml"}


@router.get("/m")
def m_root():
    return RedirectResponse("/m/", status_code=308)


@router.get("/m/{path:path}")
def m_file(path: str = ""):
    p = (ROOT / (path or "index.html")).resolve()
    if ROOT.resolve() not in p.parents or not p.is_file() or p.suffix not in TYPES:
        raise HTTPException(404, "없는 파일")
    # 화면 파일은 서버를 바꾸면 바로 새것이 보이게 매번 확인, 지도 라이브러리·그림은 오래 둠
    cache = "no-cache" if p.suffix in (".html", ".js", ".css", ".webmanifest") and "leaflet" not in p.parts else "max-age=604800"
    headers = {"Cache-Control": cache}
    if p.name == "sw.js":
        headers["Service-Worker-Allowed"] = "/m/"
    return FileResponse(p, media_type=TYPES[p.suffix], headers=headers)
