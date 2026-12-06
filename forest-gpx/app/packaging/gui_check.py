"""빌드 점검: 실제 exe 창(WebView2)을 띄우고, 설계서 엑셀 여러 개를 '설계서 열기'로 넣어 본다.
WebView2 원격 디버깅 포트로 창 안 화면에 붙어(Playwright connect_over_cdp) 사람이 누르는 것처럼 시험한다."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import openpyxl
from playwright.sync_api import sync_playwright

exe = next(Path("dist").rglob("*.exe"))
tmp = Path(tempfile.mkdtemp())


def book(name, cost=True, parcels=True):
    wb = openpyxl.Workbook()
    ws = wb.active
    if cost:
        ws.title = "원가계산서"
        ws.append(["공사명", "2026 시험 숲가꾸기사업"]); ws.append([]); ws.append(["비목", "", "구분", "금액"])
        for a, b, c, amt in [("순공사원가", "재료비", "재료비", 1_000_000), ("", "노무비", "직접노무비", 5_000_000),
                             ("", "", "간접노무비", 500_000), ("", "", "노무비계", 5_500_000), ("", "경비", "산재보험료", 200_000),
                             ("", "", "기타경비", 300_000), ("", "", "경비계", 500_000), ("일반관리비", "", "일반관리비", 420_000),
                             ("이윤", "", "이윤", 580_000), ("총원가", "", "총원가", 8_000_000), ("부가가치세", "", "부가가치세", 800_000),
                             ("도급액", "", "도급액", 8_800_000)]:
            ws.append([a, b, c, amt])
        ws = wb.create_sheet("필지조서") if parcels else None
    elif parcels:
        ws.title = "필지조서"
    if ws is not None and parcels:
        ws.append(["소재지", "지번", "지목", "지적면적(㎡)", "사업면적(ha)"])
        ws.append(["시험리", "산12-3", "임", 12000, 0.55]); ws.append(["", "산13", "임", 9000, 0.7])
    p = tmp / name
    wb.save(p)
    return str(p)


files = [book("00.설계서(원가).xlsx", parcels=False), book("01.필지별내역서.xlsx", cost=False), book("02.기타 시트.xlsx")]
env = dict(os.environ, BOUNDARY_MARK_DEBUG_PORT="9333")
proc = subprocess.Popen([str(exe)], env=env)
ok = False
try:
    with sync_playwright() as pw:
        for _ in range(60):
            try:
                br = pw.chromium.connect_over_cdp("http://127.0.0.1:9333")
                break
            except Exception:
                time.sleep(1)
        else:
            raise SystemExit("WebView2 디버깅 포트에 붙지 못했습니다")
        page = None
        import json as _json
        import urllib.request as _ur
        targets = []
        for i in range(90):  # 빌드 서버가 느리면 창이 늦게 뜬다
            # 창이 처음엔 시작 화면(about:blank)이고 곧 프로그램 화면으로 넘어간다.
            # WebView2 가 직접 알려 주는 페이지 목록으로 넘어갔는지 보고, 넘어갔으면 다시 붙는다 (처음 붙은 연결이 옛 주소를 들고 있을 수 있음)
            try:
                targets = _json.loads(_ur.urlopen("http://127.0.0.1:9333/json", timeout=3).read())
            except Exception:
                targets = []
            pages = [p for c in br.contexts for p in c.pages if p.url.startswith("http://127.0.0.1")]
            if pages:
                page = pages[0]; break
            if any(t.get("url", "").startswith("http://127.0.0.1") for t in targets) and i % 3 == 2:
                try:
                    br.close()
                except Exception:
                    pass
                br = pw.chromium.connect_over_cdp("http://127.0.0.1:9333")
            time.sleep(1)
        if page is None:
            raise SystemExit("프로그램 화면을 90초 안에 찾지 못했습니다: " + ", ".join(p.url for c in br.contexts for p in c.pages)
                             + " | WebView2 페이지 목록: " + ", ".join(t.get("type", "") + " " + t.get("url", "") for t in targets))
        logs = []
        page.on("console", lambda m: logs.append(f"{m.type}: {m.text}"))
        page.on("pageerror", lambda e: logs.append(f"pageerror: {e}"))
        page.wait_for_selector(".home", timeout=30000)
        page.evaluate("location.hash = '#/analysis'")
        page.wait_for_selector("#pickDesign", timeout=15000)
        page.set_input_files("#designInput", files)
        try:
            page.wait_for_selector("table.atable", timeout=90000)
            ok = True
        except Exception as e:
            print("표가 안 나옴:", e)
        print("toast:", page.text_content("#toast"))
        print("aFile:", page.text_content("#aFile"))
        print("content:", (page.text_content("#acontent") or "")[:500])
        print("logs:", logs)
        page.screenshot(path="gui_check.png")
        # 2) 프로그램을 켜자마자 홈 화면에 엑셀 여러 개를 끌어다 놓기
        import base64
        page.evaluate("location.hash = '#/'; location.reload()")
        page.wait_for_selector(".home:not([hidden])", timeout=30000)
        blobs = [{"name": Path(f).name, "b64": base64.b64encode(Path(f).read_bytes()).decode()} for f in files]
        page.evaluate("""(fs) => {
            const dt = new DataTransfer();
            fs.forEach((f) => { const b = Uint8Array.from(atob(f.b64), (c) => c.charCodeAt(0));
              dt.items.add(new File([b], f.name, { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })); });
            const t = document.querySelector('.home');
            t.dispatchEvent(new DragEvent('dragover', { dataTransfer: dt, bubbles: true, cancelable: true }));
            t.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
        }""", blobs)
        try:
            page.wait_for_selector("table.atable", timeout=90000)
            print("홈 화면에 끌어다 놓기: 통과", page.text_content("#toast"))
        except Exception as e:
            ok = False
            print("홈 화면에 끌어다 놓기 실패:", e, page.text_content("#toast"), page.url)
        page.screenshot(path="gui_check_drop.png")
finally:
    proc.kill()
    for log in (Path.home() / ".산림사업 통합" / "오류기록.txt",
                Path.home() / ".boundary_mark" / "오류기록.txt"):
        if log.exists():
            print("오류기록:", log.read_text(encoding="utf-8"))
sys.exit(0 if ok else 1)
