"""도면 겹쳐 보기: 저장 도면 열기·레이어 목록·글꼴·레이어 스타일"""
from pathlib import Path
import ezdxf
import pytest

from forest_suite import drawing_overlay as D

X0, Y0 = 200000.0, 620000.0  # EPSG:5186 철원 근처


def make_dxf(path):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    doc.layers.add("경계", color=1)
    doc.layers.add("지적선", color=7)
    doc.layers.add("표제란", color=3)
    msp.add_lwpolyline([(X0, Y0), (X0 + 100, Y0), (X0 + 100, Y0 + 80)], close=True, dxfattribs={"layer": "경계"})
    msp.add_lwpolyline([(X0 + 10, Y0 + 10), (X0 + 50, Y0 + 10), (X0 + 50, Y0 + 40)], close=True,
                       dxfattribs={"layer": "경계"})
    msp.add_line((X0, Y0 + 90), (X0 + 100, Y0 + 90), dxfattribs={"layer": "지적선"})
    msp.add_text("공사명", dxfattribs={"layer": "표제란", "insert": (X0, Y0 - 10)})
    doc.saveas(path)
    return path


INFO = {"epsg": 5186, "crs_summary": "EPSG:5186 (중부원점)", "boundary_layers": ["경계"], "source": "a.dxf",
        "sha256": "abc"}


@pytest.fixture()
def op(tmp_path):
    return D.open_drawing(make_dxf(tmp_path / "a.dxf"), INFO, tmp_path / "cache")


def test_layers_counts_and_default_off(op):
    got = {(r.key, r.count, r.on) for r in op.layers}
    assert ("경계", 2, True) in got
    assert ("지적선", 1, False) in got
    assert ("표제란", 1, False) in got
    assert next(r for r in op.layers if r.key == "경계").color == "#FF0000"


def test_epsg_from_info_and_boundary_on(tmp_path):
    info = dict(INFO, boundary_layers=["지적선"])
    op = D.open_drawing(make_dxf(tmp_path / "a.dxf"), info, tmp_path / "cache")
    assert op.epsg == 5186 and op.crs_summary.startswith("EPSG:5186")
    assert next(r for r in op.layers if r.key == "지적선").on  # 끔 낱말보다 경계 레이어가 우선


def test_dxf_cache_reused(tmp_path, monkeypatch):
    src = tmp_path / "a.dwg"
    src.write_bytes(b"dwg")
    calls = []

    def fake_convert(dwg, out_dir):
        calls.append(dwg)
        out_dir.mkdir(parents=True, exist_ok=True)
        return make_dxf(out_dir / "a.dxf"), "가짜"

    monkeypatch.setattr(D, "convert", fake_convert)
    D.open_drawing(src, INFO, tmp_path / "cache")
    op = D.open_drawing(src, INFO, tmp_path / "cache")
    assert len(calls) == 1 and op.dxf.name == "abc.dxf"


def test_bounds_pad(op):
    w0, s0, e0, n0 = D.bounds_wgs84(op, 5186, ["경계"], pad_m=0)
    w, s, e, n = D.bounds_wgs84(op, 5186, ["경계"], pad_m=100)
    assert s0 - s > 0.0008 and n - n0 > 0.0008 and w0 - w > 0.0009 and e - e0 > 0.0009


def test_fix_fonts_missing_shx():
    doc = ezdxf.new("R2010")
    st = doc.styles.new("한글", dxfattribs={"font": "whgtxt.shx", "bigfont": "whgdtxt.shx"})
    assert "whgtxt.shx" in D.fix_fonts(doc)  # 기본 Standard(txt) 도 이 PC 에 없으면 같이 바뀜
    assert st.dxf.font == D.KOREAN_FONT and not st.dxf.hasattr("bigfont")


def test_fix_fonts_keeps_available():
    doc = ezdxf.new("R2010")
    doc.styles.new("영문", dxfattribs={"font": "arial.ttf"})
    assert "arial.ttf" not in D.fix_fonts(doc)
    assert doc.styles.get("영문").dxf.font == "arial.ttf"


def test_check_styles_rejects():
    ok = D.LayerStyle(key="경계", name="경계", color="#FFD60A", width="normal", on=True)
    D.check_styles([ok])
    for bad in (dict(color="#123456"), dict(width="huge"), dict(name="a" * 41), dict(name="  ")):
        with pytest.raises(ValueError):
            D.check_styles([D.LayerStyle(**{**ok.__dict__, **bad})])


def test_effective_color(op):
    row = next(r for r in op.layers if r.key == "경계")
    st = D.LayerStyle(key="경계", name="경계", color="", width="normal", on=True)
    assert D.effective_color(st, row) == "#FF0000"
    assert D.effective_color(D.LayerStyle(**{**st.__dict__, "color": "#0A84FF"}), row) == "#0A84FF"


def test_dwg_cache_without_sha_not_shared(tmp_path, monkeypatch):
    """정보에 sha256 이 없어도 도면마다 다른 변환본 (두 작업이 같은 파일을 덮어쓰지 않게)"""
    from forest_suite import drawing_overlay as O

    def fake_convert(src, work):
        work.mkdir(parents=True, exist_ok=True)
        out = work / (Path(src).stem + ".dxf")
        out.write_text(Path(src).read_text())
        return out, "가짜"
    monkeypatch.setattr(O, "convert", fake_convert)
    a, b = tmp_path / "a.dwg", tmp_path / "b.dwg"
    a.write_text("A")
    b.write_text("B")
    ka = O._to_dxf(a, "", tmp_path / "c")
    kb = O._to_dxf(b, "", tmp_path / "c")
    assert ka != kb and ka.read_text() == "A" and kb.read_text() == "B"


def test_default_off_jibun_and_map_codes(tmp_path):
    """지번 글자·수치지형도 코드 레이어는 처음에 꺼짐 (폰에 지번이 따로 있고, 무거움)"""
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    for name in ("c-지번", "jibun", "7111", "F0027132", "01. 사업대상지", "표준지"):
        doc.layers.add(name)
        msp.add_line((200000, 620000), (200010, 620000), dxfattribs={"layer": name})
    p = tmp_path / "m.dxf"
    doc.saveas(p)
    from forest_suite.drawing_overlay import open_drawing
    on = {r.key: r.on for r in open_drawing(p, {"epsg": 5186, "boundary_layers": [], "sha256": ""}, tmp_path / "c").layers}
    assert on == {"c-지번": False, "jibun": False, "7111": False, "F0027132": False, "01. 사업대상지": True, "표준지": True}
