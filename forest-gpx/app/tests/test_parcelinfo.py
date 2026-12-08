"""필지정보통합조회: 브이월드 응답 모형으로 합치기·면적·소유구분·실패 처리 확인."""
import pytest

from boundary_mark import parcelinfo as P
from boundary_mark.vworld import VWorldError

PNU = "4278025326200120000"
SQ = {"type": "Polygon", "coordinates": [[[127.0, 38.0], [127.002, 38.0], [127.002, 38.0018], [127.0, 38.0018], [127.0, 38.0]]]}


@pytest.fixture(autouse=True)
def no_real_forest(monkeypatch):
    """PC 에 넣어 둔 산림기능구분도 파일·산림청 서버를 건드리지 않게 (이 PC 에 파일이 있으면 결과가 달라졌음)"""
    from boundary_mark import fgis_info, forestfn
    monkeypatch.setattr(forestfn, "lookup_ex", lambda g: ([], False))
    asked = []
    monkeypatch.setattr(fgis_info, "functions", lambda g: asked.append("fn") or [{"main": "수원함양림", "sub": "", "pct": 100}])
    monkeypatch.setattr(fgis_info, "stands", lambda g: asked.append("stand") or [{"수종": "소나무", "pct": 100}])
    P._cache.clear()
    P._partial.clear()
    yield asked
    P._cache.clear()
    P._partial.clear()


def ok(result):
    return {"response": {"status": "OK", "result": result}}


def fake(fail=(), found=True, calls=None):
    def f(url, params):
        if calls is not None:
            calls.append(url)
        name = url.rsplit("/", 1)[-1]
        if name in fail:
            raise VWorldError("브이월드 응답 403")
        if url == P.DATA:
            feats = [{"id": PNU, "geometry": SQ, "properties": {"pnu": PNU, "jibun": "12 임", "addr": "강원특별자치도 철원군 갈말읍 문혜리 산 12"}}] if found else []
            return ok({"featureCollection": {"features": feats}})
        if url == P.SEARCH:
            items = [{"id": PNU, "point": {"x": "127.001", "y": "38.0009"},
                      "address": {"zipcode": "24046", "parcel": "강원특별자치도 철원군 갈말읍 문혜리 산12"}}] if found else []
            return ok({"items": items}) if found else {"response": {"status": "NOT_FOUND"}}
        if name == "getLandCharacteristics":
            return {"landCharacteristicss": {"field": [{"stdrYear": "2024", "lndpclAr": "31000", "lndcgrCodeNm": "임야"},
                                                       {"stdrYear": "2025", "lndpclAr": "32150", "lndcgrCodeNm": "임야"}]}}
        if name == "getPossessionAttr":
            return {"possessions": {"field": [{"posesnSeCodeNm": "국유지", "nationInsttSeCodeNm": "산림청", "lastUpdtDt": "2025-01-01"}]}}
        if name == "getLandUseAttr":
            return {"landUses": {"field": [{"prposAreaDstrcCodeNm": "보전산지"}, {"prposAreaDstrcCodeNm": "농림지역"},
                                           {"prposAreaDstrcCodeNm": "보전산지"}]}}
        if url == P.ADDRESS:
            return ok([{"zipcode": "24046", "text": "강원특별자치도 철원군 갈말읍 문혜리 산12"}])
        raise AssertionError(url)
    return f


@pytest.fixture(autouse=True)
def clear_cache():
    P._cache.clear()


def test_area_text():
    assert P.area_text(32150) == {"m2": 32150, "ha": "3.2150", "pyeong": 9725}


def test_owner_kind():
    assert P.owner_kind("국유지", "임야") == "국유림"
    assert P.owner_kind("군유지", "임야") == "공유림"
    assert P.owner_kind("개인", "임야") == "사유림"
    assert P.owner_kind("법인", "전") == "사유지"
    assert P.owner_kind("", "임야") == ""


def test_san_label():
    assert P.jibun_label(PNU, "12 임") == "산12"
    assert P.jibun_label("4278025326100120000", "12-3대") == "12-3"


def test_lookup_point_merges_everything():
    r = P.lookup_point(127.001, 38.0009, fake())
    assert r["jibun"] == "산12" and r["zipcode"] == "24046" and r["jimok"] == "임야"
    assert r["area"] == {"m2": 32150, "ha": "3.2150", "pyeong": 9725, "src": "공부"}  # 최신 해
    assert r["owner"] == {"kind": "국유림", "raw": "국유지", "agency": "산림청", "share": ""}
    assert r["forest"] == ["보전산지"] and r["failed"] == []


def test_partial_failure():
    r = P.lookup_point(127.001, 38.0009, fake(fail=("getLandCharacteristics", "getPossessionAttr")))
    assert set(r["failed"]) == {"토지특성", "토지소유"}
    assert r["owner"] is None and r["zipcode"] == "24046"
    assert r["area"]["src"] == "경계로 계산" and 34800 < r["area"]["m2"] < 35400  # 0.002° × 0.0018° @38° ≈ 175.6m × 199.8m


def test_search_not_found():
    assert P.search("문혜리 산99", fake(found=False)) is None
    assert P.search("  ", fake()) is None


def test_search_found():
    r = P.search("문혜리  산12", fake())
    assert r["pnu"] == PNU and r["query"] == "문혜리 산12" and r["addr"].endswith("산12")


def test_cache_hit():
    calls = []
    P.lookup_point(127.001, 38.0009, fake(calls=calls))
    n = len(calls)
    P.lookup_point(127.0012, 38.001, fake(calls=calls))
    assert len(calls) == n + 1  # 두 번째는 점 조회만


def test_no_key(monkeypatch):
    monkeypatch.setattr(P, "load_key", lambda: (None, ""))
    with pytest.raises(VWorldError, match="설정"):
        P.lookup_point(127.0, 38.0)


def test_export_dxf(tmp_path):
    import ezdxf
    from shapely.geometry import box

    from boundary_mark.cadastral_check import Parcel
    from boundary_mark.crs import transformer
    sel = [{"pnu": PNU, "jibun": "산12", "geometry": SQ}]
    t = transformer(4326, 5186)
    x0, y0 = t.transform(127.0, 38.0)
    asked = {}

    def near(bounds, epsg):
        asked["epsg"], asked["bounds"] = epsg, bounds
        return [Parcel("13임", "13", box(x0 - 40, y0, x0 - 1, y0 + 50), "브이월드"),     # 반경 100m 안
                Parcel("14임", "14", box(x0 - 400, y0, x0 - 300, y0 + 50), "브이월드"),  # 밖
                Parcel("산12", "산12", box(x0 + 1, y0 + 1, x0 + 100, y0 + 100), "브이월드")]  # 선택 필지 자신
    data, epsg, n = P.export_dxf(sel, 100, near)
    assert epsg == 5186 and asked["epsg"] == 5186 and n == 1
    assert asked["bounds"][0] == pytest.approx(x0 - 100, abs=0.01)
    f = tmp_path / "a.dxf"
    f.write_bytes(data)
    doc = ezdxf.readfile(f)
    assert doc.dxfversion == "AC1021"
    msp = doc.modelspace()
    assert len(msp.query('LWPOLYLINE[layer=="선택필지"]')) == 1
    assert len(msp.query('LWPOLYLINE[layer=="주변필지"]')) == 1
    assert len(msp.query('LWPOLYLINE[layer=="반경"]')) == 1
    assert sorted(e.dxf.text for e in msp.query("TEXT")) == ["13", "산12"]
    assert all(e.dxf.style == "굴림체" for e in msp.query("TEXT"))
    st = doc.styles.get("굴림체")
    assert st.dxf.font == "gulim.ttc" and st.get_extended_font_data()[0] == "굴림체"
    assert doc.styles.get("Standard").dxf.font == "gulim.ttc"
    pts = msp.query('LWPOLYLINE[layer=="선택필지"]')[0].get_points("xy")
    assert pts[0] == pytest.approx((x0, y0), abs=0.01)


def test_export_dxf_rejects_bad_radius():
    with pytest.raises(VWorldError, match="반경"):
        P.export_dxf([{"pnu": PNU, "geometry": SQ}], 70, lambda b, e: [])
    assert P.tm_epsg(125.5) == 5185 and P.tm_epsg(129.2) == 5187


def test_dxf_name():
    one = [{"name": "문혜리 산12", "jibun": "산12"}]
    assert P.dxf_name(one, 5186, 50) == "문혜리 산12 반경50미터-5186.dxf"
    assert P.dxf_name(one + [{"name": "문혜리 산13"}, {"name": "x"}], 5186, 100) == "문혜리 산12 외2필지 반경100미터-5186.dxf"


def test_dxf_endpoint(monkeypatch):
    from urllib.parse import unquote

    from fastapi.testclient import TestClient

    from boundary_mark import server, vworld
    monkeypatch.setattr(vworld, "fetch_parcels", lambda bounds, epsg: [])
    c = TestClient(server.app)
    r = c.post("/api/parcel/dxf", json={"radius": 100, "parcels": [{"pnu": PNU, "name": "문혜리 산12", "jibun": "산12", "geometry": SQ},
                                                                    {"pnu": "x", "name": "문혜리 산13", "geometry": SQ}]})
    assert r.status_code == 200 and r.headers["x-near-count"] == "0"
    assert unquote(r.headers["content-disposition"].split("''")[1]) == "문혜리 산12 외1필지 반경100미터-5186.dxf"
    assert c.post("/api/parcel/dxf", json={"radius": 70, "parcels": [{"geometry": SQ}]}).status_code == 400


def test_export_selected_only():
    import io

    import ezdxf
    data, epsg, n = P.export_dxf([{"pnu": PNU, "jibun": "산12", "geometry": SQ}], 0, lambda b, e: 1 / 0)
    doc = ezdxf.read(io.StringIO(data.decode("utf-8")))
    msp = doc.modelspace()
    assert n == 0 and len(msp.query('LWPOLYLINE[layer=="선택필지"]')) == 1 and not msp.query('LWPOLYLINE[layer=="반경"]')
    assert P.dxf_name([{"name": "문혜리 산12"}], 5186, 0) == "문혜리 산12-5186.dxf"


def test_export_xlsx():
    import io

    import openpyxl
    ps = [{"name": "문혜리 산12", "pnu": PNU, "addr": "강원 … 산12", "zipcode": "24046", "jimok": "임야",
           "area": {"m2": 32150, "ha": "3.2150", "pyeong": 9725, "src": "공부"}, "forest": ["보전산지", "공익용산지"],
           "stand": [{"수종": "자작나무", "임상": "활엽수림", "영급": "1영급", "경급": "치수", "밀도": "소", "pct": 74}, {"수종": "소나무", "pct": 26}],
           "forest_fn": [{"main": "수원함양림", "sub": "산지재해방지림", "pct": 70}, {"main": "산지재해방지림", "sub": "", "pct": 30}],
           "owner": {"kind": "국유림", "agency": "산림청"}, "failed": []},
          {"name": "문혜리 산14-2", "pnu": "4278025326200140002", "area": {"m2": 9620, "ha": "0.9620", "pyeong": 2910, "src": "공부"},
           "owner": None, "failed": ["토지소유"]}]
    ws = openpyxl.load_workbook(io.BytesIO(P.export_xlsx(ps)))["필지정보"]
    assert ws["A1"].value == "필지정보 조회" and ws["A2"].value.startswith("2필지 · 합계 4.1770 ha")
    assert [c.value for c in ws[4]] == list(P.XLSX_COLS)
    assert [c.value for c in ws[5]][1:] == ["문혜리 산12", "강원 … 산12", "24046", "임야", 32150, 3.215, 9725, "공부",
                                         "수원함양림 70% (부: 산지재해방지림), 산지재해방지림 30%", "보전산지, 공익용산지",
                                         "자작나무 74% (활엽수림·1영급·치수·소), 소나무 26%", "국유림", "산림청", PNU]
    assert ws.cell(6, 13).value == "조회 실패"
    assert [ws.cell(7, c).value for c in (1, 6, 7, 8)] == ["합계", 41770, 4.177, 12635]
    assert P.xlsx_name(ps) == "문혜리 산12 외1필지 필지정보.xlsx"


def test_basic_then_detail():
    calls = []
    b = P.basic_search("문혜리 산12", fake(calls=calls))
    assert b["loaded"] is False and b["zipcode"] == "24046" and b["geometry"] == SQ
    assert not any("ned" in c for c in calls)  # 빠른 조회는 상세 API를 부르지 않음
    d = P.detail(b["pnu"], *b["point"], b["geometry"], fake())
    assert d["loaded"] and d["owner"]["kind"] == "국유림" and d["area"]["ha"] == "3.2150"
    assert d["forest_pending"] is True  # 임야 → 나무지도는 뒤이어 (산림청 정보조회는 상세에서 하지 않음)
    assert P.basic_point(127.001, 38.0009, fake())["loaded"] is False  # 산림 정보까지 오기 전엔 기억하지 않음
    f = P.forest(b["pnu"])
    assert f["stand"] == [{"수종": "소나무", "pct": 100}] and f["forest_pending"] is False and "forest_fn" not in f
    again = P.basic_point(127.001, 38.0009, fake())
    assert again["loaded"] and again["owner"]["kind"] == "국유림" and again["stand"][0]["수종"] == "소나무"  # 다 오면 캐시에서 바로
    assert "forest_pending" not in again and "forest_need" not in again


def test_detail_without_forest_need_is_cached_at_once(monkeypatch, no_real_forest):
    """임야가 아니고 산림기능 파일에 자료가 있으면 산림청에 묻지 않고 바로 기억"""
    def f(url, params):
        r = fake()(url, params)
        if url.endswith("getLandCharacteristics"):
            return {"landCharacteristicss": {"field": [{"stdrYear": "2025", "lndpclAr": "500", "lndcgrCodeNm": "전"}]}}
        return r
    d = P.detail(PNU, 127.001, 38.0009, SQ, f)
    assert d["forest_pending"] is False and "forest_need" not in d and no_real_forest == []
    assert PNU in P._cache


def test_forest_asks_both_in_parallel_when_needed(monkeypatch, no_real_forest):
    from boundary_mark import forestfn
    monkeypatch.setattr(forestfn, "lookup_ex", lambda g: (None, False))  # PC 에 파일 없음 → 산림기능도 산림청에
    d = P.detail(PNU, 127.001, 38.0009, SQ, fake())
    assert d["forest_pending"] and d["forest_need"] == {"fn": True, "stand": True}
    f = P.forest(PNU)
    assert sorted(no_real_forest) == ["fn", "stand"] and f["forest_fn"][0]["main"] == "수원함양림" and f["forest_fn_src"]


def test_forest_without_saved_detail_uses_jimok():
    """서버를 다시 켜서 기다리던 상세가 없어도 화면이 보낸 도형·지목으로 물음"""
    f = P.forest(PNU, SQ, "임야")
    assert f["stand"] and f["forest_fn"] and f["errors"] == {}


def _uses(*names):
    return {"landUses": {"field": [{"prposAreaDstrcCodeNm": n} for n in names]}}


def test_forest_kind_semi_preserved():
    """임야에 보전산지(임업용·공익용) 기록이 없으면 준보전산지 (산지관리법 제4조)"""
    feat = {"properties": {"pnu": PNU}, "geometry": SQ}
    lc = {"landCharacteristicss": {"field": [{"stdrYear": "2026", "lndcgrCodeNm": "임야", "lndpclAr": "58250",
                                              "prposArea1Nm": "농림지역", "prposArea2Nm": "생산관리지역"}]}}
    # 잠곡리 산138 실제 응답 모양: 토지이용계획에 제한보호구역만 (용도지역도 빠짐) → 추정
    r = P.build(feat, {"토지특성": lc, "토지이용계획": _uses("제한보호구역(전방지역:25km)")}, 127.4, 38.1)
    assert r["forest"] == ["준보전산지"] and r["forest_guess"] is True and r["zone"] == "농림지역, 생산관리지역"
    r = P.build(feat, {"토지특성": lc, "토지이용계획": _uses("농림지역", "가축사육제한구역")}, 127.4, 38.1)
    assert r["forest"] == ["준보전산지"] and r["forest_guess"] is False
    r = P.build(feat, {"토지특성": lc, "토지이용계획": _uses("보전산지", "임업용산지", "농림지역")}, 127.4, 38.1)
    assert r["forest"] == ["보전산지", "임업용산지"]
    r = P.build(feat, {"토지특성": lc, "토지이용계획": {"error": "403"}}, 127.4, 38.1)
    assert r["forest"] == [] and "토지이용계획" in r["failed"]
    lc2 = {"landCharacteristicss": {"field": [{"stdrYear": "2026", "lndcgrCodeNm": "전"}]}}
    assert P.build(feat, {"토지특성": lc2, "토지이용계획": _uses("농림지역")}, 127.4, 38.1)["forest"] == []
