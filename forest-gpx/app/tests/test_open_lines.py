"""경계추출: 열린 선(운재로 등)도 고를 수 있게 — 전체 레이어 목록, GPX·DXF 에 선으로 (면적에는 안 넣음)"""
import re
import ezdxf
import pytest

from forest_suite.extract import read_drawing, select_lines
from forest_suite.pipeline import Job, run

X0, Y0 = 210000.0, 520000.0


@pytest.fixture()
def road_dxf(tmp_path):
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    doc.layers.add("c-사업대상지")
    doc.layers.add("c-운재로")
    doc.layers.add("글자만")
    msp.add_lwpolyline([(X0, Y0), (X0 + 100, Y0), (X0 + 100, Y0 + 80), (X0, Y0 + 80)], close=True,
                       dxfattribs={"layer": "c-사업대상지"})
    # 운재로: 너비 3m 열린 선 2개 (하나는 경계 밖으로 나감) + LINE 하나
    msp.add_lwpolyline([(X0 + 10, Y0 + 10), (X0 + 60, Y0 + 40), (X0 + 160, Y0 + 40)], dxfattribs={"layer": "c-운재로", "const_width": 3})
    msp.add_lwpolyline([(X0 + 20, Y0 + 70), (X0 + 20, Y0 + 120)], dxfattribs={"layer": "c-운재로"})
    msp.add_line((X0 - 50, Y0), (X0, Y0 + 5), dxfattribs={"layer": "c-운재로"})
    msp.add_text("메모", dxfattribs={"layer": "글자만", "insert": (X0, Y0)})
    p = tmp_path / "road.dxf"
    doc.saveas(p)
    return p


def test_open_lines_read(road_dxf):
    drw = read_drawing(str(road_dxf))
    li = drw.layers["c-운재로"]
    assert li.rings == [] and len(li.lines) == 3
    assert li.lines[0].pts[0] == pytest.approx((X0 + 10, Y0 + 10))
    lines = select_lines(drw, ["c-사업대상지", "c-운재로"])
    assert len(lines) == 3 and all(ln.layer == "c-운재로" for ln in lines)


def test_all_layers_listed(road_dxf):
    from forest_suite.server import _suggest
    lay = {l["name"]: l for l in _suggest(read_drawing(str(road_dxf)))["layers"]}
    assert lay["c-운재로"]["lines"] == 3 and lay["c-운재로"]["rings"] == 0
    assert "글자만" in lay and lay["글자만"]["lines"] == 0


def test_pipeline_lines_in_gpx_and_dxf_not_area(road_dxf, tmp_path):
    from forest_suite.pipeline import Job, run
    rep = run(Job(str(road_dxf), "운재로 시험", ["c-사업대상지", "c-운재로"], str(tmp_path / "o"), force_epsg=5174,
                  use_vworld=False))
    assert rep["결과"] == "완료", rep
    assert rep["경계"]["사업면적"] == "0.80ha"  # 선은 면적에 안 넣음
    assert rep["경계"]["선 수"] == 3
    assert rep["GPX 트랙"] == 4
    gpx = (tmp_path / "o" / rep["GPX"]).read_text(encoding="utf-8")
    assert "운재로 시험_c-운재로_선1" in gpx
    doc = ezdxf.readfile(tmp_path / "o" / rep["DXF"])
    opened = [e for e in doc.modelspace().query("LWPOLYLINE") if not e.closed]
    assert len(opened) == 3
    assert rep["원도면 대조 통과"]


def test_preview_returns_lines(road_dxf):
    from fastapi.testclient import TestClient

    from forest_suite import server
    server.JOBS["t1"] = {"drawing": read_drawing(str(road_dxf)), "folder": "."}
    r = TestClient(server.app).post("/api/jobs/t1/preview", json={"boundary": ["c-운재로"], "epsg": 5174})
    d = r.json()
    assert len(d["lines"]) == 3 and d["lines"][0]["layer"] == "c-운재로"
    assert len(d["geo"]["lines"]) == 3


def test_same_note_once_with_count(tmp_path):
    """같은 경고(도곽 등 여러 개)는 한 줄로, 개수만 붙임"""
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    for k in range(3):
        msp.add_lwpolyline([(0, 0), (90000, 0), (90000, 90000), (0, 90000)], close=True, dxfattribs={"layer": "L"})
    msp.add_lwpolyline([(X0, Y0), (X0 + 10, Y0), (X0 + 10, Y0 + 10)], close=True, dxfattribs={"layer": "L"})
    p = tmp_path / "f.dxf"
    doc.saveas(p)
    from forest_suite.extract import select
    _r, notes = select(read_drawing(str(p)), ["L"])
    assert len([n for n in notes if "도곽" in n]) == 1 and "(3개)" in notes[0]


def test_gpx_open_line_not_closed():
    """열린 선은 GPX 에서 끝점을 첫 점에 잇지 않는다 (MapSource 에서 엉뚱한 직선이 생기던 것)"""
    from forest_suite.gpx_export import to_gpx
    ring = [(X0, Y0), (X0 + 100, Y0), (X0 + 100, Y0 + 80)]
    line = [(X0, Y0), (X0 + 50, Y0 + 50), (X0 + 120, Y0 + 60)]
    g = to_gpx([("구역1", ring), ("c-운재로_선1", line, False)], 5174, "p")
    segs = g.split("<trkseg>")[1:]
    assert segs[0].count("<trkpt") == 4      # 면: 첫 점으로 닫음
    assert segs[1].count("<trkpt") == 3      # 선: 그대로


def test_pipeline_gpx_lines_open(road_dxf, tmp_path):
    out = tmp_path / "o"
    rep = run(Job(str(road_dxf), "운재로 시험", ["c-사업대상지", "c-운재로"], out, force_epsg=5174, use_vworld=False))
    g = (out / rep["GPX"]).read_text(encoding="utf-8")
    seg = g.split("운재로 시험_c-운재로_선1</name><trkseg>")[1].split("</trkseg>")[0]
    pts = re.findall(r'lat="([\d.]+)" lon="([\d.]+)"', seg)
    assert pts[0] != pts[-1]


def test_save_path_gets_extension():
    from forest_suite.desktop import with_ext
    assert with_ext("C:/a/신철원 작업로포함", "gpx") == "C:/a/신철원 작업로포함.gpx"
    assert with_ext("C:/a/면적 2.5ha", "gpx") == "C:/a/면적 2.5ha.gpx"   # 이름에 점이 있어도
    assert with_ext("C:/a/b.GPX", "gpx") == "C:/a/b.GPX"
