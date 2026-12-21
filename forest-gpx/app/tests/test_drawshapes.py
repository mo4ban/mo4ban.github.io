"""통합조회 그리기 계산(web/drawshapes.js)을 node 로 시험: 엑셀식 크기·각도, 화살표 모양, 선 무늬, 요약표 집계, pt."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "web" / "drawshapes.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node 없음")


def js(expr: str):
    script = f"const S = require({json.dumps(str(JS))}); process.stdout.write(JSON.stringify({expr}));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)


def test_resize_corner_keeps_ratio_and_opposite_corner():
    # 100x50 상자, 돌리지 않음. 오른쪽 아래(se) 모서리를 오른쪽으로 20 끎 → 비율 유지 1.2배, 왼쪽 위 모서리 제자리
    r = js("S.resizeBox({w:100,h:50,rot:0}, 'se', 20, 0, true)")
    assert r["w"] == pytest.approx(110) and r["h"] == pytest.approx(55)   # 가로 1.2·세로 1.0 의 평균 1.1배
    assert r["dx"] == pytest.approx(5) and r["dy"] == pytest.approx(2.5)  # 가운데가 늘어난 만큼의 반 이동


def test_resize_side_only_one_axis():
    r = js("S.resizeBox({w:100,h:50,rot:0}, 'e', 30, 40, false)")
    assert (r["w"], r["h"]) == (pytest.approx(130), pytest.approx(50))
    assert r["dx"] == pytest.approx(15) and r["dy"] == pytest.approx(0)


def test_resize_rotated_box_uses_local_axes():
    # 90° 돌린 상자의 오른쪽(e) 손잡이는 화면에서 아래쪽 → 화면 아래로 끌면 가로가 늘어남
    r = js("S.resizeBox({w:100,h:50,rot:90}, 'e', 0, 30, false)")
    assert r["w"] == pytest.approx(130) and r["h"] == pytest.approx(50)
    assert r["dx"] == pytest.approx(0, abs=1e-9) and r["dy"] == pytest.approx(15)


def test_resize_never_below_minimum():
    r = js("S.resizeBox({w:40,h:20,rot:0}, 'w', 500, 0, false)")
    assert r["w"] == pytest.approx(8)


def test_angle_from_handle_and_snap():
    assert js("S.angleFrom(0,0, 10,0, false)") == pytest.approx(90)    # 오른쪽 = 90°
    assert js("S.angleFrom(0,0, 0,-10, false)") == pytest.approx(0)    # 위 = 0°
    assert js("S.angleFrom(0,0, -10,0, false)") == pytest.approx(270)
    assert js("S.angleFrom(0,0, 10,-9, true)") == 45                   # Shift: 15° 단위


def test_arrow_shapes_fit_box_and_head_keeps_size():
    for k in ["a-solid", "a-dash", "a-block", "a-curve", "a-double", "sign-entry"]:
        s = js(f"S.stampSvg('{k}', 200, 40, '#E5484D', '진입로')")
        assert s.startswith("<svg") and 'viewBox="0 0 200 40"' in s, k
    short = js("S.arrowHead(60, 40)"); long = js("S.arrowHead(400, 40)")
    assert short == long  # 길게 늘려도 화살촉 크기는 높이로만 정해짐 (찌그러지지 않음)
    assert "진입로" in js("S.stampSvg('sign-entry', 120, 40, '#F76B15', '진입로')")
    assert "&lt;b&gt;" in js("S.stampSvg('sign-entry', 120, 40, '#F76B15', '<b>')")  # 글자는 이스케이프


def test_dash_patterns_scale_with_width():
    assert js("S.dashArray('solid', 3)") is None
    assert js("S.dashArray('dash', 2)") == "8 5"
    assert js("S.dashArray('dash', 4)") == "16 10"
    assert js("S.dashArray('dot', 3)") == "0.1 6"
    assert js("S.dashArray('dashdot', 2)") == "10 4 1 4"


def test_entry_heads_along_line():
    # 가로 300px 선, 80px 마다 화살촉, 진행 방향(0° = 오른쪽)
    h = js("S.entryHeads([[0,0],[300,0]], 80)")
    assert [round(p["x"]) for p in h] == [80, 160, 240]
    assert all(abs(p["ang"]) < 1e-9 for p in h)
    v = js("S.entryHeads([[0,0],[0,200]], 80)")
    assert v[0]["ang"] == pytest.approx(90)


def test_pt_px():
    assert js("S.ptToPx(12)") == pytest.approx(16)
    assert js("S.pxToPt(17)") == pytest.approx(12.75)


PARCELS = [
    {"addr": "강원 철원군 갈말읍 신철원리 산 24-6", "jibun": "산 24-6", "jimok": "임야", "area": {"m2": 18512}, "owner": {"kind": "국유", "agency": "북부지방산림청"},
     "forest_fn": [{"main": "목재생산림", "pct": 100}], "forest": ["임업용산지"], "zone": "농림지역", "stand": [{"수종": "소나무", "pct": 100}]},
    {"addr": "강원 철원군 갈말읍 신철원리 산 24-3", "jibun": "산 24-3", "jimok": "임야", "area": {"m2": 12040}, "owner": {"kind": "국유"},
     "forest_fn": [{"main": "산지재해방지림", "pct": 70}, {"main": "목재생산림", "pct": 30}], "forest": ["공익용산지"]},
    {"addr": "강원 철원군 갈말읍 신철원리 605-5", "jibun": "605-5", "jimok": "임야", "area": {"m2": 4286}, "owner": {"kind": "개인"}},
]


def test_summary_rows_totals_and_groups():
    s = js(f"S.summarize({json.dumps(PARCELS, ensure_ascii=False)}, {{unit:'ha'}})")
    assert s["title"] == "신철원리 산 24-6 외 2필지"
    assert s["count"] == 3 and s["total"] == "3.48 ha"
    assert [r["지번"] for r in s["rows"]] == ["산 24-6", "산 24-3", "605-5"]
    assert s["rows"][1]["산림기능"] == "산지재해방지림 70% · 목재생산림 30%"
    assert s["rows"][0]["관리기관"] == "북부지방산림청" and s["rows"][2]["소유"] == "개인"
    own = dict(s["byOwner"]); fn = dict(s["byFn"])
    assert own == {"국유": "3.06 ha", "개인": "0.43 ha"}
    # 산림기능은 비율대로 나눠 더함: 목재생산림 1.8512 + 0.3612 = 2.21 ha
    assert fn["목재생산림"] == "2.21 ha" and fn["산지재해방지림"] == "0.84 ha" and fn["확인 안 됨"] == "0.43 ha"


def test_summary_units_and_single():
    one = js(f"S.summarize({json.dumps(PARCELS[:1], ensure_ascii=False)}, {{unit:'m2'}})")
    assert one["title"] == "신철원리 산 24-6" and one["total"] == "18,512 ㎡"
    py = js(f"S.summarize({json.dumps(PARCELS[:1], ensure_ascii=False)}, {{unit:'py'}})")
    assert py["total"] == "5,600 평"


def test_offset_line_parallel():
    # 오른쪽으로 가는 선을 왼쪽(화면 위, y-)으로 5 옮김, 꺾인 곳은 두 변 모두 5 떨어진 점(마이터)
    o = js("S.offsetLine([[0,0],[100,0],[100,100]], 5, false)")
    assert o[0] == pytest.approx([0, -5]) and o[1] == pytest.approx([105, -5]) and o[2] == pytest.approx([105, 100])
    c = js("S.offsetLine([[0,0],[100,0],[100,100],[0,100]], 5, true)")
    assert c[0] == pytest.approx([-5, -5])  # 닫힌 선은 첫 점도 꺾인 점으로


def test_summarize_jibun_without_number_uses_addr():
    # 상세 정보에 지번이 '산' 만 오는 때 → 주소 끝 번지로
    r = js("S.summarize([{jibun:'산', addr:'강원특별자치도 철원군 갈말읍 신철원리 산24-6', area:{m2:10}}])")
    assert r["rows"][0]["지번"] == "산 24-6" and r["title"] == "신철원리 산 24-6"


def test_marker_size_follows_map_zoom():
    """마커·기호·글자는 지도에 붙은 크기: 크기를 정한 확대 단계(z)보다 한 단계 확대하면 2배, 축소하면 반"""
    assert js("S.zoomK(17, 17)") == pytest.approx(1)
    assert js("S.zoomK(17, 18)") == pytest.approx(2)
    assert js("S.zoomK(17, 15)") == pytest.approx(0.25)
    assert js("S.zoomK(17, 17.5)") == pytest.approx(2 ** 0.5)  # 인쇄 때 소수 단계
    assert js("S.zoomK(null, 15)") == pytest.approx(1)  # 예전 그림(단계 모름)은 그대로
