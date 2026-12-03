from datetime import datetime

from boundary_mark import koneps


def _fake(calls):
    def call(base, op, params, key):
        calls.append((base, op, dict(params)))
        if "BidPublicInfoService02" in base and "PPSSrch02" in op:
            if params["pageNo"] > 1 or "Servc" in op:
                return {"response": {"header": {"resultCode": "03"}, "body": {}}}
            items = [{"bidNtceNo": "R26BK0001", "bidNtceOrd": "000", "bidNtceNm": "2026 숲가꾸기 갈말지구", "ntceInsttNm": "강원특별자치도 철원군",
                      "bidNtceDt": "2026-11-20 10:00:00", "bidClseDt": "2026-11-27 10:00:00", "presmptPrce": "125000000"},
                     {"bidNtceNo": "R26BK0001", "bidNtceOrd": "001", "bidNtceNm": "2026 숲가꾸기 갈말지구(정정)", "ntceInsttNm": "강원특별자치도 철원군",
                      "bidNtceDt": "2026-11-21 10:00:00", "bidClseDt": "2026-11-28 10:00:00", "presmptPrce": "125000000"}]
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": items, "totalCount": 2}}}
        if "ScsbidInfoService" in base and "Cnstwk" in op and params["pageNo"] == 1 and params["inqryBgnDt"].startswith("2026112"):
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": {
                "bidNtceNo": "R26BK0001", "bidNtceNm": "2026 숲가꾸기 갈말지구", "bidwinnrNm": "○○산림",
                "sucsfbidAmt": "110000000", "sucsfbidRate": "87.745", "prtcptCnum": "54", "rlOpengDt": "2026-11-28 11:00:00"}}, "totalCount": 1}}}
        return {"response": {"header": {"resultCode": "03"}, "body": {}}}
    return call


def test_search_bids_windows_latest_ord_and_award(monkeypatch):
    calls = []
    monkeypatch.setattr(koneps, "_call", _fake(calls))
    res = koneps.search_bids("숲가꾸기", 30, key="k", now=datetime(2026, 12, 3, 10, 0))
    assert res["windows"] == 5 and "02" in res["base"]
    assert len(res["bids"]) == 1
    b = res["bids"][0]
    assert b["bid_ord"] == "001" and b["presmpt"] == 125000000
    assert b["award"]["rate"] == 87.745 and b["award"]["participants"] == 54
    bid_calls = [c for c in calls if "BidPublic" in c[0]]
    assert all(c[2]["bidNtceNm"] == "숲가꾸기" and c[2]["inqryDiv"] == 1 for c in bid_calls)
    # 7일 넘는 구간으로 묻지 않는다
    for _, _, p in bid_calls:
        a, b2 = datetime.strptime(p["inqryBgnDt"], "%Y%m%d%H%M"), datetime.strptime(p["inqryEndDt"], "%Y%m%d%H%M")
        assert (b2 - a).days < 7


def test_search_bids_falls_back_to_old_api(monkeypatch):
    def call(base, op, params, key):
        if base.endswith("02"):
            raise koneps.KonepsError("조달청 API 응답 404")
        return {"response": {"header": {"resultCode": "03"}, "body": {}}}
    monkeypatch.setattr(koneps, "_call", call)
    res = koneps.search_bids("조림", 7, key="k2", now=datetime(2026, 12, 3))
    assert res["bids"] == [] and not res["base"].endswith("02")


def test_industry_param(monkeypatch):
    seen = []
    def call(base, op, params, key):
        seen.append(dict(params))
        return {"response": {"header": {"resultCode": "03"}, "body": {}}}
    monkeypatch.setattr(koneps, "_call", call)
    koneps.search_bids("", 7, ("cnstwk",), key="k3", now=datetime(2026, 12, 3), industry="4993", with_awards=False)
    koneps.search_bids("", 7, ("cnstwk",), key="k4", now=datetime(2026, 12, 3), industry="숲가꾸기및병해충방제업", with_awards=False)
    assert seen[0]["indstrytyCd"] == "4993" and any(x.get("indstrytyNm") == "숲가꾸기및병해충방제업" for x in seen)


def test_awards_only_when_notice_service_not_approved(monkeypatch):
    def call(base, op, params, key):
        if "BidPublic" in base:
            raise koneps.KonepsError("조달청 API 응답 403: 서비스키가 '입찰공고정보서비스'에 승인되지 않았습니다.")
        if params["pageNo"] == 1 and params["inqryEndDt"].startswith("202612"):
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": [
                {"bidNtceNo": "R26BK9", "bidNtceNm": "숲가꾸기 시험", "bidwinnrNm": "가나산림", "sucsfbidAmt": "1000", "sucsfbidRate": "87.7", "rlOpengDt": "2026-12-01 11:00"}], "totalCount": 1}}}
        return {"response": {"header": {"resultCode": "03"}, "body": {}}}
    monkeypatch.setattr(koneps, "_call", call)
    r = koneps.search_bids("숲가꾸기", 7, ("cnstwk",), key="k5", now=datetime(2026, 12, 3))
    assert r["notice_error"] and r["bids"][0]["award"]["winner"] == "가나산림"


def test_award_key_separate(tmp_path, monkeypatch):
    from boundary_mark import koneps
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("KONEPS_KEY", raising=False); monkeypatch.delenv("KONEPS_AWARD_KEY", raising=False)
    koneps.save_key("BIDKEY")
    assert koneps.load_award_key() == "BIDKEY" and not koneps.has_own_award_key()
    koneps.save_award_key("AWDKEY")
    assert koneps.load_key() == "BIDKEY" and koneps.load_award_key() == "AWDKEY" and koneps.has_own_award_key()


def test_region_and_industry_filtered_on_pc(tmp_path, monkeypatch):
    """공사 검색이 업종코드를 못 받아 0건이면 업종 빼고 받은 뒤, 철원 지역·1475 면허 제한으로 PC 에서 거른다."""
    from datetime import datetime

    from boundary_mark import koneps
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    koneps._CACHE.clear()
    bids = [
        {"bidNtceNo": "A1", "bidNtceOrd": "000", "bidNtceNm": "동송 숲가꾸기", "ntceInsttNm": "강원특별자치도 철원군", "bidNtceDt": "2026-11-20"},
        {"bidNtceNo": "A2", "bidNtceNm": "화천 숲가꾸기", "ntceInsttNm": "강원특별자치도 화천군", "bidNtceDt": "2026-11-21"},
        {"bidNtceNo": "A3", "bidNtceNm": "산림청 사업", "ntceInsttNm": "북부지방산림청", "bidNtceDt": "2026-11-22"},
        {"bidNtceNo": "A4", "bidNtceNm": "철원 건축", "ntceInsttNm": "강원특별자치도 철원군", "bidNtceDt": "2026-11-22"},
    ]
    rgn = {"A2": "강원특별자치도 화천군", "A3": "강원특별자치도 철원군"}
    lic = {"A1": "숲가꾸기및병해충방제업/1475", "A3": "숲가꾸기및병해충방제업(1475)", "A4": "건축공사업/0001"}

    def call(base, op, params, key):
        def ok(items):
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": items, "totalCount": len(items)}}}
        if "PrtcptPsblRgn" in op:
            return ok([{"prtcptPsblRgnNm": rgn.get(params["bidNtceNo"], "")}])
        if "LicenseLimit" in op:
            return ok([{"lcnsLmtNm": lic.get(params["bidNtceNo"], "")}])
        if "indstrytyCd" in params or params["pageNo"] > 1 or not params["inqryEndDt"].startswith("202612"):
            return {"response": {"header": {"resultCode": "03"}, "body": {}}}
        return ok(bids)
    monkeypatch.setattr(koneps, "_call", call)
    res = koneps.search_bids("", 7, ("cnstwk",), region="강원특별자치도 철원군", key="k9", industry="1475",
                             now=datetime(2026, 12, 3), with_awards=False)
    assert sorted(b["bid_no"] for b in res["bids"]) == ["A1", "A3"]
    assert any("업종 빼고" in s for s in res["steps"])
    assert koneps._region_stem("강원특별자치도 철원군") == "철원" and koneps._region_stem("철원군") == "철원"


def test_cnstwk_industry_fallback_per_kind(tmp_path, monkeypatch):
    """용역은 업종코드로 나오는데 공사는 0건일 때, 공사만 업종 빼고 받아 철원·면허로 거른다 (실제 나라장터 사례)."""
    from datetime import datetime

    from boundary_mark import koneps
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    koneps._CACHE.clear()
    servc = [{"bidNtceNo": f"S{i}", "bidNtceNm": "다른 지역 용역", "ntceInsttNm": "경상북도 봉화군"} for i in range(42)]
    cn = [{"bidNtceNo": "R26BK01874859", "bidNtceOrd": "000", "bidNtceNm": "2026년 산불예방숲가꾸기(신철원외 1개소)",
           "ntceInsttNm": "강원특별자치도 철원군", "dminsttNm": "강원특별자치도 철원군"},
          {"bidNtceNo": "X1", "bidNtceNm": "철원 도로", "ntceInsttNm": "강원특별자치도 철원군"},
          {"bidNtceNo": "X2", "bidNtceNm": "화천 사업", "ntceInsttNm": "강원특별자치도 화천군"}]
    lic = {"R26BK01874859": "산림사업법인(숲가꾸기 및 병해충방제)", "X1": "토목공사업"}

    def call(base, op, params, key):
        ok = lambda items: {"response": {"header": {"resultCode": "00"}, "body": {"items": items, "totalCount": len(items)}}}
        if "LicenseLimit" in op:
            return ok([{"lcnsLmtNm": lic.get(params["bidNtceNo"], "")}])
        if "PrtcptPsblRgn" in op:
            return ok([{"prtcptPsblRgnNm": "경상북도"}])
        if params["pageNo"] > 1 or not params["inqryEndDt"].startswith("202612"):
            return {"response": {"header": {"resultCode": "03"}, "body": {}}}
        if "Servc" in op:
            return ok(servc if "indstrytyCd" in params else [])
        if "indstrytyCd" in params:
            return ok([])
        seen_org.append(params.get("ntceInsttNm"))
        return ok(cn)
    seen_org = []
    monkeypatch.setattr(koneps, "_call", call)
    res = koneps.search_bids("", 7, ("cnstwk", "servc"), region="철원군", key="kA", industry="1475",
                             now=datetime(2026, 12, 3), with_awards=False)
    assert [b["bid_no"] for b in res["bids"]] == ["R26BK01874859"], res["steps"]
    assert seen_org and all(o == "철원군" for o in seen_org)  # 전국을 다 받지 않고 공고기관으로 좁힘


def test_too_long_window_error_07_is_split_not_old_api(tmp_path, monkeypatch):
    """새 주소(02)가 7일 구간에 07 입력범위값 초과를 주면, 옛 주소(11월 자료에서 멈춤)로 넘어가지 않고 구간을 나눠 다시 묻는다."""
    from datetime import datetime

    from boundary_mark import koneps
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("USERPROFILE", str(tmp_path))
    koneps._CACHE.clear(); koneps.SPAN.update(limit=None)
    monkeypatch.setattr(koneps, "WINDOW_DAYS", 7)
    calls = []

    def call(base, op, params, key):
        calls.append(base)
        if not base.endswith("02"):
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": [{"bidNtceNo": "OLD", "bidNtceNm": "옛 자료"}], "totalCount": 1}}}
        b = datetime.strptime(params["inqryBgnDt"], "%Y%m%d%H%M"); e = datetime.strptime(params["inqryEndDt"], "%Y%m%d%H%M")
        if (e - b).total_seconds() >= 6.5 * 86400:
            err = koneps.KonepsError("조달청 API 오류 07: 입력범위값 초과 에러"); err.code = "07"; raise err
        if b <= datetime(2026, 12, 2, 18, 20) <= e and "Cnstwk" in op:
            it = {"bidNtceNo": "R26BK01874859", "bidNtceNm": "2026년 산불예방숲가꾸기(신철원외 1개소)",
                  "ntceInsttNm": "강원특별자치도 철원군", "bidNtceDt": "2026-12-02 18:20:00"}
            return {"response": {"header": {"resultCode": "00"}, "body": {"items": [it], "totalCount": 1}}}
        return {"response": {"header": {"resultCode": "03"}, "body": {}}}
    monkeypatch.setattr(koneps, "_call", call)
    res = koneps.search_bids("", 30, ("cnstwk",), region="철원군", key="kB", industry="1475",
                             now=datetime(2026, 12, 3, 10, 0), with_awards=False)
    assert [b["bid_no"] for b in res["bids"]] == ["R26BK01874859"], res["steps"]
    assert all(c.endswith("02") for c in calls) and len(calls) < 20
    assert any("나눠 물었습니다" in s for s in res["steps"])
