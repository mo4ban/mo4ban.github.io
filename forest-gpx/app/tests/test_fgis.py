"""산림청 지도 그림을 웹 지도 칸에 맞춰 겹쳐 보이기 (색으로 값을 짐작하는 기능은 없앰)"""
import io
import json
import urllib.parse

import pytest
from PIL import Image

from boundary_mark import fgis as G

LEFT, TOP = 1.3868861496770205e7, 4666869.2351654265  # 실제 산림청 지도 범위 (layers.json)
RED, BLUE = (255, 0, 0, 255), (0, 0, 255, 255)


@pytest.fixture(autouse=True)
def fresh():
    G._state.clear()
    yield
    G._state.clear()


def fake_server(split_x, maps=("TB_FGDI_CNMP", "TB_FGDI_IM5000"), fail=False):
    """split_x(지도 좌표) 서쪽은 빨강, 동쪽은 파랑인 가짜 산림청 지도."""
    calls = []

    def fetch(url):
        calls.append(url)
        if fail:
            raise G.FgisError("산림청 지도 서버에 연결하지 못했습니다: 막힘")
        path = url.split("?", 1)[0]
        for n in maps:
            if path.endswith("/maps/" + n + ".json"):
                assert "prjCoordSys" in url  # 범위는 웹 지도 좌표(3857)로
                return json.dumps({"name": n, "bounds": {"left": LEFT, "top": TOP, "right": 1.46e7, "bottom": 3.9e6}}).encode()
        q = dict(urllib.parse.parse_qsl(url.split("?", 1)[1])) if "?" in url else {}
        if "/image.png?" in url:  # 범위 그림 (번호가 음수인 칸)
            vb = json.loads(q["viewBounds"])
            x_left, res = vb["leftBottom"]["x"], (vb["rightTop"]["x"] - vb["leftBottom"]["x"]) / 256
        elif "/tileImage.png?" in url:
            res = 0.0254 / (96 * float(q["scale"]))
            if int(q["y"]) < 0 or int(q["x"]) < 0:
                raise G.FgisError("산림청 지도 서버 응답 500: 범위 밖")
            x_left = LEFT + int(q["x"]) * 256 * res
        else:
            raise G.FgisError("산림청 지도 서버 응답 404: 없음")
        im = Image.new("RGBA", (256, 256))
        for c in range(256):
            wx = x_left + (c + 0.5) * res
            im.paste(RED if wx < split_x else BLUE, (c, 0, c + 1, 256))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()
    return fetch, calls


def web_tile(z, x0):
    """지도 좌표 x0 가 들어 있는 웹 타일 번호와, 그 타일 안 화소 위치"""
    ts = 256 * G.MERC0 / 2 ** z
    t = (x0 + G.WORLD) / ts
    return int(t), int((t - int(t)) * 256)


@pytest.mark.parametrize("kind", ["fn", "stand"])
def test_overlay_aligned_to_web_tiles(kind):
    """산림청 타일 원점이 웹 타일과 달라도, 겹친 그림의 색 경계가 지도 좌표 그대로 (1화소 안)"""
    z = 16
    split = 14147000.123
    fetch, calls = fake_server(split)
    tx, col = web_tile(z, split)
    ty = int((G.WORLD - 4600000) / (256 * G.MERC0 / 2 ** z))
    im = Image.open(io.BytesIO(G.overlay_tile(kind, z, tx, ty, fetch)))
    row = [im.getpixel((c, 100)) for c in range(256)]
    edge = next(c for c in range(256) if row[c] == BLUE)
    assert abs(edge - col) <= 1 and row[0] == RED and row[255] == BLUE
    if kind == "stand":
        assert G._state["stand_base"] == G.STAND_BASE
    n = len(calls)
    G.overlay_tile(kind, z, tx, ty, fetch)
    assert len(calls) == n  # 지도 정보·타일은 기억해 둔 것을 쓴다
    # 타일 주소가 산림청 지도 화면과 같은 꼴 (14단계 scale 값이 화면 주소와 같아야 함)
    assert abs(0.0254 / (96 * G.MERC0 / 2 ** 14) - 0.00002769163996099252) < 1e-15


def test_stand_map_is_site_address():
    """나무지도는 산림청 화면이 부르는 주소 그대로, 범위를 못 읽으면 오류"""
    fetch, _ = fake_server(0)
    assert G.stand_base(fetch) == G.STAND_BASE and "/services/map-TB_FGDI_IM5000/" in G.STAND_BASE
    G._state.clear()
    with pytest.raises(G.FgisError):
        G.stand_base(fake_server(0, fail=True)[0])


def test_low_zoom_and_failure_give_empty_tile():
    fetch, calls = fake_server(0, fail=True)
    empty = Image.open(io.BytesIO(G.overlay_tile("fn", 8, 200, 100, fetch)))
    assert empty.size == (256, 256) and empty.getextrema()[3] == (0, 0) and not calls  # 너무 넓으면 묻지 않음
    blank = Image.open(io.BytesIO(G.overlay_tile("fn", 16, 55900, 25300, fetch)))
    assert blank.getextrema()[3] == (0, 0)  # 안 되면 빈 그림 (지도가 깨지지 않게)
    with pytest.raises(G.FgisError):
        G.overlay_tile("xx", 16, 1, 1, fetch)


def test_test_report():
    fetch, _ = fake_server(0, fail=True)
    rep = G.test(fetch=fetch)
    assert rep["ok"] is False and all("안 됨" in s for s in rep["steps"])
    fetch, _ = fake_server(1e9)
    rep = G.test(fetch=fetch)
    assert rep["steps"][0].startswith("산림기능 지도 그림: 받음") and "TB_FGDI_IM5000" in rep["steps"][1]


def test_partial_tile_not_marked_complete():
    """산림청 타일 하나가 끝내 안 오면 일부만 그린 그림 + 다 받지 못함 표시 (화면이 보관하지 않게)"""
    fetch, calls = fake_server(14147000.0)
    n = {"bad": 0}

    def flaky(url):
        if "/tileImage.png?" in url and "x=" in url and n["bad"] < 2:
            n["bad"] += 1
            raise G.FgisError("산림청 지도 서버 응답 500")
        return fetch(url)
    z = 16
    tx, _ = web_tile(z, 14147000.0)
    ty = int((G.WORLD - 4600000) / (256 * G.MERC0 / 2 ** z))
    _, ok = G.overlay_tile_ex("fn", z, tx, ty, flaky)
    assert ok is False
    _, ok = G.overlay_tile_ex("fn", z, tx + 5, ty, flaky)
    assert ok is True  # 이제는 다 받음
    G._state.clear()
    with pytest.raises(G.FgisError):  # 지도 정보부터 안 되면 오류 (서버는 503 → 보관 안 함)
        G.overlay_tile_ex("fn", z, tx, ty, fake_server(0, fail=True)[0], strict=False)


def test_stand_legend_from_site_file():
    import base64
    im = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    for x in range(2, 14):
        for y in range(2, 14):
            im.putpixel((x, y), (34, 139, 34, 255))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    fetch, _ = fake_server(0)

    def f(url):
        if "/legend.json" in url:
            return json.dumps({"layerLegends": [{"legends": [{"label": "소나무", "imageData": base64.b64encode(buf.getvalue()).decode()}]}]}).encode()
        return fetch(url)
    assert G.legend("stand", f)["items"] == [["소나무", "#228B22"]]
    G._state.clear()
    lg = G.legend("stand", fetch)  # 범례 파일이 막혀 있으면 화면 범례 (47개) + 까닭
    assert len(lg["items"]) == 47 and lg["items"][1] == ["소나무", "#A59168"] and lg["src"] == "산림청 지도 화면 범례"
    assert "<" not in lg["note"] and "stand_legend" not in G._state
    assert len(G.legend("fn")["items"]) == 6


def test_stand_legend_from_layer_theme_when_legend_file_404():
    """legend.json 이 404 인 서버: layers.json 주제도 항목(caption + style.fillForeColor)에서 범례"""
    fetch, _ = fake_server(0)

    def f(url):
        if "/legend.json" in url:
            raise G.FgisError("산림청 지도 서버 응답 404: <!DOCTYPE HTML><html><head><title>404 Unknown Reason</title></head>")
        if "/layers.json" in url:
            return json.dumps([{"subLayers": {"layers": [{"theme": {"items": [
                {"caption": "소나무", "unique": "11", "style": {"fillForeColor": {"red": 255, "green": 0, "blue": 0, "alpha": 255}}},
                {"caption": "낙엽송", "unique": "12", "style": {"fillForeColor": {"red": 0, "green": 128, "blue": 255, "alpha": 255}}}]}}]}}]).encode()
        return fetch(url)
    assert G.legend("stand", f)["items"] == [["소나무", "#FF0000"], ["낙엽송", "#0080FF"]]


def test_short_error_strips_html():
    assert G._short(b"<!DOCTYPE HTML><html><head><title>404 Unknown Reason</title></head><body>x</body>") == "404 Unknown Reason"


def test_disk_cache_used_without_fetch(tmp_path, monkeypatch):
    """다 받은 그림은 PC 에 보관 → 다시 볼 때 산림청에 안 물음"""
    monkeypatch.setattr(G, "_disk_path", lambda k, z, x, y: tmp_path / k / str(z) / str(x) / f"{y}.png")
    G._disk_put("stand", 15, 1, 2, b"PNGDATA")
    G._state.clear()
    G._state["fail_until"] = 1e18   # 산림청에 못 붙는 상태여도
    assert G.overlay_tile_ex("stand", 15, 1, 2) == (b"PNGDATA", True)


def test_north_edge_above_map_top_uses_area_image():
    """지도 범위 맨 위보다 북쪽(철원 등 북쪽 끝)은 산림청 타일 번호가 음수 → 범위 그림으로 받아 채움 (위쪽이 비던 문제)"""
    z = 16
    split = 14147000.123
    fetch, calls = fake_server(split)
    tx, col = web_tile(z, split)
    ts = 256 * G.MERC0 / 2 ** z
    ty = int((G.WORLD - (TOP + 300)) / ts)  # 범위 맨 위보다 300m 북쪽
    png, complete = G.overlay_tile_ex("stand", z, tx, ty, fetch)
    assert complete and any("/image.png?" in u for u in calls)
    row = [Image.open(io.BytesIO(png)).getpixel((c, 10)) for c in range(256)]
    edge = next(c for c in range(256) if row[c] == BLUE)
    assert abs(edge - col) <= 1 and row[0] == RED


def test_tile_endpoint_retries_blank_and_partial(monkeypatch):
    """빈 그림·일부만 받은 그림은 다시 받게(503), 끝내 주더라도 보관 안 함(no-store)"""
    from fastapi.testclient import TestClient

    from boundary_mark import server
    blank = G._empty()
    monkeypatch.setattr(G, "overlay_tile_ex", lambda *a, **k: (blank, True))
    c = TestClient(server.app)
    assert c.get("/api/fgis/tile/stand/16/1/1").status_code == 503
    r = c.get("/api/fgis/tile/stand/16/1/1?r=2")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    monkeypatch.setattr(G, "overlay_tile_ex", lambda *a, **k: (blank, False))
    assert c.get("/api/fgis/tile/stand/16/1/1?r=7").status_code == 503
    assert c.get("/api/fgis/tile/stand/16/1/1?r=8").headers["cache-control"] == "no-store"


GREEN = (0, 218, 0, 255)


def north_gap_server(north_y):
    """대축척 나무지도는 north_y(지도 좌표) 북쪽이 비어 있고, 소축척(IM400)은 어디나 초록인 가짜 산림청 (철원·화천 북부)"""
    fetch, calls = fake_server(14147000.123, maps=("TB_FGDI_CNMP", "TB_FGDI_IM5000", "TB_FGDI_IM400"))

    def f(url):
        raw = fetch(url)
        if ".png?" not in url:
            return raw
        q = dict(urllib.parse.parse_qsl(url.split("?", 1)[1]))
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        if "/image.png?" in url:
            vb = json.loads(q["viewBounds"])
            y_top, res = vb["rightTop"]["y"], (vb["rightTop"]["x"] - vb["leftBottom"]["x"]) / 256
        else:
            res = 0.0254 / (96 * float(q["scale"]))
            y_top = TOP - int(q["y"]) * 256 * res
        if "TB_FGDI_IM400" in url:
            im = Image.new("RGBA", (256, 256), GREEN)
        elif "TB_FGDI_IM5000" in url:
            for r in range(256):
                if y_top - (r + 0.5) * res > north_y:
                    im.paste((0, 0, 0, 0), (0, r, 256, r + 1))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()
    return f, calls


def test_stand_gap_filled_with_small_scale_hatched():
    """대축척 나무지도가 빈 북쪽은 소축척 임상도로 채우고 빗금, 자료 있는 남쪽은 그대로"""
    z = 16
    ts = 256 * G.MERC0 / 2 ** z
    ty = int((G.WORLD - 4580000) / ts)
    north = G.WORLD - (ty + 0.5) * ts  # 웹 타일 한가운데에서 대축척 자료가 끊김
    fetch, calls = north_gap_server(north)
    tx, _ = web_tile(z, 14147000.123)
    png, complete = G.overlay_tile_ex("stand", z, tx, ty, fetch)
    im = Image.open(io.BytesIO(png))
    assert complete and any("TB_FGDI_IM400" in u for u in calls)
    top_rows = {im.getpixel((c, r)) for r in range(0, 128) for c in range(256)}  # 경계 바로 위까지 빈 띠 없이
    assert top_rows <= {GREEN, (255, 255, 255, 255)} and (255, 255, 255, 255) in top_rows  # 소축척 + 빗금
    assert sum(1 for c in range(256) if im.getpixel((c, 50)) == GREEN) > 200   # 빗금은 가늘게
    bottom = {im.getpixel((c, r)) for r in range(144, 256) for c in range(256)}
    assert bottom <= {RED, BLUE}  # 대축척 자료가 있는 곳은 소축척을 섞지 않음
    # 빗금이 이웃 칸과 이어짐: 왼쪽 칸 오른쪽 끝 열과 이 칸 왼쪽 끝 열의 빗금 위치가 한 줄로
    left_png, _ = G.overlay_tile_ex("stand", z, tx - 1, ty, fetch)
    li = Image.open(io.BytesIO(left_png))
    white = (255, 255, 255, 255)
    rows_l = [r for r in range(0, 100) if li.getpixel((255, r)) == white]
    rows_r = [r for r in range(0, 100) if im.getpixel((0, r)) == white]
    assert rows_l and all(r - 1 in rows_r for r in rows_l if r >= 1)  # 오른쪽 위로 가는 빗금 → 한 칸 오른쪽은 한 줄 위


def test_stand_full_coverage_does_not_ask_small_scale():
    """대축척 자료가 다 있는 칸은 소축척을 묻지 않음 (요청 수 그대로)"""
    z = 16
    fetch, calls = north_gap_server(1e9)
    tx, _ = web_tile(z, 14147000.123)
    ty = int((G.WORLD - 4580000) / (256 * G.MERC0 / 2 ** z))
    _, complete = G.overlay_tile_ex("stand", z, tx, ty, fetch)
    assert complete and not any("TB_FGDI_IM400" in u for u in calls)


def test_stand_small_scale_failure_is_incomplete():
    """소축척을 못 받으면 다 받지 못함 → 화면이 다시 받음 (빈 칸을 보관하지 않게)"""
    z = 16
    ts = 256 * G.MERC0 / 2 ** z
    ty = int((G.WORLD - 4580000) / ts)
    fetch, _ = north_gap_server(G.WORLD - (ty + 0.5) * ts)

    def f(url):
        if "TB_FGDI_IM400" in url and ".png?" in url:
            raise G.FgisError("산림청 지도 서버 응답 500")
        return fetch(url)
    tx, _ = web_tile(z, 14147000.123)
    _, complete = G.overlay_tile_ex("stand", z, tx, ty, f)
    assert complete is False


def test_stand_legend_has_small_scale_fill():
    lg = G.legend("stand", fake_server(0)[0])
    assert len(lg["fill"]["items"]) == 19 and lg["fill"]["items"][0] == ["경작지", "#DBCD00"] and "빗금" in lg["fill"]["note"]
    assert "fill" not in G.legend("fn")


def test_crisp_labels_keeps_names_dark_and_fades_fill():
    """나무 이름(검은 글자+흰 테두리)은 진하게, 색칠은 STAND_ALPHA 만큼 옅게"""
    import io

    from PIL import Image, ImageDraw

    from boundary_mark import fgis
    im = Image.new("RGBA", (256, 256), (207, 249, 66, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((100, 100, 140, 112), fill=(255, 255, 255, 255))   # 흰 테두리
    d.rectangle((102, 102, 138, 110), fill=(1, 1, 1, 255))         # 검은 글자
    d.line([(0, 250), (250, 0)], fill=(255, 255, 255, 255))         # 소축척 빗금(글자에서 먼 흰 선)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    out = Image.open(io.BytesIO(fgis.crisp_labels(buf.getvalue()))).convert("RGBA")
    assert out.getpixel((120, 106))[3] == 255      # 글자
    assert out.getpixel((120, 101))[3] == 255      # 테두리
    assert out.getpixel((10, 10))[3] == int(255 * fgis.STAND_ALPHA)   # 색칠
    assert out.getpixel((200, 50))[3] == int(255 * fgis.STAND_ALPHA)  # 빗금


def test_crisp_labels_without_names_only_fades():
    import io

    from PIL import Image

    from boundary_mark import fgis
    buf = io.BytesIO()
    Image.new("RGBA", (256, 256), (155, 192, 41, 255)).save(buf, "PNG")
    out = Image.open(io.BytesIO(fgis.crisp_labels(buf.getvalue()))).convert("RGBA")
    assert out.getchannel("A").getextrema() == (int(255 * fgis.STAND_ALPHA),) * 2


def test_legend_in_view_lists_only_colors_on_screen():
    """인쇄 범례: 화면 안 지도 그림에 실제로 있는 색만 (아주 조금 섞인 색은 뺌)"""
    import io

    from PIL import Image, ImageDraw

    from boundary_mark import fgis
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 255, 120), fill=(0xA5, 0x91, 0x68, 255))     # 소나무
    d.rectangle((0, 121, 255, 255), fill=(0x9B, 0xC0, 0x29, 255))   # 침활혼효림
    d.point((5, 5), fill=(0x81, 0x5E, 0x29, 255))                     # 기타침엽수 한 점 → 빠짐
    buf = io.BytesIO()
    im.save(buf, "PNG")
    fgis._state["stand_legend"] = {"items": [list(x) for x in fgis.STAND_LEGEND]}
    try:
        r = fgis.legend_in_view("stand", (127.30, 38.10, 127.301, 38.101), 16, get=lambda z, x, y: buf.getvalue())
    finally:
        fgis._state.pop("stand_legend", None)
    names = [n for n, _ in r["items"]]
    assert names == ["소나무", "침활혼효림"]
    assert r["fill"] == []
