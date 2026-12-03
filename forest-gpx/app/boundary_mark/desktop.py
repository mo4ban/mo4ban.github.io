"""윈도우 프로그램 창. 화면은 프로그램 안의 창(엣지 WebView2)에 띄우고, 계산은 같은 프로그램 안의 작은 서버가 한다.
브라우저를 따로 열지 않는다. 저장 링크는 '다른 이름으로 저장' 창으로, 보고서·사진은 새 프로그램 창으로 연다."""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import __version__

TITLE = "산림사업 통합"


def free_port(start: int = 8765) -> int:
    for p in range(start, start + 30):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start


def _serve(port: int) -> None:
    import uvicorn
    from .server import app
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", log_config=None)


def _wait(url: str, sec: float = 30) -> bool:
    end = time.time() + sec
    while time.time() < end:
        try:
            with urllib.request.urlopen(url + "/api/settings", timeout=2):
                return True
        except Exception:
            time.sleep(0.2)
    return False


def message(text: str) -> None:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x10)
    else:
        print(text, file=sys.stderr)


class Api:
    """화면(자바스크립트)에서 부르는 기능: window.pywebview.api.*"""

    def __init__(self, base: str):
        self.base = base

    def open_window(self, path: str, title: str = "") -> None:
        import webview
        url = path if path.startswith("http") else self.base + path
        if url.startswith(self.base):
            webview.create_window(title or TITLE, url, width=1100, height=800, text_select=True)
        else:  # 카카오맵 같은 바깥 주소는 기본 브라우저로
            import webbrowser
            webbrowser.open(url)

    def version(self) -> str:
        return __version__


def run(headless: bool = False) -> None:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    threading.Thread(target=_serve, args=(port,), daemon=True).start()
    if not _wait(base):
        message("프로그램 내부 서버가 시작되지 않았습니다. 다시 실행해 보세요.")
        sys.exit(1)
    if headless:  # 빌드 점검용: 창 없이 서버만
        print(base, flush=True)
        while True:
            time.sleep(3600)
    import webview
    webview.settings["ALLOW_DOWNLOADS"] = True          # 저장 링크 → '다른 이름으로 저장' 창
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    if os.environ.get("BOUNDARY_MARK_DEBUG_PORT"):  # 빌드 점검용: 창 안 화면에 시험 도구가 붙을 수 있게
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(os.environ["BOUNDARY_MARK_DEBUG_PORT"])
    store = Path.home() / ".boundary_mark" / "window"
    store.mkdir(parents=True, exist_ok=True)
    webview.create_window(f"{TITLE} {__version__}", base + "/?v=" + __version__, js_api=Api(base), width=1440, height=900,
                          min_size=(1024, 680), maximized=True, text_select=True, confirm_close=False)
    webview.start(private_mode=False, storage_path=str(store), gui="edgechromium" if sys.platform == "win32" else None)
