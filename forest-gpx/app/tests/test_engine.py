from decimal import Decimal
from pathlib import Path

import ezdxf
import pytest
from shapely.geometry import box

from boundary_mark import cadastral_check as cc
from boundary_mark.areas import ha_trunc, sums_agree
from boundary_mark.crs import judge, mixed_layers, proj_self_test, to_wgs84
from boundary_mark.dxf_export import verify, write_dxf2007
from boundary_mark.extract import normalize_jibun, read_drawing, select
from boundary_mark.gpx_export import read_gpx_points, safe_filename, write_gpx


# ---------- 면적: ha 둘째 자리 버림 ----------
@pytest.mark.parametrize("m2,ha", [(48250, "4.82"), (48299.999, "4.82"), (48350, "4.83"),
                                   (48199.9999999, "4.82"), (48200, "4.82"), (99.9, "0.00"), (100, "0.01")])
def test_ha_trunc(m2, ha):
    assert ha_trunc(m2) == Decimal(ha)


def test_truncation_difference_is_tolerated():
    ok, diff = sums_agree(48220, [15340, 14840, 18040])  # 4.82 vs 1.53+1.48+1.80=4.81
    assert ok and diff == Decimal("0.01")


# ---------- 지번 정규화 ----------
@pytest.mark.parametrize("s,j", [("산212-1임", "산212-1"), ("산 213-2 임", "산213-2"), ("1192-5 도", "1192-5"),
                                 ("861-122전", "861-122"), ("산241임", "산241"), ("범례", None)])
def test_normalize_jibun(s, j):
    assert normalize_jibun(s) == j


# ---------- 테스트용 도면 ----------
@pytest.fixture
def sample_dxf(tmp_path: Path) -> Path:
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    x0, y0 = 210000.0, 520000.0  # 임의의 시험 좌표
    # 사업 경계: 호(bulge) 포함 구역 1 + 일반 구역 1
    msp.add_lwpolyline([(x0, y0, 0), (x0 + 100, y0, 0.3), (x0 + 100, y0 + 80, 0), (x0, y0 + 80, 0)],
                       format="xyb", close=True, dxfattribs={"layer": "사업대상지 경계"})
    msp.add_lwpolyline([(x0 + 150, y0), (x0 + 170, y0), (x0 + 170, y0 + 20), (x0 + 150, y0 + 20)],
                       close=True, dxfattribs={"layer": "사업대상지 경계"})
    # 도곽(너무 큼) → 제외돼야 함
    msp.add_lwpolyline([(0, 0), (50000, 0), (50000, 50000), (0, 50000)], close=True,
                       dxfattribs={"layer": "사업대상지 경계"})
    # 지적: 경계를 덮는 필지 2개 + 살짝 걸치는 필지 1개
    for (a, b, c, d), t in [((x0 - 10, y0 - 10, x0 + 60, y0 + 90), "산12-3임"),
                            ((x0 + 60, y0 - 10, x0 + 140, y0 + 90), "산13임"),
                            ((x0 + 140, y0 - 10, x0 + 169.9, y0 + 30), "산14임"),
                            ((x0 + 169.9, y0 - 10, x0 + 200, y0 + 30), "1192-5도")]:
        msp.add_lwpolyline([(a, b), (c, b), (c, d), (a, d)], close=True, dxfattribs={"layer": "지적도"})
        msp.add_text(t, dxfattribs={"layer": "지번", "insert": ((a + c) / 2, (b + d) / 2)})
    for t in ("산12-3", "산13", "산14", "산99"):
        msp.add_text(t, dxfattribs={"layer": "대상지적", "insert": (x0 - 500, y0)})
    # 다른 좌표계로 그린 레이어 (Y + 10만)
    msp.add_lwpolyline([(x0, y0 + 100000), (x0 + 10, y0 + 100000), (x0 + 10, y0 + 100010)], close=True,
                       dxfattribs={"layer": "01"})
    p = tmp_path / "sample.dxf"
    doc.saveas(p)
    return p


def test_extract_and_dxf2007_roundtrip(sample_dxf, tmp_path):
    drw = read_drawing(str(sample_dxf))
    assert drw.candidates()[0].name == "사업대상지 경계"
    rings, notes = select(drw, ["사업대상지 경계"])
    assert len(rings) == 2 and any("도곽" in n for n in notes)
    out = write_dxf2007(rings, tmp_path / "out.dxf")
    checks = verify(rings, out)
    assert all(c.ok for c in checks), [c for c in checks if not c.ok]
    assert ezdxf.readfile(out).dxfversion == "AC1021"


def test_jibun_location_check(sample_dxf):
    drw = read_drawing(str(sample_dxf))
    rings, _ = select(drw, ["사업대상지 경계"])
    design = cc.design_jibun_from_drawing(drw, ["대상지적"])
    parcels = cc.parcels_from_drawing(drw, ["지적도"], ["지번"])
    rows = {r.jibun: r for r in cc.compare([r.geom for r in rings], parcels, design)}
    assert rows["산12-3"].verdict == cc.MATCH
    assert rows["산13"].verdict == cc.MATCH
    assert rows["산14"].verdict == cc.MATCH          # 필지 일부만 사업 → 정상
    assert rows["1192-5"].verdict == cc.SLIVER       # 0.1m 폭 걸침
    assert rows["산99"].verdict == cc.MISSING        # 설계 지번인데 경계 없음


def test_crs_judge_and_mixed_layer(sample_dxf):
    ok, _ = proj_self_test()
    assert ok
    # 같은 숫자를 두 좌표계로 보면 약 100km 차이
    a, b = to_wgs84(5174, 210000, 520000), to_wgs84(5186, 210000, 520000)
    assert abs(a[1] - b[1]) > 0.85
    # 사업지 위치 힌트가 5174 해석 쪽에 있으면 5174 로 판정
    r = judge(210000, 520000, hint_lonlat=a)
    assert r.decided and r.epsg == 5174
    # 브이월드 일치율만으로도 판정
    r = judge(210000, 520000, vworld_scores={5174: 0.0, 5186: 1.0})
    assert r.decided and r.epsg == 5186
    # 근거가 없으면 보류
    assert not judge(210000, 520000).decided
    drw = read_drawing(str(sample_dxf))
    assert "01" in mixed_layers({n: li.median_y for n, li in drw.layers.items()}, 520000)


def test_gpx(sample_dxf, tmp_path):
    drw = read_drawing(str(sample_dxf))
    rings, _ = select(drw, ["사업대상지 경계"])
    p = write_gpx([r.track_xy() for r in rings], 5174, "2026 숲가꾸기: 북면지구", tmp_path)
    assert p.name == "2026 숲가꾸기_ 북면지구.gpx"
    segs = read_gpx_points(p)
    assert len(segs) == 2 and all(s[0] == s[-1] for s in segs)
    assert len(segs[0]) > 5  # 호 구간이 점으로 채워짐
    assert write_gpx([rings[1].track_xy()], 5174, "2026 숲가꾸기: 북면지구", tmp_path).name.endswith("(2).gpx")
    assert safe_filename('a/b*c?') == "a_b_c_"


# ---------- 브이월드 응답 해석 (네트워크 없이 모의 응답) ----------
def test_vworld_parse(monkeypatch):
    from boundary_mark import vworld
    from boundary_mark.crs import transformer
    x0, y0 = 210000.0, 520000.0
    fwd = transformer(5174)
    ring = [fwd.transform(x, y) for x, y in [(x0, y0), (x0 + 50, y0), (x0 + 50, y0 + 50), (x0, y0 + 50), (x0, y0)]]
    feats = [{"type": "Feature", "id": "a", "geometry": {"type": "MultiPolygon", "coordinates": [[ring]]},
              "properties": {"pnu": "4278025000202120001", "jibun": "212-1 임", "addr": "시험 주소"}}]
    calls = []

    def fake_get(params):
        calls.append(params)
        return {"features": feats if len(calls) == 1 else [], "total_pages": 1}
    monkeypatch.setattr(vworld, "_get", fake_get)
    monkeypatch.setenv("VWORLD_KEY", "TEST")
    ps = vworld.fetch_parcels((x0 - 10, y0 - 10, x0 + 60, y0 + 60), 5174)
    assert len(ps) == 1 and ps[0].jibun == "산212-1"
    assert abs(ps[0].geom.area - 2500) < 1  # 4326 → 5174 로 되돌린 면적
    assert calls[0]["crs"] == "EPSG:4326" and calls[0]["data"] == "LP_PA_CBND_BUBUN"


# ---------- 도면 지적 ↔ 브이월드 지번 차이, 보고서 ----------
def test_cross_check():
    R = cc.Row
    d = [R("861-122", "861-122전", None, 2911.5, 21300, cc.FOUND), R("861-205", "861-205임", None, 2135.8, 10700, cc.FOUND)]
    v = [R("산116", "산116임", None, 2911.5, 21300, cc.FOUND), R("861-205", "861-205 임", None, 2135.8, 10700, cc.FOUND)]
    msgs = cc.cross_check(d, v)
    assert any("861-122" in m for m in msgs) and any("산116" in m for m in msgs)
    assert cc.cross_check(v, v) == []


def test_pipeline_writes_report(sample_dxf, tmp_path):
    from boundary_mark.pipeline import Job, run
    rep = run(Job(str(sample_dxf), "시험 숲가꾸기", ["사업대상지 경계"], str(tmp_path / "out"), ["지적도"], ["지번"],
                  ["대상지적"], None, 1000, None, 5174, False))
    assert rep["결과"] == "완료" and rep["원도면 대조 통과"]
    html = (tmp_path / "out" / rep["보고서"]).read_text(encoding="utf-8")
    assert "시험 숲가꾸기" in html and "<svg" in html and "위치 불일치" in html  # 산99 설계 지번
    assert (tmp_path / "out" / rep["GPX"]).exists()


# ---------- 해치로 그린 사업구역 (구멍 포함) ----------
def test_hatch_boundary_with_hole(tmp_path):
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    h = msp.add_hatch(dxfattribs={"layer": "_1-0-2-0(일반구역)"})
    h.paths.add_polyline_path([(0, 0), (200, 0), (200, 100), (0, 100)], is_closed=True)
    h.paths.add_polyline_path([(50, 25), (100, 25), (100, 75), (50, 75)], is_closed=True)  # 제외 구멍 50x50
    h.paths.add_polyline_path([(300, 0), (350, 0), (350, 50), (300, 50)], is_closed=True)  # 떨어진 조각
    p = tmp_path / "h.dxf"
    doc.saveas(p)
    drw = read_drawing(str(p))
    rings, _ = select(drw, ["_1-0-2-0(일반구역) (해치)"])
    assert len(rings) == 2
    assert abs(sum(r.area for r in rings) - (20000 - 2500 + 2500)) < 1e-6
    big = max(rings, key=lambda r: r.area)
    assert len(big.holes) == 1 and len(big.tracks()) == 2
    out = write_dxf2007(rings, tmp_path / "h_out.dxf")
    checks = verify(rings, out)
    assert all(c.ok for c in checks), [c for c in checks if not c.ok]


def test_looks_like_jibun_and_scores():
    from boundary_mark.extract import _layer_score, looks_like_jibun
    assert looks_like_jibun("산212-1임") and looks_like_jibun("1192-5 도") and looks_like_jibun("861전")
    assert not looks_like_jibun("1-0-1-0(핵심구역)") and not looks_like_jibun("타권역 사업대상지")
    assert not looks_like_jibun("626000") and not looks_like_jibun("7.00ha")
    assert _layer_score("_타권역사업지") < 0 and _layer_score("CV-GRID-TEXT") < 0


# ---------- GPX 지번 웨이포인트, 표제란 사업명 ----------
def test_waypoints_in_gpx(sample_dxf, tmp_path):
    from boundary_mark.pipeline import Job, run
    job = Job(str(sample_dxf), "웨이포인트 시험", ["사업대상지 경계"], str(tmp_path / "o"), ["지적도"], ["지번"],
              ["대상지적"], None, 1000, None, 5174, False, True)
    rep = run(job)
    gpx = (tmp_path / "o" / rep["GPX"]).read_text(encoding="utf-8")
    assert rep["웨이포인트"] == gpx.count("<wpt") == 3  # 산12-3, 산13, 산14 (100㎡ 미만 걸침 1192-5 제외)
    assert "<name>산12-3임</name>" in gpx


def test_title_candidates(tmp_path):
    doc = ezdxf.new("R2018")
    doc.modelspace().add_text("2026년 ○○군 숲가꾸기사업", dxfattribs={"height": 8})
    doc.modelspace().add_text("사업 제외지", dxfattribs={"height": 8})
    ps = doc.layouts.new("배치1")
    ps.add_mtext("작업종: 예방나무주사")
    ps.add_text("범례")
    p = tmp_path / "t.dxf"
    doc.saveas(p)
    t = read_drawing(str(p)).title_candidates
    assert t[0] == "2026년 ○○군 숲가꾸기사업" and "예방나무주사" in t
    assert "사업 제외지" not in t and "범례" not in t


# ---------- 코드 리뷰 반영 회귀 테스트 ----------
def _vw_parcels_for(geom_5174_rings, epsg):
    """경계와 같은 위치의 가짜 브이월드 필지(5174 에서만 맞음)."""
    from boundary_mark.cadastral_check import Parcel
    if epsg != 5174:
        return []
    return [Parcel("산12-3임", "산12-3", g, "브이월드") for g in geom_5174_rings]


def test_vworld_partial_failure_not_used_for_crs(sample_dxf, tmp_path, monkeypatch):
    from boundary_mark import vworld
    from boundary_mark.pipeline import Job, run
    drw = read_drawing(str(sample_dxf))
    rings, _ = select(drw, ["사업대상지 경계"])

    def fake(bbox, epsg, key=None, domain=None):
        if epsg == 5186:
            raise vworld.VWorldError("시간 초과")
        return _vw_parcels_for([r.geom.buffer(5) for r in rings], epsg)
    monkeypatch.setattr(vworld, "fetch_parcels", fake)
    monkeypatch.setenv("VWORLD_KEY", "TEST")
    rep = run(Job(str(sample_dxf), "부분 실패", ["사업대상지 경계"], str(tmp_path / "o")))
    assert not rep["좌표계"]["확정"]  # 한쪽만 조회됐으면 브이월드 근거로 판정하지 않음
    assert any("EPSG:5186" in w for w in rep["경고"])


def test_forced_epsg_still_compares_with_vworld(sample_dxf, tmp_path, monkeypatch):
    from boundary_mark import vworld
    from boundary_mark.pipeline import Job, run
    drw = read_drawing(str(sample_dxf))
    rings, _ = select(drw, ["사업대상지 경계"])
    calls = []

    def fake(bbox, epsg, key=None, domain=None):
        calls.append(epsg)
        return _vw_parcels_for([r.geom.buffer(5) for r in rings], epsg)
    monkeypatch.setattr(vworld, "fetch_parcels", fake)
    monkeypatch.setenv("VWORLD_KEY", "TEST")
    rep = run(Job(str(sample_dxf), "강제 좌표계", ["사업대상지 경계"], str(tmp_path / "o"), force_epsg=5174))
    assert calls == [5174] and rep["지번표"].get("브이월드")


def test_gpx_hole_track_named_as_exclusion(tmp_path):
    from boundary_mark.pipeline import Job, run
    doc = ezdxf.new("R2018")
    h = doc.modelspace().add_hatch(dxfattribs={"layer": "구역"})
    h.paths.add_polyline_path([(210000, 520000), (210200, 520000), (210200, 520100), (210000, 520100)], is_closed=True)
    h.paths.add_polyline_path([(210050, 520025), (210100, 520025), (210100, 520075), (210050, 520075)], is_closed=True)
    p = tmp_path / "h.dxf"
    doc.saveas(p)
    rep = run(Job(str(p), "구멍 시험", ["구역 (해치)"], str(tmp_path / "o"), force_epsg=5174, use_vworld=False))
    gpx = (tmp_path / "o" / rep["GPX"]).read_text(encoding="utf-8")
    assert rep["GPX 트랙"] == 2 and "구멍 시험_구역1_제외1" in gpx and "구멍 시험_구역2" not in gpx


def test_downloads_need_a_finished_check(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from boundary_mark import server
    server.JOBS["x1"] = {"id": "x1", "folder": str(tmp_path), "status": "ready"}
    c = TestClient(server.app)
    assert c.get("/api/jobs/x1/zip").status_code == 404
    assert c.get("/api/jobs/x1/file/requirements.txt").status_code == 404
