"""착수계 읽기 (가짜 자료)"""
import datetime as dt
import io
import struct
import zipfile

import pytest

from boundary_mark import startdoc

LINES = [
    "착 수 계",
    "감독공무원 경유확인", "소 속 가나엔지니어링", "성 명 홍 길 동 (인)",
    "1. 사 업 명 : 2026년 산불예방숲가꾸기 시험-1권역",
    "2. 위 치 : 근남면 잠곡리 산1-1임 외 3필지",
    "3. 사 업 면 적 : 산불예방숲가꾸기 10.5ha",
    "4. 계 약 금 액 : 일금 일억이백만 원정(102,000,000원)",
    "5. 계 약 일 자 : 2026년 11월 11일",
    "6. 착 수 일 자 : 2026년 11월 13일",
    "7. 완 료 예 정 일 : 2027년 01월 01일",
    "상기와 같이 착수하였기에 착수계를 제출합니다.",
    "붙임 1. 작업계획서 1부",
    "2026년 11월 13일",
    "위 계약자",
    "주 소 : 강원특별자치도 철원군 갈말읍 시험로 1",
    "상 호 : ㈜ 가 나 다",
    "대 표 자 : 홍 길 동 (인)",
    "철원군수 귀하",
]


def test_parse_lines_sample_form():
    r = startdoc.parse_lines(LINES)
    assert r["name"] == "2026년 산불예방숲가꾸기 시험-1권역"
    assert r["year"] == 2026
    assert r["client"] == "철원군"
    assert r["region"] == "철원군 근남면 잠곡리 산1-1임 외 3필지"  # 위치에 군이 없으면 발주처의 군
    assert (r["contract_date"], r["start_date"], r["end_date"]) == ("2026-11-11", "2026-11-13", "2027-01-01")
    assert r["amount"] == 102000000
    assert r["contractor"] == "㈜가나다"
    assert "계약금액: 102,000,000원" in r["memo"] and "위치" not in r["memo"]


def test_period_and_other_labels():
    r = startdoc.parse_lines(["공 사 명: 숲가꾸기 사업", "사업위치: 강원 화천군 상서면 일원",
                              "사업기간: 2025. 3. 5. ~ 2025. 11. 30.", "수 신 : 북부지방산림청장"])
    assert r["name"] == "숲가꾸기 사업" and r["year"] == 2025
    assert (r["start_date"], r["end_date"]) == ("2025-03-05", "2025-11-30")
    assert r["region"] == "화천군 상서면 일원"  # 도 이름은 뺌
    assert r["client"] == "북부지방산림청"


def test_label_must_end_at_boundary():
    # '위치도'는 '위치' 이름표가 아님
    r = startdoc.parse_lines(["위치도 첨부", "사업명 : 가"])
    assert r["location"] == ""


def test_dates_and_amounts():
    assert startdoc.parse_date("2026-3-5") == "2026-03-05"
    assert startdoc.parse_date("2026.13.40") == ""
    assert startdoc.parse_amount("일금 (12,345,000원)") == 12345000
    assert startdoc.parse_amount("2026년") is None


def test_xlsx_cells_with_date_values():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["1.", "사업명", ":", "2026년 숲가꾸기"])
    ws.append(["2.", "착수일자", ":", dt.datetime(2026, 4, 1)])
    ws.append(["3.", "준공예정일", ":", dt.datetime(2026, 9, 30)])
    ws.append(["양구군수 귀하"])
    b = io.BytesIO()
    wb.save(b)
    r = startdoc.read("착수계.xlsx", b.getvalue())
    assert r["name"] == "2026년 숲가꾸기"
    assert (r["start_date"], r["end_date"]) == ("2026-04-01", "2026-09-30")
    assert r["client"] == "양구군"


def test_pdf_text():
    pytest.importorskip("reportlab")
    from pathlib import Path
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    font = next((p for p in ("/usr/share/fonts/truetype/nanum/NanumGothic.ttf", "C:/Windows/Fonts/malgun.ttf") if Path(p).exists()), None)
    if not font:
        pytest.skip("한글 글꼴 없음")
    pdfmetrics.registerFont(TTFont("KR", font))
    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.setFont("KR", 10)
    y = 780
    for t in LINES:
        c.drawString(60, y, t)
        y -= 20
    c.save()
    r = startdoc.read("착수계.pdf", b.getvalue())
    assert r["name"] == "2026년 산불예방숲가꾸기 시험-1권역"
    assert r["end_date"] == "2027-01-01" and r["client"] == "철원군"


def test_hwpx():
    sec = ('<?xml version="1.0"?><hs:sec xmlns:hs="s" xmlns:hp="p">' +
           "".join(f'<hp:p><hp:run><hp:t>{t}</hp:t></hp:run></hp:p>' for t in LINES) + "</hs:sec>")
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("Contents/section0.xml", sec)
    r = startdoc.read("착수계.hwpx", b.getvalue())
    assert r["amount"] == 102000000 and r["region"] == "철원군 근남면 잠곡리 산1-1임 외 3필지"


def _rec(tag, body):
    return struct.pack("<I", tag | (len(body) << 20)) + body


def test_hwp_record_text():
    # 문단 글자 + 탭(8칸 조정 문자) + 다른 레코드
    tab = struct.pack("<H", 9) + b"\0" * 14
    body = "사 업 명".encode("utf-16-le") + tab + ": 시험 사업".encode("utf-16-le")
    raw = _rec(66, b"\0" * 10) + _rec(67, body) + _rec(67, "철원군수 귀하".encode("utf-16-le"))
    lines = startdoc.hwp_records_text(raw)
    assert lines == ["사 업 명\t: 시험 사업", "철원군수 귀하"]
    assert startdoc.parse_lines(lines)["name"] == "시험 사업"


def test_unreadable_files():
    with pytest.raises(startdoc.StartDocError, match="사진"):
        startdoc.read("a.jpg", b"x")
    with pytest.raises(startdoc.StartDocError, match="엑셀"):
        startdoc.read("a.txt", b"x")
    with pytest.raises(startdoc.StartDocError):
        startdoc.read("a.hwp", b"not ole")


def test_endpoint():
    from fastapi.testclient import TestClient
    from boundary_mark import server
    c = TestClient(server.app)
    sec = "".join(f"<hp:p><hp:t>{t}</hp:t></hp:p>" for t in LINES)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("Contents/section0.xml", sec)
    r = c.post("/api/biz/parse-start", files={"file": ("착수계.hwpx", b.getvalue())})
    assert r.status_code == 200 and r.json()["year"] == 2026
    r = c.post("/api/biz/parse-start", files={"file": ("a.png", b"x")})
    assert r.status_code == 400 and "사진" in r.json()["detail"]


def test_xlsx_unit_cell_not_in_name_and_no_contract_date_as_start():
    """옆 칸 '(단위: 원)'은 사업명에 안 붙음. 착수일이 없으면 계약일을 시작일로 쓰지 않음"""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["1.", "사 업 명", ":", "2026년 산불예방숲가꾸기 시험-1권역", None, "(단위 : 원)"])
    ws.append(["2.", "계약일자", ":", "2026. 11. 11."])
    ws.append(["3.", "준공일", ":", "2027. 1. 1."])
    b = io.BytesIO()
    wb.save(b)
    r = startdoc.read("착수계.xlsx", b.getvalue())
    assert r["name"] == "2026년 산불예방숲가꾸기 시험-1권역"
    assert r["start_date"] == "" and r["end_date"] == "2027-01-01"


def test_unit_text_removed_from_pdf_line():
    r = startdoc.parse_lines(["사업명 : 숲가꾸기 (단위: 원)"])
    assert r["name"] == "숲가꾸기"


def test_pdf_labels_and_values_stored_apart():
    """한글에서 만든 PDF처럼 이름표를 먼저 다 쓰고 값은 글자마다 따로 쓴 PDF (저장 순서로 읽으면 섞임)"""
    pytest.importorskip("reportlab")
    from pathlib import Path
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas
    font = next((p for p in ("/usr/share/fonts/truetype/nanum/NanumGothic.ttf", "C:/Windows/Fonts/malgun.ttf") if Path(p).exists()), None)
    if not font:
        pytest.skip("한글 글꼴 없음")
    pdfmetrics.registerFont(TTFont("KR", font))
    items = [("2.  위            치", ": 근남면 잠곡리 산1-1임 외 3필지"), ("4.  계 약 금 액", ": 일금 (102,000,000원)"),
             ("6.  착 수 일 자", ": 2026년 11월 13일"), ("7.  완 료 예 정 일", ": 2027년 01월 01일")]
    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.setFont("KR", 10)
    c.drawString(60, 640, "1.  사    업    명 : 2026년 시험 사업")
    for i, (lab, _) in enumerate(items, 1):
        c.drawString(60, 640 - 28 * i, lab)
    for i, (_, val) in enumerate(items, 1):
        x = 150
        for ch in val:
            c.drawString(x, 640 - 28 * i, ch)
            x += pdfmetrics.stringWidth(ch, "KR", 10) + 0.3
    c.drawString(60, 400, "철원군수 귀하")
    c.save()
    r = startdoc.read("착수계.pdf", b.getvalue())
    assert r["region"] == "철원군 근남면 잠곡리 산1-1임 외 3필지"
    assert (r["start_date"], r["end_date"], r["amount"]) == ("2026-11-13", "2027-01-01", 102000000)
