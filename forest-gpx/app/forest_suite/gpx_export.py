"""경계를 WGS84 GPX 트랙으로 저장한다. 구역마다 트랙 1개, 마지막 점 = 첫 점."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from .crs import transformer

BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_filename(name: str) -> str:
    s = BAD.sub("_", name).strip().rstrip(".")
    s = re.sub(r"\s+", " ", s)
    return s or "사업대상지"


def unique_path(folder: Path, stem: str, ext: str) -> Path:
    p = folder / f"{stem}{ext}"
    n = 2
    while p.exists():
        p = folder / f"{stem} ({n}){ext}"
        n += 1
    return p


def to_gpx(rings_xy: list[list[tuple[float, float]]], epsg: int, project: str,
           waypoints: list[tuple[str, float, float, str]] | None = None) -> str:
    """waypoints: (이름, x, y, 설명) — 도면 좌표."""
    tr = transformer(epsg)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<gpx version="1.1" creator="forest-suite" xmlns="http://www.topografix.com/GPX/1/1">',
           f"  <metadata><name>{escape(project)}</name>"
           f"<time>{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}</time></metadata>"]
    for name, x, y, desc in waypoints or []:
        lon, lat = tr.transform(x, y)
        out.append(f'  <wpt lat="{lat:.8f}" lon="{lon:.8f}"><name>{escape(name)}</name><desc>{escape(desc)}</desc></wpt>')
    for i, ring in enumerate(rings_xy, 1):
        # 항목은 점 목록이거나 (이름, 점 목록[, 닫기]). 이름이 있으면 '사업명_이름' 으로 쓴다 (예: 구역1_제외1)
        # 닫기=False 는 열린 선(운재로 등) — 끝점을 첫 점에 잇지 않는다
        closed = True
        if isinstance(ring, tuple) and isinstance(ring[0], str):
            label, ring, *rest = ring
            closed = rest[0] if rest else True
        else:
            label = f"구역{i}"
        pts = list(ring)
        if closed and pts[0] != pts[-1]:
            pts.append(pts[0])
        name = project if len(rings_xy) == 1 else f"{project}_{label}"
        out.append(f"  <trk><name>{escape(name)}</name><trkseg>")
        for x, y in pts:
            lon, lat = tr.transform(x, y)
            out.append(f'    <trkpt lat="{lat:.8f}" lon="{lon:.8f}"/>')
        out.append("  </trkseg></trk>")
    out.append("</gpx>")
    return "\n".join(out) + "\n"


def write_gpx(rings_xy, epsg: int, project: str, folder: Path, waypoints=None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = unique_path(folder, safe_filename(project), ".gpx")
    p.write_text(to_gpx(rings_xy, epsg, project, waypoints), encoding="utf-8")
    return p


def read_gpx_points(path: Path) -> list[list[tuple[float, float]]]:
    import xml.etree.ElementTree as ET
    ns = {"g": "http://www.topografix.com/GPX/1/1"}
    root = ET.parse(path).getroot()
    return [[(float(p.get("lon")), float(p.get("lat"))) for p in seg.findall("g:trkpt", ns)]
            for seg in root.iter("{http://www.topografix.com/GPX/1/1}trkseg")]
