"""윈도우 프로그램 창. 화면은 프로그램 안의 창(엣지 WebView2)에 띄우고, 계산은 같은 프로그램 안의 작은 서버가 한다.
브라우저를 따로 열지 않는다. 저장 링크는 '다른 이름으로 저장' 창으로, 보고서·사진은 새 프로그램 창으로 연다."""
from __future__ import annotations

import os
import re
import shutil
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import __version__
from .paths import CONF

TITLE = "산림사업 통합"


def with_ext(path: str, ext: str) -> str:
    """저장 창에서 고른 이름에 확장자가 없으면 붙임 (이름에 점이 있어도: '면적 2.5ha' → '면적 2.5ha.gpx')"""
    return path if path.lower().endswith("." + ext.lower()) else f"{path}.{ext}"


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
            with urllib.request.urlopen(url + "/api/ping", timeout=2):
                return True
        except Exception:
            time.sleep(0.05)
    return False


def work_area() -> tuple[int, int] | None:
    """작업 표시줄을 뺀 화면 크기(윈도우 배율을 뺀 논리 픽셀). 알 수 없으면 None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        r = wintypes.RECT()
        if not ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):  # SPI_GETWORKAREA
            return None
        try:
            scale = ctypes.windll.shcore.GetScaleFactorForDevice(0) / 100 or 1
        except Exception:
            scale = 1
        return int((r.right - r.left) / scale), int((r.bottom - r.top) / scale)
    except Exception:
        return None


def window_geometry(area: tuple[int, int] | None) -> tuple[int, int, bool]:
    """(가로, 세로, 최대화). 노트북처럼 작은 화면은 최대화, 큰 모니터는 화면의 88% 정도로 가운데에 연다
    (너무 넓으면 표·글이 옆으로 퍼져 읽기 어렵다)."""
    if not area:
        return 1440, 900, True
    w, h = area
    if w < 1600 or h < 960:
        return min(1440, w), min(900, h), True
    return min(int(w * 0.88), 1760), min(int(h * 0.9), 1100), False


def child_size(area: tuple[int, int] | None) -> tuple[int, int]:
    """보고서·사진 창 크기: 화면의 70% (최소 900×640)."""
    w, h = area or (1440, 900)
    return max(900, min(int(w * 0.7), 1400)), max(640, min(int(h * 0.8), 1000))


SPLASH = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#EEF1EC;color:#1F2A24;font-family:"Malgun Gothic",system-ui,sans-serif}
@media (prefers-color-scheme:dark){html,body{background:#151B18;color:#E3E9E4}}
.c{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:18px}
svg{width:88px;height:88px}b{font-size:20px;font-weight:600}span{font-size:13px;opacity:.7}
i{display:block;width:160px;height:3px;border-radius:2px;background:rgba(46,90,69,.18);overflow:hidden;position:relative}
i:after{content:"";position:absolute;inset:0;width:40%;background:#2E5A45;border-radius:2px;animation:m 1.1s ease-in-out infinite}
@keyframes m{0%{transform:translateX(-100%)}100%{transform:translateX(250%)}}
</style></head><body><div class="c">LOGO<b>산림사업 통합</b><i></i><span>프로그램을 준비하는 중입니다</span></div>
<script>(function(){var u="TARGET";function t(){fetch(u.split("/?")[0]+"/api/ping",{mode:"no-cors",cache:"no-store"})
.then(function(){location.replace(u)}).catch(function(){setTimeout(t,80)})}t()})()</script></body></html>"""


def splash_html(target: str) -> str:
    """시작 화면. 내부 서버가 대답하면 스스로 프로그램 화면(target)으로 넘어간다."""
    try:
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        logo = (root / "web" / "logo.svg").read_text(encoding="utf-8")
    except OSError:
        logo = ""
    return SPLASH.replace("LOGO", logo).replace("TARGET", target)


def message(text: str) -> None:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x10)
    else:
        print(text, file=sys.stderr)


def find_chrome() -> str | None:
    """설치된 크롬 exe 경로. 레지스트리(App Paths) → 흔한 설치 위치 순서로 찾는다."""
    if sys.platform != "win32":
        return None
    try:
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe") as k:
                    p = winreg.QueryValue(k, None)
                    if p and os.path.exists(p):
                        return p
            except OSError:
                pass
    except ImportError:
        pass
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
            if os.path.exists(p):
                return p
    return None


def open_external(url: str) -> None:
    if not url.startswith(("http://", "https://")):
        return
    chrome = find_chrome()
    if chrome:
        import subprocess
        try:
            subprocess.Popen([chrome, url], close_fds=True)
            return
        except OSError:
            pass
    import webbrowser
    webbrowser.open(url)


class Api:
    """화면(자바스크립트)에서 부르는 기능: window.pywebview.api.*"""

    def __init__(self, base: str):
        self.base = base

    def open_window(self, path: str, title: str = "") -> None:
        import webview
        url = path if path.startswith("http") else self.base + path
        if url.startswith(self.base):
            w, h = child_size(work_area())
            webview.create_window(title or TITLE, url, width=w, height=h, text_select=True)
        else:  # 나라장터·카카오맵 같은 바깥 주소는 크롬으로 (크롬이 없으면 기본 브라우저)
            open_external(url)

    def version(self) -> str:
        return __version__

    def save_pdf(self, name: str, w_mm: float, h_mm: float) -> dict:
        """지금 화면(인쇄용 모양)을 PDF 로 — 저장 창으로 자리를 고르고 WebView2 의 PrintToPdf 로 바로 씀"""
        import webview
        win = getattr(self, "_win", None) or (webview.windows[0] if webview.windows else None)
        if win is None:
            return {"ok": False, "error": "창을 찾지 못했습니다"}
        name = re.sub(r'[\\/:*?"<>|]+', " ", str(name or "지도.pdf")).strip() or "지도.pdf"
        got = win.create_file_dialog(webview.SAVE_DIALOG, save_filename=name, file_types=("PDF 파일 (*.pdf)",))
        if not got:
            return {"ok": False, "cancel": True}
        path = got if isinstance(got, str) else got[0]
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            return _print_pdf(win, path, float(w_mm), float(h_mm))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e) or e.__class__.__name__}


    def _window(self):
        import webview
        return getattr(self, "_win", None) or (webview.windows[0] if webview.windows else None)

    def save_text(self, name: str, text: str, label: str = "지도 그림", ext: str = "geojson") -> dict:
        """그린 것 저장: 저장 창으로 자리를 고르고 글자(JSON) 파일로 씀"""
        import webview
        win = self._window()
        if win is None:
            return {"ok": False, "error": "창을 찾지 못했습니다"}
        ext = re.sub(r"[^a-z0-9]", "", str(ext).lower()) or "geojson"
        name = re.sub(r'[\\/:*?"<>|]+', " ", str(name or "")).strip() or f"지도그림.{ext}"
        got = win.create_file_dialog(webview.SAVE_DIALOG, save_filename=name, file_types=(f"{label} (*.{ext})", "모든 파일 (*.*)"))
        if not got:
            return {"ok": False, "cancel": True}
        path = with_ext(got if isinstance(got, str) else got[0], ext)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "path": path, "name": os.path.basename(path)}

    def save_url(self, url: str, name: str, ext: str, label: str = "파일") -> dict:
        """GPX·DXF·zip 저장: 프로그램 서버 주소의 파일을 저장 창에서 고른 자리에 (확장자를 꼭 붙임).
        창 안 기본 내려받기는 사용자가 이름을 바꾸면 확장자 없이 저장되던 것"""
        import urllib.parse
        import urllib.request
        import webview
        win = self._window()
        if win is None:
            return {"ok": False, "error": "창을 찾지 못했습니다"}
        ext = re.sub(r"[^a-z0-9]", "", str(ext).lower()) or "bin"
        full = urllib.parse.urljoin(self.base + "/", url)
        if not full.startswith(self.base + "/"):  # 프로그램 자기 서버 것만
            return {"ok": False, "error": "저장할 수 없는 주소입니다"}
        name = re.sub(r'[\\/:*?"<>|]+', " ", str(name or "")).strip() or f"파일.{ext}"
        got = win.create_file_dialog(webview.SAVE_DIALOG, save_filename=name, file_types=(f"{label} (*.{ext})",))
        if not got:
            return {"ok": False, "cancel": True}
        path = with_ext(got if isinstance(got, str) else got[0], ext)
        try:
            with urllib.request.urlopen(full, timeout=120) as r, open(path, "wb") as f:
                shutil.copyfileobj(r, f)
        except OSError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "path": path, "name": os.path.basename(path)}

    def open_text(self, label: str = "지도 그림", exts: str = "geojson;json") -> dict:
        """그린 것 불러오기: 열기 창으로 파일을 골라 글자 그대로 돌려줌 (20MB 까지)"""
        import webview
        win = self._window()
        if win is None:
            return {"ok": False, "error": "창을 찾지 못했습니다"}
        pats = ";".join("*." + re.sub(r"[^a-z0-9]", "", e.lower()) for e in str(exts).split(";") if e.strip())
        got = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False, file_types=(f"{label} ({pats})", "모든 파일 (*.*)"))
        if not got:
            return {"ok": False, "cancel": True}
        path = got if isinstance(got, str) else got[0]
        try:
            if os.path.getsize(path) > 20 * 1024 * 1024:
                return {"ok": False, "error": "파일이 너무 큽니다 (20MB 넘음)"}
            with open(path, encoding="utf-8-sig") as f:
                return {"ok": True, "text": f.read(), "name": os.path.basename(path)}
        except (OSError, UnicodeDecodeError) as e:
            return {"ok": False, "error": str(e)}


def _print_pdf(win, path: str, w_mm: float, h_mm: float, timeout: float = 60) -> dict:
    from System import Action  # pythonnet (pywebview 가 Windows 에서 씀)
    form = win.native
    box: dict = {}

    def start():
        try:
            core = form.browser.webview.CoreWebView2
            ps = core.Environment.CreatePrintSettings()
            ps.PageWidth, ps.PageHeight = w_mm / 25.4, h_mm / 25.4
            ps.MarginTop = ps.MarginBottom = ps.MarginLeft = ps.MarginRight = 0.0
            ps.ShouldPrintBackgrounds = True
            ps.ShouldPrintHeaderAndFooter = False
            box["task"] = core.PrintToPdfAsync(path, ps)
        except Exception as e:  # noqa: BLE001
            box["err"] = e
    form.Invoke(Action(start))
    if "err" in box:
        raise box["err"]
    task = box["task"]
    t0 = time.time()
    while not task.IsCompleted and time.time() - t0 < timeout:
        time.sleep(0.1)
    if not task.IsCompleted:
        return {"ok": False, "error": "PDF 만들기가 너무 오래 걸립니다"}
    if task.IsFaulted:
        return {"ok": False, "error": str(task.Exception)}
    return {"ok": bool(task.Result), "path": path} if task.Result else {"ok": False, "error": "PDF 를 쓰지 못했습니다 (파일이 열려 있는지 확인)"}


def run(headless: bool = False) -> None:
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    threading.Thread(target=_serve, args=(port,), daemon=True).start()
    if headless:  # 빌드 점검용: 창 없이 서버만
        if not _wait(base):
            message("프로그램 내부 서버가 시작되지 않았습니다. 다시 실행해 보세요.")
            sys.exit(1)
        print(base, flush=True)
        while True:
            time.sleep(3600)
    # 창은 바로 띄우고(시작 화면), 내부 서버가 준비되면 프로그램 화면으로 바꾼다.
    # 예전에는 서버가 다 뜰 때까지 아무것도 안 보여 몇 초 동안 멈춘 것처럼 보였다.
    import webview
    webview.settings["ALLOW_DOWNLOADS"] = True          # 저장 링크 → '다른 이름으로 저장' 창
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    if os.environ.get("FOREST_DEBUG_PORT"):  # 빌드 점검용: 창 안 화면에 시험 도구가 붙을 수 있게
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(os.environ["FOREST_DEBUG_PORT"])
    store = CONF / "window"
    store.mkdir(parents=True, exist_ok=True)
    w, h, maxi = window_geometry(work_area())
    target = base + "/?v=" + __version__
    api = Api(base)
    win = webview.create_window(f"{TITLE} {__version__}", html=splash_html(target), js_api=api, width=w, height=h,
                                min_size=(960, 640), maximized=maxi, text_select=True, confirm_close=False,
                                background_color="#EEF1EC")
    api._win = win

    def go():
        # 보통은 시작 화면이 스스로 넘어간다. 혹시 그대로면 여기서 넘긴다
        if _wait(base, 60):
            for _ in range(30):
                time.sleep(0.5)
                try:
                    if (win.get_current_url() or "").startswith(base):
                        return
                except Exception:
                    pass
            win.load_url(target)
        else:
            message("프로그램 내부 서버가 시작되지 않았습니다. 다시 실행해 보세요.")
            win.destroy()
    webview.start(go, private_mode=False, storage_path=str(store), gui="edgechromium" if sys.platform == "win32" else None)
