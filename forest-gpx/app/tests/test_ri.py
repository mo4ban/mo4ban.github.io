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


def test_missing_ri_found_by_point():
    """브이월드가 칸(BOX) 물음에서 칸 경계에 걸친 리를 빠뜨려도, 빈 자리 점(POINT)으로 다시 물어 채움"""
    from shapely.geometry import Point, box, shape
    a = {"id": "a", "geometry": sq(127.30, 38.15, 0.04), "properties": {"li_cd": "1", "li_kor_nm": "가리"}}
    # 127.35 칸 경계에 걸친 리: BOX 로는 안 나옴
    b = {"id": "b", "geometry": sq(127.34, 38.15, 0.04), "properties": {"li_cd": "2", "li_kor_nm": "나리"}}
    calls = []

    def get(p):
        calls.append(p["geomFilter"])
        g = p["geomFilter"]
        if g.startswith("BOX"):
            w, s_, e, n = map(float, g[4:-1].split(","))
            hit = [f for f in (a, b) if box(w, s_, e, n).contains(shape(f["geometry"]))]
        else:
            x, y = map(float, g[6:-1].split())
            hit = [f for f in (a, b) if shape(f["geometry"]).contains(Point(x, y))]
        return {"total_pages": 1, "features": hit}

    bounds = (127.31, 38.16, 127.37, 38.18)
    g = R.geojson(bounds, 13, get)
    assert sorted(f["properties"]["name"] for f in g["features"]) == ["가리", "나리"]
    assert any(c.startswith("POINT") for c in calls)
    n = len(calls)
    g = R.geojson(bounds, 13, get)
    assert sorted(f["properties"]["name"] for f in g["features"]) == ["가리", "나리"]
    assert len(calls) == n  # 찾은 것은 저장해 둠, 없던 자리는 하루 동안 다시 안 물음


def test_empty_cell_kept_only_one_day(tmp_path):
    import os
    import time
    R._save(1, 2, [])
    assert R._load(1, 2) == {"features": [], "missed": []}
    p = R._cache_file(1, 2)
    old = time.time() - 2 * 86400
    os.utime(p, (old, old))
    assert R._load(1, 2) is None  # 빈 칸은 이틀 지나면 다시 받음
    R._save(1, 3, [{"code": "x"}])
    os.utime(R._cache_file(1, 3), (old, old))
    assert R._load(1, 3)["features"] == [{"code": "x"}]  # 리가 있는 칸은 30일
