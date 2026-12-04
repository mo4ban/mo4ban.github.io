"""낙찰 적용 원가계산은 착수계와 똑같이 나와야 한다.

갈말권역 나무주사 (설계 도급액 100,991,000원, 낙찰금액 90,811,000원) 착수계 '사업비원가계산서':
직접비만 0.89636923 배로 줄이고 나머지는 설계서 요율로 다시 계산, 국민건강·국민연금·노인장기요양보험료와
산업안전보건관리비는 원설계금액 그대로, 총원가 82,555,455 + 부가세 8,255,545 = 90,811,000.
"""
import math
from boundary_mark.cost import analyze, award_ratio
from boundary_mark.designbook import CostLine as C, DesignBook, parse_cost


def galmal() -> DesignBook:
    items = [C("직접재료비", 7_986_016, "material"), C("간접재료비", 0, "material", blank=True),
             C("직접노무비", 48_411_768, "labor"), C("간접노무비", 8_907_765, "labor"),
             C("기계경비", 290_994, "expense"), C("산업재해보상보험료", 3_358_924, "expense"),
             C("고용보험료", 659_174, "expense"), C("국민건강보험료", 0, "expense", blank=True),
             C("국민연금보험료", 0, "expense", blank=True), C("노인장기요양보험료", 0, "expense", blank=True),
             C("산업안전보건관리비", 2_016_216, "expense"), C("기타경비", 3_199_971, "expense"),
             C("석면분담금", 3_439, "expense"), C("임금채권부담금", 51_587, "expense"),
             C("일반관리비", 5_990_868, "overhead"), C("이윤", 10_933_605, "profit")]
    assert sum(l.amount for l in items) == 91_810_327
    book = DesignBook(path="x.xlsx", cost=items + [C("부가가치세", 9_181_032, "vat")])
    book.supply, book.vat, book.contract = 91_810_327, 9_181_032, 100_991_000
    return book


def test_award_matches_chakugye():
    book = galmal()
    ratio, _ = award_ratio(book, 90_811_000)
    res = analyze(book, ratio, {}, 90_811_000)
    got = {r["label"]: r["applied"] for r in res["rows"]}
    want = {"직접노무비": 43_394_818, "간접노무비": 7_984_646, "기계경비": 260_838, "산업재해보상보험료": 3_010_836,
            "고용보험료": 590_863, "산업안전보건관리비": 2_016_216, "기타경비": 2_868_356, "석면분담금": 3_082,
            "임금채권부담금": 46_241, "일반관리비": 5_386_745, "이윤": 9_834_396}
    for k, v in want.items():
        assert got[k] == v, k
    assert abs(got["직접재료비"] - 7_158_417) <= 1  # 착수계 7,158,416.94 (설계 금액의 소수점 차이)
    assert res["supply_applied"] == 82_555_455
    assert res["vat_applied"] == 8_255_545
    assert res["contract_applied"] == 90_811_000
    assert abs(res["direct_ratio"] - 0.89636923) < 1e-6


def test_fixed_and_blank_rows_keep_design_amount():
    book = galmal()
    res = analyze(book, *award_ratio(book, 90_811_000)[:1], {}, 90_811_000)
    rows = {r["label"]: r for r in res["rows"]}
    for lab in ("간접재료비", "국민건강보험료", "국민연금보험료", "노인장기요양보험료"):
        assert rows[lab]["blank"] and rows[lab]["applied"] == 0
    assert rows["산업안전보건관리비"]["applied"] == rows["산업안전보건관리비"]["design"]
    assert not rows["산업재해보상보험료"]["blank"]


def test_remainder_goes_to_profit_only():
    """어떤 낙찰금액이든 총원가 + 부가세 = 낙찰금액, 부가세는 총원가 × 10% (버림), 끝수는 이윤에서."""
    book = galmal()
    for target in (90_811_000, 88_000_000, 95_432_000, 100_991_000):
        res = analyze(book, award_ratio(book, target)[0], {}, target)
        assert res["contract_applied"] == target
        assert res["vat_applied"] == res["supply_applied"] // 10


def test_design_amounts_without_award():
    book = galmal()
    res = analyze(book, 1.0, {})
    assert all(r["applied"] == r["design"] for r in res["rows"])
    assert res["contract_applied"] == 91_810_327 + 9_181_032


def test_parse_cost_keeps_blank_rows():
    rows = [["비목", None, None, "금액", "비고"],
            [None, "재료비", "직접재료비", 7_158_416.9, None],
            [None, None, "간접재료비", None, None],
            [None, "노무비", "직접노무비", 43_394_818.9, None],
            [None, "경비", "고용보험료", 590_863, "노무비 * 1.15%"],
            [None, None, "국민건강보험료", None, "원설계금액"],
            [None, None, "산업안전보건관리비", 2_016_216, "원설계금액"],
            [None, None, "소    계", 8_796_432, None],
            ["일반관리비", None, None, 5_386_745, None], ["이윤", None, None, 9_834_396, None],
            ["총원가", None, None, 82_555_455, None], ["부가가치세", None, None, 8_255_545, None]]
    lines, tot = parse_cost(rows)
    blank = [l.label for l in lines if l.blank]
    assert blank == ["간접재료비", "국민건강보험료"]
    assert tot["supply"] == 82_555_455


def test_rate_only_gives_contract_times_rate():
    """낙찰금액 없이 낙찰률만 있으면 도급액 × 낙찰률 에 맞춘다 (직접비에만 곱하면 더 커지므로)."""
    book = galmal()
    res = analyze(book, 0.8992, {})
    assert res["contract_applied"] == int(100_991_000 * 0.8992)
    assert res["direct_ratio"] < 0.8992


def test_warns_when_award_out_of_range():
    book = galmal()
    res = analyze(book, award_ratio(book, 1_000_000)[0], {}, 1_000_000)
    assert res["warning"] and res["contract_applied"] == 1_000_000
    assert not analyze(book, award_ratio(book, 90_811_000)[0], {}, 90_811_000)["warning"]


def test_env_and_guarantee_fee_are_rates_on_direct_cost():
    """환경보전비·건설기계대여금 지급보증서 발급수수료 = (재료비 + 직접노무비 + 산출경비) × 요율 — 내역서에 없는 요율 항목."""
    from boundary_mark.cost import _plan
    book = galmal()
    base = 7_986_016 + 48_411_768 + 290_994
    items = [l for l in book.cost if l.kind != "vat"]
    i = next(n for n, l in enumerate(items) if l.label == "기타경비") + 1
    items[i:i] = [C("환경보전비", math.floor(base * 0.005), "expense"),
                  C("건설기계대여금지급보증서발급수수료", math.floor(base * 0.0017), "expense")]
    roles, rates = _plan(items)
    got = {l.label: (r, rt) for l, r, rt in zip(items, roles, rates)}
    assert got["환경보전비"] == (("rate", "D"), 0.005)
    assert got["건설기계대여금지급보증서발급수수료"] == (("rate", "D"), 0.0017)
