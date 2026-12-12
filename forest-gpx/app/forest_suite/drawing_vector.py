"""도면 겹쳐 보기 '선·글자' 방식: 켜진 레이어의 선·면(해치)·글자를 WGS84 GeoJSON 으로.

폰이 직접 그리므로 확대해도 또렷하고 작다. 블록은 풀고, 호·원·스플라인은 잘게 펴고, 0.3 m 로 줄인다.
"""
from __future__ import annotations

import json

from ezdxf import disassemble, path as ezpath
from shapely.geometry import LineString

from .crs import transformer
from .drawing_overlay import LayerStyle, Opened

MAX_VECTOR_BYTES = 10 * 1024 * 1024
FLAT_M = 0.1  # 호·원을 펼 때 허용 오차 (m)


def _plain_text(e) -> tuple[str, float]:
    t = e.dxftype()
    if t == "MTEXT":
        return e.plain_text(split=False).strip(), float(e.dxf.get("char_height", 2.5))
    return e.plain_text().strip(), float(e.dxf.get("height", 2.5))


def _text_feature(e, layer: str, tf) -> dict | None:
    text, h = _plain_text(e)
    if not text:
        return None
    p = e.dxf.insert
    if e.dxftype() == "TEXT" and (e.dxf.get("halign", 0) or e.dxf.get("valign", 0)) and e.dxf.hasattr("align_point"):
        p = e.dxf.align_point
    rot = float(e.get_rotation() if e.dxftype() == "MTEXT" else e.dxf.get("rotation", 0))
    lon, lat = tf.transform(p.x, p.y)
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lon, 7), round(lat, 7)]},
            "properties": {"layer": layer, "kind": "text", "text": text, "h": round(h, 2), "rot": round(rot, 1)}}


def _coords(pts, tol_m: float, tf) -> list[list[float]]:
    xy = [(p.x, p.y) for p in pts]
    if tol_m > 0 and len(xy) > 2:
        closed = xy[0] == xy[-1]
        xy = list(LineString(xy).simplify(tol_m, preserve_topology=False).coords)
        if closed and xy[0] != xy[-1]:
            xy.append(xy[0])
    out = []
    for x, y in xy:
        lon, lat = tf.transform(x, y)
        out.append([round(lon, 7), round(lat, 7)])
    return out


def _shape_features(e, layer: str, tol_m: float, tf) -> list[dict]:
    feats = []
    if e.dxftype() == "HATCH":
        for pth in ezpath.from_hatch(e):
            ring = _coords(list(pth.flattening(FLAT_M)), tol_m, tf)
            if len(ring) >= 3:
                if ring[0] != ring[-1]:
                    ring.append(ring[0])
                feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
                              "properties": {"layer": layer, "kind": "area"}})
        return feats
    try:
        pth = ezpath.make_path(e)
    except (TypeError, ValueError):  # 선으로 못 바꾸는 객체(점·치수 글자 등)는 건너뜀
        return feats
    for sub in pth.sub_paths():
        line = _coords(list(sub.flattening(FLAT_M)), tol_m, tf)
        if len(line) >= 2:
            feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": line},
                          "properties": {"layer": layer, "kind": "line"}})
    return feats


def to_geojson(op: Opened, epsg: int, styles: list[LayerStyle], tol_m: float = 0.3) -> dict:
    on = {s.key for s in styles if s.on}
    tf = transformer(epsg)
    feats: list[dict] = []
    for top in op.doc.modelspace():
        layer = top.dxf.layer
        if layer not in on:
            continue
        parts = disassemble.recursive_decompose([top]) if top.dxftype() in ("INSERT", "DIMENSION") else [top]
        for e in parts:
            t = e.dxftype()
            if t in ("TEXT", "MTEXT", "ATTRIB"):
                f = _text_feature(e, layer, tf)
                if f:
                    feats.append(f)
            elif t not in ("INSERT", "POINT", "ATTDEF", "VIEWPORT"):
                feats += _shape_features(e, layer, tol_m, tf)
    return {"type": "FeatureCollection", "features": feats}


def vector_bytes(fc: dict) -> bytes:
    data = json.dumps(fc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_VECTOR_BYTES:
        raise ValueError("선·글자 크기가 10MB 를 넘습니다. 레이어를 덜 고르세요")
    return data
