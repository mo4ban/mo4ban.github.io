from fastapi.testclient import TestClient

from boundary_mark import __version__
from boundary_mark.server import app


def test_index_versioned_and_not_cached():
    c = TestClient(app)
    r = c.get("/")
    assert r.headers["cache-control"] == "no-store"
    assert f'src="app.js?v={__version__}"' in r.text and f'href="app.css?v={__version__}"' in r.text
    assert c.get("/app.js").headers["cache-control"] == "no-cache"


def test_window_geometry():
    from boundary_mark.desktop import child_size, window_geometry
    assert window_geometry((1366, 728))[2] is True          # 노트북 화면은 최대화
    w, h, maxi = window_geometry((2560, 1400))               # 큰 모니터는 가운데 창
    assert not maxi and w <= 2560 and h <= 1400 and w >= 1600
    assert window_geometry(None) == (1440, 900, True)
    assert child_size((1920, 1040))[0] <= 1400


def test_ping_and_logo():
    from fastapi.testclient import TestClient
    from boundary_mark.server import app
    c = TestClient(app)
    assert c.get("/api/ping").json() == {"ok": True}
    r = c.get("/logo.svg")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    assert "no-cache" not in c.get("/api/ping").headers.get("cache-control", "")
