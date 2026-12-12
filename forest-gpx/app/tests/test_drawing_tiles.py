"""도면 겹쳐 보기 '그림 조각': 도면을 웹 메르카토르 타일(256 px 투명 PNG)로"""
import io
import math
import zipfile

import ezdxf
import numpy as np
import pytest
from PIL import Image

from forest_suite import drawing_tiles as T
from forest_suite.crs import to_wgs84
from forest_suite.drawing_overlay import LayerStyle, open_drawing

X0, Y0 = 200000.0, 620000.0
INFO = {"epsg": 5186, "boundary_layers": ["A"], "sha256": ""}


def xy_tile(lon, lat, z):
    n = 2 ** z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


@pytest.fixture()
def op(tmp_path):
    doc = ezdxf.new("R2010")
    doc.layers.add("A", color=7)
    doc.modelspace().add_line((X0, Y0), (X0 + 300, Y0), dxfattribs={"layer": "A"})
    p = tmp_path / "t.dxf"
    doc.saveas(p)
    return open_drawing(p, INFO, tmp_path / "c")


def tile_img(zf, z, x, y):
    return np.asarray(Image.open(io.BytesIO(zf.read(f"{z}/{x}/{y}.png"))).convert("RGBA"))


def has_color(img, rgb, tol=40):
    a = img[..., 3] > 0
    d = np.abs(img[..., :3].astype(int) - np.array(rgb)).sum(axis=2)
    return bool((a & (d < tol)).any())


def test_tile_range_known():
    lon, lat = to_wgs84(5186, X0, Y0)
    x, y = xy_tile(lon, lat, 19)
    assert T.tile_range((lon, lat, lon, lat), 19) == (x, y, x, y)


def run(op, tmp_path, color):
    out = tmp_path / "t.zip"
    st = [LayerStyle("A", "A", color, "bold", True)]
    res = T.render_tiles(op, 5186, st, out, zmin=17, zmax=19)
    assert res["tiles"] > 0 and res["bytes"] == out.stat().st_size
    return zipfile.ZipFile(out)


def test_line_lands_in_right_tile(op, tmp_path):
    zf = run(op, tmp_path, "#FF3B30")
    lon, lat = to_wgs84(5186, X0 + 150, Y0)
    x, y = xy_tile(lon, lat, 19)
    assert has_color(tile_img(zf, 19, x, y), (0xFF, 0x3B, 0x30))
    # 선에서 북쪽으로 90 m (여유 100 m 안쪽이지만 그린 것 없음) → 빈 타일은 넣지 않음
    lon2, lat2 = to_wgs84(5186, X0 + 150, Y0 + 90)
    x2, y2 = xy_tile(lon2, lat2, 19)
    if (x2, y2) != (x, y):
        assert f"19/{x2}/{y2}.png" not in zf.namelist()
    assert all(n.count("/") == 2 and n.endswith(".png") for n in zf.namelist())


def test_pyramid(op, tmp_path):
    zf = run(op, tmp_path, "#FF3B30")
    lon, lat = to_wgs84(5186, X0 + 150, Y0)
    x, y = xy_tile(lon, lat, 18)
    assert has_color(tile_img(zf, 18, x, y), (0xFF, 0x3B, 0x30), tol=90)
    assert any(n.startswith("17/") for n in zf.namelist())


def test_color_override(op, tmp_path):
    zf = run(op, tmp_path, "#0A84FF")
    lon, lat = to_wgs84(5186, X0 + 150, Y0)
    x, y = xy_tile(lon, lat, 19)
    img = tile_img(zf, 19, x, y)
    assert has_color(img, (0x0A, 0x84, 0xFF)) and not has_color(img, (0xFF, 0x3B, 0x30))


def test_over_cap(op, tmp_path, monkeypatch):
    monkeypatch.setattr(T, "MAX_TILES_BYTES", 10)
    with pytest.raises(ValueError, match="그림 조각이 200MB 를 넘습니다. 레이어를 덜 고르세요"):
        T.render_tiles(op, 5186, [LayerStyle("A", "A", "", "normal", True)], tmp_path / "t.zip", zmin=19, zmax=19)


def test_far_apart_skips_empty_blocks(tmp_path, monkeypatch):
    """켠 레이어에 멀리 떨어진 객체가 있어 범위가 넓어도, 그릴 것 없는 블록은 화소 좌표 계산을 하지 않음"""
    doc = ezdxf.new("R2010")
    doc.layers.add("A", color=7)
    msp = doc.modelspace()
    msp.add_line((X0, Y0), (X0 + 50, Y0), dxfattribs={"layer": "A"})
    msp.add_line((X0 + 5000, Y0 + 5000), (X0 + 5050, Y0 + 5000), dxfattribs={"layer": "A"})
    p = tmp_path / "far.dxf"
    doc.saveas(p)
    op2 = open_drawing(p, INFO, tmp_path / "c")
    calls = []
    real = T._interp
    monkeypatch.setattr(T, "_interp", lambda *a: calls.append(1) or real(*a))
    res = T.render_tiles(op2, 5186, [LayerStyle("A", "A", "#FF3B30", "bold", True)], tmp_path / "far.zip", zmin=19, zmax=19)
    assert res["tiles"] >= 2
    assert len(calls) <= 4 * 2  # 선이 걸친 블록만 (블록마다 X·Y 두 번)



def test_projected_over_cap():
    """앞쪽 블록만 그려 봐도 한도를 크게 넘을 것 같으면 끝까지 안 그리고 바로 안내 (15% 넘게 그린 뒤부터 판단)"""
    assert T._projected_over(written=60, done=20, total=100, cap=200)        # 60/0.2 = 300 ×1.33 > 200×1.2
    assert not T._projected_over(written=30, done=20, total=100, cap=200)    # 150 ×1.33 = 200 ≤ 240
    assert not T._projected_over(written=60, done=10, total=100, cap=200)    # 아직 10% — 판단 안 함
