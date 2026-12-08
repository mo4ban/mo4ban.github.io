from boundary_mark import jibun_labels as J


def _sq(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def test_one_label_per_parcel_only_in_tile_holding_its_point():
    w, s, e, n = J.tile_bounds(55987, 25236)
    mx, my = (w + e) / 2, (s + n) / 2
    feats = [
        {"properties": {"pnu": "1", "jibun": "314 전"}, "geometry": _sq(w + 1e-4, s + 1e-4, mx, my)},
        {"properties": {"pnu": "1", "jibun": "314 전"}, "geometry": _sq(w + 1e-4, s + 1e-4, mx, my)},  # 같은 필지 두 번
        # 이웃 칸에 글자 점이 있는 필지 (이 칸에 조금만 걸침) → 이 칸에선 빠짐
        {"properties": {"pnu": "2", "jibun": "산5 임"}, "geometry": _sq(e - 1e-4, s, e + (e - w), n)},
    ]
    items = J.label_items(feats, (w, s, e, n))
    assert [i[2] for i in items] == ["314전"]
    lat, lon, _, r = items[0]
    assert s < lat < my and w < lon < mx
    assert r > 50  # 필지 안 넓은 곳 (반지름 m)


def test_tile_bounds_matches_web_mercator():
    w, s, e, n = J.tile_bounds(0, 0, 1)
    assert (w, e) == (-180, 0) and round(n, 4) == 85.0511 and s == 0
