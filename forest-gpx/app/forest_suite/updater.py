"""앱 안에서 새 버전 받기 — GitHub 릴리스(forest-suite-v*)의 설치 파일을 프로그램이 직접 받아 조용히 설치.

브라우저로 받은 파일에는 '인터넷에서 받음' 표시(Zone.Identifier)가 붙어 Windows SmartScreen 이 뜨지만,
프로그램이 직접 받은 파일에는 붙지 않아 뜨지 않는다.
받은 설치 파일은 함께 올린 `<설치파일>.sig` 서명(sigcheck, Ed25519)이 맞을 때만 실행한다.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

REPO = "mo4ban/mo4ban.github.io"
API = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
TAG = re.compile(r"^forest-suite-v(\d+(?:\.\d+)*)$")
STATE = {"busy": False, "progress": 0.0, "message": "", "error": ""}


class UpdateError(RuntimeError):
    pass


def _ver(s: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", s))


def _get(url: str, timeout=20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "forest-suite-updater", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest(fetch=None) -> dict | None:
    """가장 새 릴리스 {version, url, size, notes, published}. 없으면 None."""
    data = json.loads((fetch or _get)(API))
    best = None
    for rel in data:
        m = TAG.match(rel.get("tag_name", ""))
        if not m or rel.get("draft") or rel.get("prerelease"):
            continue
        assets = rel.get("assets", [])
        exe = next((a for a in assets if a.get("name", "").lower().endswith(".exe")), None)
        if not exe:
            continue
        sig = next((a for a in assets if a.get("name", "") == exe.get("name", "") + ".sig"), None)
        v = m.group(1)
        if best is None or _ver(v) > _ver(best["version"]):
            best = {"version": v, "url": exe["browser_download_url"], "size": exe.get("size", 0),
                    "sig_url": sig["browser_download_url"] if sig else "",
                    "notes": rel.get("body") or "", "published": (rel.get("published_at") or "")[:10]}
    return best


def check(fetch=None) -> dict:
    from . import __version__
    try:
        r = latest(fetch)
    except Exception as e:  # 인터넷 안 됨 등
        return {"ok": False, "current": __version__, "error": f"새 버전을 확인하지 못했습니다: {e}"}
    if not r:
        return {"ok": True, "current": __version__, "newer": False, "latest": None}
    return {"ok": True, "current": __version__, "latest": r["version"], "newer": _ver(r["version"]) > _ver(__version__),
            "published": r["published"], "notes": r["notes"], "size": r["size"]}


def start_install(fetch=None, launch=None, exit_after: float = 2.0) -> None:
    """백그라운드: 설치 파일 받기 → 조용히 설치 시작(끝나면 프로그램 다시 켜짐) → 이 프로그램 끄기."""
    if STATE["busy"]:
        raise UpdateError("이미 업데이트 중입니다.")
    if sys.platform != "win32" and launch is None:
        raise UpdateError("윈도우에서만 업데이트할 수 있습니다.")
    STATE.update(busy=True, progress=0.0, message="확인 중", error="")

    def run():
        try:
            r = latest(fetch)
            if not r:
                raise UpdateError("받을 새 버전이 없습니다.")
            if not r.get("sig_url"):
                raise UpdateError("새 버전에 서명 파일이 없어 설치하지 않습니다 (안전 확인).")
            sig_text = (fetch or _get)(r["sig_url"]).decode("ascii", "replace")
            # 받는 곳은 매번 새로 만든 폴더 (같은 PC 의 다른 프로그램이 미리 바꿔치기할 수 없게)
            dst = Path(tempfile.mkdtemp(prefix="forest-suite-update-")) / f"forest-suite-setup-{r['version']}.exe"
            req = urllib.request.Request(r["url"], headers={"User-Agent": "forest-suite-updater"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(dst, "wb") as f:
                total = int(resp.headers.get("Content-Length") or r["size"] or 0)
                done = 0
                while True:
                    b = resp.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
                    done += len(b)
                    STATE.update(progress=round(done / total, 3) if total else 0.0, message=f"받는 중 ({r['version']})")
            if total and done != total:  # 받다가 끊김 → 깨진 설치 파일을 실행하지 않음
                dst.unlink(missing_ok=True)
                raise UpdateError(f"설치 파일을 다 받지 못했습니다 ({done:,}/{total:,} 바이트). 다시 눌러 주세요.")
            from .sigcheck import verify_file
            if not verify_file(dst, sig_text):
                dst.unlink(missing_ok=True)
                raise UpdateError("받은 설치 파일의 서명이 맞지 않아 설치하지 않습니다. 관리자에게 알려 주세요.")
            STATE.update(progress=1.0, message="설치 시작 — 프로그램이 잠시 꺼졌다가 다시 켜집니다")
            args = [str(dst), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1"]
            if launch:
                launch(args)
            else:
                flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                subprocess.Popen(args, creationflags=flags, close_fds=True)
                time.sleep(exit_after)
                os._exit(0)  # 설치기가 파일을 바꿀 수 있게 프로그램을 끈다
        except Exception as e:
            STATE.update(error=str(e) or e.__class__.__name__, message="")
        finally:
            STATE["busy"] = False
    threading.Thread(target=run, daemon=True).start()
