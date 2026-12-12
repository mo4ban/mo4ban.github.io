"""도면 겹쳐 보기 (근로자 앱): 경계추출에서 사업에 저장한 도면을 열어 레이어 목록·글꼴·레이어 스타일을 정한다.

그림 조각은 drawing_tiles.py, 선·글자는 drawing_vector.py 가 이 결과(Opened)를 받아 만든다.
"""
from __future__ import annotations
import hashlib
import re

import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import ezdxf
from ezdxf import bbox, colors

from .convert_dwg import convert
from .crs import transformer
from .layouts import _korean_font, frozen_everywhere, read_layouts

# 현장에서 필요 없는 레이어 (처음부터 꺼 둠). 이름에 이 낱말이 있으면 끔
DEFAULT_OFF = ("표제", "범례", "도곽", "지적", "지번", "JIBUN", "TITLE", "FRAME", "BORDER", "DEFPOINTS")
MAP_CODE = re.compile(r"[A-Z]?\d{4,}")  # 수치지형도 코드 레이어 (7111 등고선, F0027132 …) — 무겁고 위성과 겹침
KOREAN_FONT = "gulim.ttc"  # 굴림 (ezdxf 는 ttc 의 첫 글꼴을 씀, 굴림체와 같은 모양)
PALETTE = ("#FFD60A", "#FF3B30", "#0A84FF", "#30D158", "#C6FF00", "#FF9F0A",
           "#BF5AF2", "#FF2D95", "#64D2FF", "#FFFFFF", "#111111", "#8E8E93")
WIDTH_PX = {"thin": 1.0, "normal": 2.0, "bold": 3.5}  # z19 에서 선 굵기(화소)


@dataclass
class LayerRow:
    key: str      # 도면 레이어 이름
    name: str     # 보여 줄 이름 (처음엔 key)
    color: str    # 원래 색 '#RRGGBB'
    count: int
    on: bool


@dataclass
class LayerStyle:
    key: str
    name: str
    color: str    # '' = 원래 색
    width: str    # thin | normal | bold
    on: bool


@dataclass
class Opened:
    doc: object
    dxf: Path
    layers: list[LayerRow]
    epsg: int | None
    crs_summary: str
    bounds_xy: tuple[float, float, float, float]


def _hex(rgb) -> str:
    return "#%02X%02X%02X" % tuple(rgb)


def _layer_color(doc, name: str) -> str:
    try:
        lay = doc.layers.get(name)
        if lay.rgb:
            return _hex(lay.rgb)
        return _hex(colors.aci2rgb(abs(lay.color) or 7))
    except Exception:  # noqa: BLE001  레이어 표에 없는 레이어
        return "#FFFFFF"


def _to_dxf(path: Path, sha: str, cache_dir: Path) -> Path:
    """DWG 면 DXF 로 (같은 sha256 은 다시 안 바꿈), DXF 면 그대로"""
    if path.suffix.lower() != ".dwg":
        return path
    cache_dir.mkdir(parents=True, exist_ok=True)
    if not sha:  # 정보에 없으면 직접 계산 (도면마다 다른 변환본 — 두 작업이 한 파일을 덮어쓰지 않게)
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for blk in iter(lambda: f.read(1 << 20), b""):
                h.update(blk)
        sha = h.hexdigest()
    keep = cache_dir / f"{sha}.dxf"
    if sha and keep.is_file():
        return keep
    dxf, _how = convert(path, cache_dir / "_work")
    shutil.move(str(dxf), keep)
    return keep


def open_drawing(path: Path, info: dict, cache_dir: Path) -> Opened:
    """info = 경계추출이 함께 저장한 <이름>.도면정보.json 내용 (epsg, crs_summary, boundary_layers, sha256)"""
    dxf = _to_dxf(Path(path), info.get("sha256") or "", Path(cache_dir))
    doc = ezdxf.readfile(dxf)
    msp = doc.modelspace()
    counts = Counter(e.dxf.layer for e in msp)
    try:
        infos = read_layouts(doc)
    except Exception:  # noqa: BLE001  배치 정보가 깨져도 레이어 목록은 만든다
        infos = []
    keep_on = set(info.get("boundary_layers") or [])
    rows = []
    for name, n in sorted(counts.items()):
        up = name.upper()
        off = any(w.upper() in up for w in DEFAULT_OFF) or bool(MAP_CODE.fullmatch(up)) or frozen_everywhere(infos, name)
        rows.append(LayerRow(name, name, _layer_color(doc, name), n, name in keep_on or not off))
    ext = bbox.extents(e for e in msp if e.dxf.layer in {r.key for r in rows if r.on})
    bx = (ext.extmin.x, ext.extmin.y, ext.extmax.x, ext.extmax.y) if ext.has_data else (0.0, 0.0, 0.0, 0.0)
    return Opened(doc, dxf, rows, info.get("epsg"), info.get("crs_summary") or "", bx)


def bounds_wgs84(op: Opened, epsg: int, keys: list[str], pad_m: float = 100) -> tuple[float, float, float, float]:
    """고른 레이어 범위 + 여유(m) → (서, 남, 동, 북) 위경도"""
    ext = bbox.extents(e for e in op.doc.modelspace() if e.dxf.layer in set(keys))
    if not ext.has_data:
        raise ValueError("고른 레이어에 그릴 것이 없습니다")
    x0, y0, x1, y1 = ext.extmin.x - pad_m, ext.extmin.y - pad_m, ext.extmax.x + pad_m, ext.extmax.y + pad_m
    t = transformer(epsg)
    pts = [t.transform(x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    return min(lons), min(lats), max(lons), max(lats)


def fix_fonts(doc) -> list[str]:
    """이 PC 에 없는 글꼴·한글 큰 글꼴(SHX)을 쓰는 글자 스타일 → 굴림. 바꾼 원래 글꼴 이름들"""
    from ezdxf.fonts import fonts
    korean = KOREAN_FONT if fonts.font_manager.has_font(KOREAN_FONT) else (_korean_font() or KOREAN_FONT)
    changed = set()
    for st in doc.styles:
        font = (st.dxf.font or "").strip()
        has_big = st.dxf.hasattr("bigfont") and st.dxf.bigfont
        if not font and not has_big:
            continue
        if has_big or not fonts.font_manager.has_font(font):
            if font:
                changed.add(font)
            st.dxf.font = korean
            if st.dxf.hasattr("bigfont"):
                st.dxf.discard("bigfont")
    return sorted(changed)


def check_styles(styles: list[LayerStyle]) -> None:
    for s in styles:
        if s.color not in PALETTE and s.color != "":
            raise ValueError(f"'{s.name}' 색은 고를 수 있는 색이 아닙니다")
        if s.width not in WIDTH_PX:
            raise ValueError(f"'{s.name}' 선 굵기는 가늘게·보통·굵게 중 하나")
        if not s.name.strip() or len(s.name) > 40:
            raise ValueError("레이어 이름은 1~40자")


def effective_color(style: LayerStyle, row: LayerRow) -> str:
    return style.color or row.color
