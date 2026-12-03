import json

import pytest

from boundary_mark import tiles


def test_bbox_z0_covers_world():
    minx, miny, maxx, maxy = tiles._bbox3857(0, 0, 0)
    assert round(minx) == -20037508 and round(maxy) == 20037508 and round(maxx) == 20037508


def test_cadastral_uses_domain_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(tiles, "CACHE", tmp_path)
    monkeypatch.setattr(tiles, "_vw_key", lambda: ("KEY", "http://localhost"))
    calls = []

    def fake(url, headers=None, data=None, timeout=20):
        calls.append((url, headers))
        return b"\x89PNG....", "image/png", {}
    monkeypatch.setattr(tiles, "_fetch", fake)
    a, _ = tiles.cadastral_tile(17, 111800, 50600, labels=True)
    b, _ = tiles.cadastral_tile(17, 111800, 50600, labels=True)
    assert a == b and len(calls) == 1
    assert "domain=http%3A%2F%2Flocalhost" in calls[0][0] and "lp_pa_cbnd_bubun" in calls[0][0]


def test_vworld_error_text_is_not_an_image(tmp_path, monkeypatch):
    monkeypatch.setattr(tiles, "CACHE", tmp_path)
    monkeypatch.setattr(tiles, "_vw_key", lambda: ("KEY", "http://localhost"))
    monkeypatch.setattr(tiles, "_fetch", lambda *a, **k: (b"<error>INCORRECT_KEY</error>", "text/xml", {}))
    with pytest.raises(tiles.TileError):
        tiles.vworld_tile("Satellite", 10, 400, 870)
    assert not list(tmp_path.rglob("*.jpeg"))


def test_google_session_reused(monkeypatch):
    monkeypatch.setattr(tiles, "load_google_key", lambda: "AIzaX")
    tiles._G["session"] = None
    n = {"session": 0, "tile": 0}

    def fake(url, headers=None, data=None, timeout=20):
        if "createSession" in url:
            n["session"] += 1
            return json.dumps({"session": "S1", "expiry": "9999999999"}).encode(), "application/json", {}
        n["tile"] += 1
        return b"\xff\xd8\xff\xe0", "image/jpeg", {"Cache-Control": "max-age=10"}
    monkeypatch.setattr(tiles, "_fetch", fake)
    tiles.google_tile(15, 1, 2)
    tiles.google_tile(15, 1, 3)
    assert n == {"session": 1, "tile": 2}


def test_basemaps_default_and_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(tiles, "BASEMAP_FILE", tmp_path / "b.json")
    assert tiles.load_basemaps()[0]["url"].startswith("https://mt{s}.google.com")
    out = tiles.save_basemaps([{"name": "구글 위성", "url": "https://mt{s}.google.com/vt/lyrs=s&x={x}&y={y}&z={z}", "maxzoom": 30}])
    assert out[0]["maxzoom"] == 22 and out[0]["subdomains"] == "0123"
    with pytest.raises(ValueError):
        tiles.save_basemaps([{"name": "x", "url": "https://a/{z}/{x}"}])
