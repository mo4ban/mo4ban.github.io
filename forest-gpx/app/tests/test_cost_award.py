"""낙찰금액을 넣으면 적용 도급액이 낙찰금액과 원 단위까지 같아야 한다 (갈말권역 나무주사: 90,811,000원)."""
from boundary_mark.cost import analyze, award_ratio
from boundary_mark.designbook import CostLine, DesignBook


def test_contract_applied_equals_award_amount():
    items = [CostLine("직접재료비", 40_000_000, "material"), CostLine("직접노무비", 30_000_000, "labor"),
             CostLine("경비", 4_885_854, "expense"), CostLine("일반관리비", 5_990_868, "overhead"),
             CostLine("이윤", 10_933_605, "profit")]
    assert sum(l.amount for l in items) == 91_810_327
    book = DesignBook(path="x.xlsx", cost=items + [CostLine("부가가치세", 9_181_032, "vat")])
    book.supply, book.vat, book.contract = 91_810_327, 9_181_032, 100_991_000
    ratio, _ = award_ratio(book, 90_811_000)
    res = analyze(book, ratio, {}, 90_811_000)
    assert res["contract_applied"] == 90_811_000
    assert res["supply_applied"] + res["vat_applied"] == 90_811_000
    assert res["vat_applied"] == res["supply_applied"] * 9_181_032 // 91_810_327  # 부가세는 공급가액에서 계산
    ratio_rows = {r["label"]: r for r in res["rows"]}
    import math
    for lab in ("직접재료비", "직접노무비", "경비", "일반관리비"):  # 이윤 말고는 비율 그대로
        assert ratio_rows[lab]["applied"] == math.floor(ratio_rows[lab]["design"] * ratio)
    # 낙찰금액 없이 낙찰률만 있으면 예전처럼 비율 적용
    res2 = analyze(book, 0.9, {})
    assert res2["contract_applied"] != 90_811_000
