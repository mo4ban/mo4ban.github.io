"""도면 겹쳐 보기: 선·글자 GeoJSON"""
import math

import ezdxf
import pytest

from forest_suite import drawing_vector as V
from forest_suite.drawing_overlay import LayerStyle, open_drawing

X0, Y0 = 200000.0, 620000.0
INFO = {"epsg": 5186, "boundary_layers": [], "sha256": ""}


def styles(*keys, on=True):
    return [LayerStyle(k, k, "", "normal", on) for k in keys]


def build(tmp_path, fill):
    doc = ezdxf.new("R2010")
    fill(doc, doc.modelspace())
    p = tmp_path / "v.dxf"
    doc.saveas(p)
    return open_drawing(p, INFO, tmp_path / "c")


def kinds(fc, kind):
    return [f for f in fc["features"] if f["properties"]["kind"] == kind]


def test_line_and_hatch(tmp_path):
    def fill(doc, msp):
        msp.add_lwpolyline([(X0, Y0, 0), (X0 + 50, Y0, 0.5), (X0 + 50, Y0 + 50, 0)], format="xyb",
                           dxfattribs={"layer": "A"})
        h = msp.add_hatch(dxfattribs={"layer": "A"})
        h.paths.add_polyline_path([(X0, Y0 + 100), (X0 + 30, Y0 + 100), (X0 + 30, Y0 + 130)], is_closed=True)
    fc = V.to_geojson(build(tmp_path, fill), 5186, styles("A"))
    lines, areas = kinds(fc, "line"), kinds(fc, "area")
    assert len(lines) == 1 and len(lines[0]["geometry"]["coordinates"]) > 3  # 호(bulge)를 폄
    assert len(areas) == 1
    ring = areas[0]["geometry"]["coordinates"][0]
    assert ring[0] == ring[-1]
    lon, lat = lines[0]["geometry"]["coordinates"][0]
    assert 126 < lon < 129 and 37 < lat < 39


def test_block_exploded(tmp_path):
    def fill(doc, msp):
        blk = doc.blocks.new("B")
        blk.add_line((0, 0), (10, 0), dxfattribs={"layer": "A"})
        blk.add_line((0, 0), (0, 10), dxfattribs={"layer": "A"})
        msp.add_blockref("B", (X0, Y0), dxfattribs={"layer": "A", "rotation": 90, "xscale": 2, "yscale": 2})
    op = build(tmp_path, fill)
    fc = V.to_geojson(op, 5186, styles("A"), tol_m=0)
    lines = kinds(fc, "line")
    assert len(lines) == 2
    # 회전 90°·2배: (10,0) → (0,20) → 북쪽으로 약 20 m
    ends = [ln["geometry"]["coordinates"][-1] for ln in lines]
    north = max(e[1] for e in ends) - lines[0]["geometry"]["coordinates"][0][1]
    assert math.isclose(north * 111000, 20, rel_tol=0.05)


def test_mtext_plain(tmp_path):
    def fill(doc, msp):
        msp.add_mtext("{\\fArial|b0;1구역}\\P4.2ha", dxfattribs={"layer": "T", "insert": (X0, Y0), "char_height": 3})
        msp.add_text("30%%d", dxfattribs={"layer": "T", "insert": (X0, Y0 + 10), "height": 2, "rotation": 30})
    fc = V.to_geojson(build(tmp_path, fill), 5186, styles("T"))
    texts = {f["properties"]["text"]: f["properties"] for f in kinds(fc, "text")}
    assert "1구역\n4.2ha" in texts and texts["1구역\n4.2ha"]["h"] == 3
    assert "30°" in texts and texts["30°"]["rot"] == 30


def test_off_layer_excluded(tmp_path):
    def fill(doc, msp):
        msp.add_line((X0, Y0), (X0 + 10, Y0), dxfattribs={"layer": "A"})
        msp.add_line((X0, Y0), (X0 + 10, Y0), dxfattribs={"layer": "B"})
    fc = V.to_geojson(build(tmp_path, fill), 5186, styles("A") + styles("B", on=False))
    assert {f["properties"]["layer"] for f in fc["features"]} == {"A"}


def test_cap(tmp_path, monkeypatch):
    def fill(doc, msp):
        for i in range(50):
            msp.add_line((X0, Y0 + i), (X0 + 10, Y0 + i), dxfattribs={"layer": "A"})
    fc = V.to_geojson(build(tmp_path, fill), 5186, styles("A"))
    monkeypatch.setattr(V, "MAX_VECTOR_BYTES", 100)
    with pytest.raises(ValueError, match="선·글자 크기가 10MB 를 넘습니다. 레이어를 덜 고르세요"):
        V.vector_bytes(fc)
