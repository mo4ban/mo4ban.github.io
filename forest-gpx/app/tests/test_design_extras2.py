"""작업공정(예정공정표·소요인원), 투입 장비, 작업방법 중복 압축, 사업명 비교."""
from boundary_mark.design_extras import equipment, notes, works
from boundary_mark.g2b_site import name_score


def test_works_schedule_people_and_items():
    sheets = [
        ("예정공정표", [["예   정   공   정   표"], ["사업기간 :", 40], ["구 분", 50],
                     ["설계서 검토 및 현장확인"], [1, "×", 1], ["경계표시"], [10, "×", 2], ["벌목 및 조재"], [10, "×", 35]]),
        ("공정1", [["남은 양식"], ["엉뚱한 공종"]]),
        ("공종별소요인원산출내역서", [["설계내역소요인원", 373, 7], ["예정공정표 소요 인원\n(1일 평균", "총인원"], [380, 38, 2]]),
        ("총괄 설계내역서", [["구분", "면적(ha)", "금액"], ["공익림가꾸기", 69.26, 57_515_650], ["임내정리", 4.7, 2_154_036],
                       ["소  계", 73.9, 59_669_686]]),
        ("필지별사업내역서(풀베기)", [["신내/1", 3000], ["소나무", 3000]]),
    ]
    w = works(sheets)
    assert [p["name"] for p in w["procs"]] == ["설계서 검토 및 현장확인", "경계표시", "벌목 및 조재"]
    assert w["procs"][2]["people"] == 10 and w["procs"][2]["days"] == 35
    assert w["days"] == 40 and w["total_people"] == 380 and w["daily_people"] == 9.5
    assert [i["name"] for i in w["items"]] == ["공익림가꾸기", "임내정리"]  # 필지별 시트 줄은 빠짐


def test_works_period_from_formula():
    sheets = [("작업기간산출내역서", [["□ 총 소요인원 :", 378.04, "명", "□ 기능인영림단 평균인원 :", 10.0, "명"],
                                   ["(", 378.04, "÷", 10.0, ") + 【{(", 378.04, "÷", 10.0, ") ÷", 5.0, "} x ", 2.0, "】", 53.0, "일"]])]
    w = works(sheets)
    assert w["days"] == 53 and w["team"] == 10 and w["daily_people"] == 7.1


def test_equipment_skips_template_sheets():
    eq = equipment([("Sheet1", [["예초기", "대", 400000]]), ("작업지시", [["엔진톱 사용"]])])
    assert [e["name"] for e in eq] == ["엔진톱(체인톱)"]


def test_notes_collapse_repeats():
    block = [["작업방법 및 주의사항 0. 조림목 생육에 지장을 초래하는 참나무류 및 하층 관목을 제거한다."],
             ["0. 작업전 예초기 상태점검(보호덮개, 날의 상태 등) 및 작업 간 안전거리 유지로 안전사고 주의"],
             ["사업대상지 사업면적(ha) 주요수종 ha당 본수 작업방법 작업장 난이도"]]
    n = notes([("작업지시", block * 6), ("작업지시 (2)", block * 2 + [["⊙ 이 소반은 계곡부 산물을 반드시 반출한다."]])])
    texts = [k["text"] for k in n["key"]]
    assert len(texts) == 3 and not any("사업면적" in t for t in texts)  # 표 머리글은 빠지고 문장은 한 번씩만
    assert texts[0].startswith("조림목 생육에")
    # 둘째 시트는 앞과 같은 줄은 빼고 그 시트에만 있는 줄만
    assert n["sheets"][0]["lines"][0].startswith("조림목 생육에")
    assert n["sheets"][1]["lines"] == ["이 소반은 계곡부 산물을 반드시 반출한다."] and n["sheets"][1]["common"] == 3


def test_name_score():
    p = "2023년 미세먼지저감 공익숲가꾸기사업(1지구)"
    assert name_score(p, "미세먼지저감 공익숲가꾸기(1지구)") >= 0.9
    assert name_score(p, "2023년 미세먼지저감 공익숲가꾸기사업(2지구)") < 0.9
    assert name_score(p, "2023년 큰나무조림사업") < 0.45
