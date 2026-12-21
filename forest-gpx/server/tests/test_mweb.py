"""폰 웹 전체 메뉴 (조회만) — /api/m/..."""
import io
import time

import pytest

from conftest import login


def _design_bytes() -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "원가계산서"
    ws.append(["공사명", "2026 시험 숲가꾸기사업"])
    ws.append([])
    ws.append(["비목", "", "구분", "금액", "구성비", "비고"])
    rows = [("순공사원가", "재료비", "재료비", 1_000_000), ("", "노무비", "직접노무비", 5_000_000),
            ("", "", "간접노무비", 500_000), ("", "", "노무비계", 5_500_000), ("", "경비", "산재보험료", 200_000),
            ("", "", "고용보험료", 50_000), ("", "", "기타경비", 250_000), ("", "", "경비계", 500_000),
            ("", "", "순공사원가계", 7_000_000), ("일반관리비", "", "일반관리비", 420_000), ("이윤", "", "이윤", 580_000),
            ("총원가", "", "총원가", 8_000_000), ("부가가치세", "", "부가가치세", 800_000), ("도급액", "", "도급액", 8_800_000)]
    for a, b, c, amt in rows:
        ws.append([a, b, c, amt, "", ""])
    ws2 = wb.create_sheet("필지조서")
    ws2.append(["소재지", "지번", "지목", "지적면적(㎡)", "사업면적(ha)", "소유자"])
    ws2.append(["시험리", "산12-3", "임", 12000, 0.55, "홍길동"])
    ws2.append(["", "산13", "임", 9000, 0.7, "철원군"])
    ws2.append(["", "산99", "임", 5000, 0.10, "김철수"])
    ws2.append(["합계", "", "", 26000, 1.35, ""])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _project(c, h, **kw):
    body = {"name": "시험 사업", "year": 2026, **kw}
    r = c.post("/api/projects", json=body, headers=h)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _upload(c, h, pid, name, data, kind):
    r = c.post(f"/api/projects/{pid}/files", headers=h, data={"kind": kind}, files={"file": (name, data)})
    assert r.status_code == 200, r.text
    return r.json()


def _wait_done(c, h, pid):
    for _ in range(100):
        r = c.get(f"/api/m/analysis/{pid}", headers=h)
        assert r.status_code == 200, r.text
        j = r.json()
        if j["state"] in ("done", "failed"):
            return j
        time.sleep(0.05)
    raise AssertionError("설계서 읽기가 끝나지 않음")


def test_analysis_needs_login(env):
    c, _ = env
    assert c.get("/api/m/analysis/x").status_code == 401


def test_analysis_without_design_file(env):
    c, _ = env
    h = login(c)
    pid = _project(c, h)
    r = c.get(f"/api/m/analysis/{pid}", headers=h)
    assert r.status_code == 404 and "설계서" in r.json()["detail"]


def test_analysis_reads_design_and_computes_profit(env):
    c, _ = env
    h = login(c)
    pid = _project(c, h, links={"bid": {"amount": "7920000"}})
    _upload(c, h, pid, "설계서.xlsx", _design_bytes(), "설계서")
    j = _wait_done(c, h, pid)
    assert j["state"] == "done", j
    book = j["design"]["book"]
    assert book["project"] == "2026 시험 숲가꾸기사업" and book["contract"] == 8_800_000
    assert [p["jibun"] for p in book["parcels"]] == ["산12-3", "산13", "산99"]
    assert book["parcels"][0]["owner"] == "홍길동"
    assert j["award_amount"] == 7_920_000  # 사업에 연결된 낙찰금액을 기본으로
    r = c.post(f"/api/m/analysis/{pid}/analyze", headers=h,
               json={"award_amount": 7_920_000, "use": {"material": 90, "labor": 80, "expense": 100, "overhead": 0, "profit": 0}})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["supply_applied"] == 7_200_000 and res["spend"] == 5_220_000 and res["profit"] == 1_980_000
    ex = c.get(f"/api/m/analysis/{pid}/extras", headers=h).json()
    assert {"works", "equipment", "notes"} <= set(ex)
    assert c.get(f"/api/m/analysis/{pid}/photos", headers=h).json() == {"photos": []}
    pr = c.get("/api/m/presets", headers=h).json()
    assert "보통" in pr["presets"] and pr["fallback"]


def test_analysis_rereads_when_design_changes(env):
    c, _ = env
    h = login(c)
    pid = _project(c, h)
    f = _upload(c, h, pid, "설계서.xlsx", _design_bytes(), "설계서")
    assert _wait_done(c, h, pid)["state"] == "done"
    c.delete(f"/api/projects/{pid}/files/{f['id']}", headers=h)
    assert c.get(f"/api/m/analysis/{pid}", headers=h).status_code == 404


def test_analysis_photo_name_cannot_escape(env):
    c, _ = env
    h = login(c)
    pid = _project(c, h)
    _upload(c, h, pid, "설계서.xlsx", _design_bytes(), "설계서")
    _wait_done(c, h, pid)
    r = c.get(f"/api/m/analysis/{pid}/photo/..%2F..%2Fapp.db", headers=h)
    assert r.status_code == 404
