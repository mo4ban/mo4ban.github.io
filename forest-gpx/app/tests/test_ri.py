import pytest

from boundary_mark import ri as R


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("RI_CACHE", str(tmp_path / "ri"))


def sq(x, y, d=0.03):
    return {"type": "Polygon", "coordinates": [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]]}


def fake():
    calls = []

    def get(p):
        calls.append(p)
        assert p["data"] == "LT_C_ADRI_INFO" and p["crs"] == "EPSG:4326"
        return {"total_pages": 1, "features": [
            {"id": "a", "geometry": sq(127.30, 38.15), "properties": {"li_cd": "4278025625", "li_kor_nm": "문혜리", "full_nm": "강원특별자치도 철원군 갈말읍 문혜리"}},
            {"id": "b", "geometry": sq(127.33, 38.15), "properties": {"LI_CD": "4278025626", "full_nm": "강원특별자치도 철원군 갈말읍 지포리"}}]}
    return get, calls


def test_geojson_names_and_cache():
    get, calls = fake()
    g = R.geojson((127.31, 38.16, 127.34, 38.17), 13, get)
    names = sorted(f["properties"]["name"] for f in g["features"])
    assert names == ["문혜리", "지포리"]  # 같은 리가 여러 칸에 걸쳐도 한 번만, 이름 칸이 없으면 전체 이름 끝말
    lab = next(f for f in g["features"] if f["properties"]["name"] == "문혜리")["properties"]["label"]
    assert 127.30 < lab[0] < 127.33 and 38.15 < lab[1] < 38.18
    n = len(calls)
    R.geojson((127.31, 38.16, 127.34, 38.17), 13, get)
    assert len(calls) == n  # 두 번째는 PC 에 저장해 둔 것


def test_limits():
    get, _ = fake()
    with pytest.raises(R.RiError, match="확대"):
        R.geojson((127.3, 38.1, 127.4, 38.2), 10, get)
    with pytest.raises(R.RiError, match="넓습니다"):
        R.geojson((126.0, 37.0, 128.0, 38.5), 12, get)


def test_shared_border_drawn_once():
    get, _ = fake()
    g = R.geojson((127.31, 38.16, 127.34, 38.17), 13, get)
    from shapely.geometry import shape
    ln = shape(g["lines"])
    # 두 칸(0.03°) 정사각형이 127.33 에서 맞닿음 → 합친 선 길이는 둘레 합보다 맞닿은 한 변(0.03)만큼 짧다
    assert abs(ln.length - (0.03 * 8 - 0.03)) < 1e-6
