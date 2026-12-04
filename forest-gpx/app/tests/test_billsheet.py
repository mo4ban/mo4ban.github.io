"""설계서 내역서 시트 읽기 + 낙찰 적용 (설계 × 직접비 적용 비율, 원 미만 버림)."""
import openpyxl

from boundary_mark.billsheet import applied, bills, parse_bill
from boundary_mark.cost import analyze, award_ratio, export_xlsx
from tests.test_cost_award import galmal

# 내역서: 임반 | 소반 | 수종 | 작업종 | 면적 | 단위 | 계(단가·금액) | 직접노무비 | 재료비 | 경비
NAEYEOK = [
    ["설 계 내 역 서"],
    ["임반", "소반", "수종", "작업종", "면적거리", "단위", "계", None, "직접노무비", None, "재료비", None, "경비", None],
    [None, None, None, None, None, None, "단가", "금액", "단가", "금액", "단가", "금액", "단가", "금액"],
    ["총계", None, None, "산불예방 숲가꾸기", 15.46, "ha", None, 93_820_839, None, 80_000_000, None, 3_820_839, None, 10_000_000],
    ["소계", None, None, "솎아베기", 15.46, "ha", None, 50_000_000, None, 45_000_000, None, 2_000_000, None, 3_000_000],
    ["1", "1-0", "활엽수", "솎아베기", 10.0000000001, "ha", 3_000_000, 30_000_000, 2_700_000, 27_000_000, 100_000, 1_000_000, 200_000, 2_000_000],
    ["1", "2-0", "활엽수", "솎아베기", "#N/A", "ha", "#N/A", "#N/A", "#N/A", "#N/A", "#N/A", "#N/A", "#N/A", "#N/A"],
    ["설 계 내 역 서"],  # 쪽마다 다시 찍힌 제목·머리
    ["임반", "소반", "수종", "작업종", "면적거리", "단위", "계", None, "직접노무비", None, "재료비", None, "경비", None],
    ["2", "1-0", "침엽수", "솎아베기", 5.46, "ha", 3_663_003, 20_000_000, 3_296_703, 18_000_000, 183_150, 1_000_000, 183_150, 1_000_000],
    ["", "", "", "", "", "", None, 0, None, 0, None, 0, None, 0],
]

# 총괄설계내역서: 계 머리가 두 칸에 걸쳐 있고 단가·금액 줄이 없음
CHONGGWAL = [
    ["총 괄 설 계 내 역 서"],
    ["구분", "면적(ha)", "노 무 비", None, "재 료 비", None, "기계경비", None, "계", None, "비 고"],
    [None, None, "ha당단가", "금  액", "ha당단가", "금  액", "ha당단가", "금  액"],
    ["[산물수집]"],
    ["조림", 2.6, 1_081_280, 2_811_328, 3_405_000, 8_853_000, 15_081, 39_213, None, 11_703_541],
    ["소  계", 2.6, None, 2_811_328, None, 8_853_000, None, 39_213, None, 11_703_541],
    ["2. 관급자재대", None, None, None, None, None, None, None, None, 1_000_000],
    ["묘목", None, None, None, None, None, None, None, None, 1_000_000],
    ["합   계", 2.6, None, 2_811_328, None, 8_853_000, None, 39_213, None, 11_703_541],
    ["※ 임내정리 면적은 숲가꾸기 면적에 포함"],
]


def test_parse_naeyeok():
    b = parse_bill(NAEYEOK)
    assert b["left"] == ["임반", "소반", "수종", "작업종", "면적거리", "단위"]
    assert [g["key"] for g in b["groups"]] == ["total", "labor", "material", "expense"]
    assert all(g["unit"] for g in b["groups"])
    rows = b["rows"]
    assert [r["type"] for r in rows] == ["sub", "sub", "item", "item"]  # #N/A 줄·반복 머리·빈 줄은 빠짐
    assert rows[0]["texts"][3] == "산불예방 숲가꾸기" and rows[0]["money"]["total"]["amount"] == 93_820_839
    assert rows[2]["texts"][4] == "10"  # 엑셀 소수 찌꺼기 정리
    assert rows[3]["money"]["labor"] == {"unit": 3_296_703, "amount": 18_000_000}


def test_parse_chonggwal_merged_total_and_govt():
    b = parse_bill(CHONGGWAL)
    assert [g["key"] for g in b["groups"]] == ["labor", "material", "expense", "total"]  # 시트 순서 그대로
    assert [g["unit"] for g in b["groups"]] == [True, True, True, False]
    assert b["has_note"]
    rows = b["rows"]
    assert rows[0]["type"] == "sec" and rows[0]["label"] == "[산물수집]"
    assert rows[1]["money"]["total"]["amount"] == 11_703_541  # 머리 '계'는 8번 칸, 값은 9번 칸
    govt = [r for r in rows if r["govt"]]
    assert [r["label"] for r in govt] == ["2. 관급자재대", "묘목"]
    assert rows[-1]["label"].replace(" ", "") == "합계" and not rows[-1]["govt"]


def test_sheet_choice_order():
    rows = NAEYEOK
    sheets = [("공종별소요인원산출내역서", rows), ("필지별내역서", rows), ("숲가꾸기내역서", rows),
              ("총괄설계내역서", CHONGGWAL), ("설계내역서 (2)", rows), ("17.설계내역서", rows), ("작업지시", rows)]
    b = bills(sheets)
    assert [s["sheet"] for s in b["sheets"]] == ["17.설계내역서", "총괄설계내역서", "숲가꾸기내역서"]
    assert b["default"] == "17.설계내역서"
    assert b["sheets"][0]["total"] == 93_820_839
    assert bills([("총괄설계내역서", CHONGGWAL), ("숲가꾸기내역서", rows)])["default"] == "총괄설계내역서"
    assert bills([("원가계산서", rows)])["sheets"] == []


def test_applied_floor_and_export(tmp_path):
    book = galmal()
    ratio, note = award_ratio(book, 90_811_000)
    res = analyze(book, ratio, {}, 90_811_000)
    k = res["direct_ratio"]
    # 착수계 설계내역서: 직접노무비 48,411,768 × 0.89636923 = 43,394,818.9 → 43,394,818 (원가계산서와 같은 값)
    assert applied(48_411_768, k) == 43_394_818
    assert applied(None, k) is None
    out = export_xlsx(book, res, note, tmp_path / "x.xlsx", bill=bills([("설계내역서", NAEYEOK)]))
    wb = openpyxl.load_workbook(out)
    ws = wb["낙찰적용_설계내역서"]
    vals = [[c.value for c in r] for r in ws.iter_rows(min_row=5)]
    assert vals[0][7] == applied(93_820_839, k)
    assert vals[2][6] == applied(3_000_000, k)


def test_labor_pct_shared_with_cost_sheet(tmp_path):
    from boundary_mark.billsheet import labor_label, labor_pct
    book = galmal()
    assert labor_label(book.cost) == "직접노무비"
    assert labor_pct(book.cost, {"labor": 85}) == 85
    assert labor_pct(book.cost, {"labor": 85, "직접노무비": 80}) == 80
    ratio, note = award_ratio(book, 90_811_000)
    res = analyze(book, ratio, {"labor": 85, "직접노무비": 90}, 90_811_000)
    out = export_xlsx(book, res, note, tmp_path / "x.xlsx", bill=bills([("설계내역서", NAEYEOK)]))
    ws = openpyxl.load_workbook(out)["낙찰적용_설계내역서"]
    assert ws.cell(3, 11).value == "투입 노무비 (90%)"
    assert [ws.cell(4, c).value for c in (11, 12)] == ["투입 단가", "투입 금액"]
    k = res["direct_ratio"]
    assert ws.cell(5, 12).value == applied(80_000_000, k) * 90 // 100
    assert ws.cell(7, 11).value == applied(2_700_000, k) * 90 // 100  # 단가에도 투입률
    assert bills([("설계내역서", NAEYEOK)])["sheets"][0]["totals"]["labor"] == 80_000_000
