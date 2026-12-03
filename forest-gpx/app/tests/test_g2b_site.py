"""나라장터 홈페이지 검색: 사용자가 크롬에서 복사해 준 실제 요청과 같은지."""
import json
from datetime import datetime

from boundary_mark import g2b_site

# 2026-12-03 사용자가 나라장터 입찰공고목록에서 업종 1475 + 참가제한지역 강원특별자치도 철원군으로 검색할 때 보낸 요청
REAL = json.loads('{"dlBidPbancLstM":{"untyBidPbancNo":"","bidPbancNo":"","bidPbancOrd":"","prcmBsneUntyNoOrd":"","prcmBsneSeCd":"0000 조070001 조070002 조070003 조070004 조070005 민079999","bidPbancNm":"","pbancPstgDt":"","ldocNoVal":"","bidPrspPrce":"","ctrtDmndRcptNo":"","dmstcOvrsSeCd":"","pbancKndCd":"공440002","ctrtTyCd":"","bidCtrtMthdCd":"","scsbdMthdCd":"","fromBidDt":"20261104","toBidDt":"20261203","minBidPrspPrce":"","maxBidPrspPrce":"","bsneAllYn":"Y","frcpYn":"Y","rsrvYn":"Y","laseYn":"Y","untyGrpGb":"","dmstNm":"","pbancPicNm":"","odnLmtLgdngCd":"5178000000","odnLmtLgdngNm":"강원특별자치도 철원군","intpCd":"1475","intpNm":"산림사업법인(숲가꾸기 및 병해충방제)","dtlsPrnmNo":"","dtlsPrnmNm":"","slprRcptDdlnYn":"","lcrtTyCd":"","isMas":"","isElpdt":"","oderInstUntyGrpNo":"","instSearchRangeYn":"","esdacYn":"","infoSysCd":"정010029","contxtSeCd":"콘010006","bidDateType":"R","brcoOrgnCd":"","deptOrgnCd":"","isShop":"","srchTy":"0","cangParmVal":"","currentPage":"","recordCountPerPage":"10","startIndex":1,"endIndex":10}}')


def test_payload_matches_real_site_request():
    rgn = g2b_site.find_region("철원군")
    p = g2b_site._payload("", "20261104", "20261203", rgn, "1475", 1)["dlBidPbancLstM"]
    real = dict(REAL["dlBidPbancLstM"])
    for k in ("recordCountPerPage", "endIndex"):  # 한 쪽에 100건씩 받는 것만 다름
        real.pop(k); p.pop(k)
    assert p == real


def test_regions():
    assert g2b_site.find_region("강원특별자치도 철원군")["code"] == "5178000000"
    assert g2b_site.find_region("강원 고성군")["code"] == "5182000000"
    assert g2b_site.find_region("전북특별자치도")["code"] == "5200000000"
    assert g2b_site.find_region("대구광역시 군위군")["code"] == "2772000000"


def test_search_parses_rows_and_pages(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    sent = []

    def post(op, body):
        sent.append(body["dlBidPbancLstM"])
        if body["dlBidPbancLstM"]["startIndex"] > 1:
            return {"result": []}
        return {"ErrorCode": 0, "ErrorMsg": "", "result": [  # 2026-12-03 빌드 서버에서 실제로 받은 모양
            {"bidPbancUntyNoOrd": "R26BK01874859-000", "bidPbancNm": "2026년 산불예방숲가꾸기&#40;신철원외 1개소&#41;",
             "oderInstUntyGrpNm": "강원특별자치도 철원군", "dmstNm": "강원특별자치도 철원군", "prcmBsneSeCdNm": "공사",
             "pbancPstgDt": "2026/12/02 18:20&lt;br/&gt;&#40;2026/12/08 11:00&#41;", "prspPrce": 92681818},
            {"bidPbancUntyNoOrd": "R26BK01864298-000", "bidPbancNm": "놀이터 행사 대행용역",
             "oderInstUntyGrpNm": "강원특별자치도 철원군", "prcmBsneSeCdNm": "일반용역", "pbancPstgDt": "2026/11/30 10:19"},
        ] * 50}
    monkeypatch.setattr(g2b_site, "_post", post)
    res = g2b_site.search("", 30, "강원특별자치도 철원군", "1475", ("cnstwk",), now=datetime(2026, 12, 3), opener=object())
    assert [b["bid_no"] for b in res["bids"]] == ["R26BK01874859"]
    b = res["bids"][0]
    assert b["presmpt"] == 92681818 and b["kind"] == "공사" and b["name"] == "2026년 산불예방숲가꾸기(신철원외 1개소)"
    assert b["posted"] == "2026/12/02 18:20" and b["close"] == "2026/12/08 11:00"
    assert sent[0]["odnLmtLgdngCd"] == "5178000000" and sent[0]["intpCd"] == "1475" and len(sent) == 2
