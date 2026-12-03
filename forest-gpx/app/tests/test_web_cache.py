from fastapi.testclient import TestClient

from boundary_mark import __version__
from boundary_mark.server import app


def test_index_versioned_and_not_cached():
    c = TestClient(app)
    r = c.get("/")
    assert r.headers["cache-control"] == "no-store"
    assert f'src="app.js?v={__version__}"' in r.text and f'href="app.css?v={__version__}"' in r.text
    assert c.get("/app.js").headers["cache-control"] == "no-cache"
