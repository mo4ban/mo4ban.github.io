"""도면 겹쳐 보기 '그림 조각': 도면을 웹 메르카토르 타일(256 px 투명 PNG) 묶음(zip)으로.

z19 를 8×8 타일(2048 px) 블록으로 나눠, 블록마다
  1) 메르카토르 화소 격자(33×33)를 도면 좌표로 바꾸고 나머지는 쌍선형 보간 (좌표계 회전·축척을 화소 단위로 맞춤)
  2) 그 범위에 걸치는 켜진 레이어 객체만 ezdxf+matplotlib 로 투명 바탕에 그림 (글꼴은 굴림, 색·굵기는 레이어 스타일)
  3) 1) 의 좌표로 화소를 뽑아 256 px 타일로 자르고, 완전히 투명한 타일은 버림
z18~14 는 아래 단계 네 칸을 붙여 반으로 줄인다.
"""
from __future__ import annotations

import io
import math
import zipfile
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

from .crs import transformer
from .drawing_overlay import WIDTH_PX, LayerStyle, Opened, bounds_wgs84, effective_color, fix_fonts

MAX_TILES_BYTES = 200 * 1024 * 1024
TILE = 256
BLOCK = 8            # 블록 = 8×8 타일
GRID = 33            # 블록 화소를 도면 좌표로 바꿀 때 실제로 계산하는 격자 (나머지는 보간)
FILL_ALPHA = "40"    # 칠한 해치·면은 위성이 비치게 (#RRGGBBAA)


def _projected_over(written: int, done: int, total: int, cap: int) -> bool:
    """z19 를 일부만 그렸을 때 끝까지 그리면 한도를 넉넉히 넘을지 (아래 줌 몫 1/3 포함, 20% 여유).
    큰 도면이 15분 넘게 그린 뒤에야 '넘습니다' 를 알리던 것 — 15% 넘게 그린 뒤부터 판단"""
    if total <= 0 or done / total < 0.15:
        return False
    return written / (done / total) * 1.33 > cap * 1.2


def tile_range(bounds: tuple[float, float, float, float], z: int) -> tuple[int, int, int, int]:
    w, s, e, n = bounds
    x0, y0 = _tile_xy(w, n, z)
    x1, y1 = _tile_xy(e, s, z)
    return x0, y0, x1, y1


def _tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    k = 2 ** z
    x = int((lon + 180.0) / 360.0 * k)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * k)
    return min(max(x, 0), k - 1), min(max(y, 0), k - 1)


def _pixel_lonlat(px: np.ndarray, py: np.ndarray, z: int) -> tuple[np.ndarray, np.ndarray]:
    size = TILE * 2 ** z
    lon = px / size * 360.0 - 180.0
    lat = np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * py / size))))
    return lon, lat


def _block_grid(bx: int, by: int, z: int, inv) -> tuple[np.ndarray, np.ndarray]:
    """블록(왼쪽 위 타일 bx,by) 위 GRID×GRID 격자점의 도면 좌표 (블록 가장자리 포함)"""
    g = np.arange(GRID) * (TILE * BLOCK / (GRID - 1))
    gx, gy = np.meshgrid(bx * TILE + g, by * TILE + g)
    lon, lat = _pixel_lonlat(gx, gy, z)
    X, Y = inv.transform(lon, lat)
    return np.asarray(X).reshape(GRID, GRID), np.asarray(Y).reshape(GRID, GRID)


def _interp(A: np.ndarray) -> np.ndarray:
    """격자 값 → 블록 화소 중심마다 (2048×2048, 쌍선형). 비싸서 그릴 것이 있는 블록에만"""
    n = TILE * BLOCK
    step = n / (GRID - 1)
    f = (np.arange(n) + 0.5) / step
    i0 = np.clip(f.astype(int), 0, GRID - 2)
    t = (f - i0)[None, :]
    u = (f - i0)[:, None]
    a = A[np.ix_(i0, i0)]
    b = A[np.ix_(i0, i0 + 1)]
    c = A[np.ix_(i0 + 1, i0)]
    d = A[np.ix_(i0 + 1, i0 + 1)]
    return (a * (1 - t) + b * t) * (1 - u) + (c * (1 - t) + d * t) * u


class _Painter:
    """켜진 레이어 객체를 도면 좌표 범위 하나에 그려 RGBA 배열로"""

    def __init__(self, op: Opened, styles: list[LayerStyle]):
        from ezdxf import bbox
        from ezdxf.addons.drawing import RenderContext
        self.doc = op.doc
        fix_fonts(self.doc)
        rows = {r.key: r for r in op.layers}
        self.style = {s.key: s for s in styles if s.on}
        self.color = {k: effective_color(s, rows[k]) if k in rows else (s.color or "#FFFFFF")
                      for k, s in self.style.items()}
        cache = bbox.Cache()
        ents, boxes = [], []
        for e in self.doc.modelspace():
            if e.dxf.layer not in self.style:
                continue
            b = bbox.extents([e], cache=cache, fast=True)
            if b.has_data:
                ents.append(e)
                boxes.append((b.extmin.x, b.extmin.y, b.extmax.x, b.extmax.y))
        self.ents = ents
        self.boxes = np.array(boxes, dtype=float).reshape(-1, 4)
        self.ctx = RenderContext(self.doc)
        self.ctx.set_current_layout(self.doc.modelspace())

    def _override(self, entity, props):
        key = entity.dxf.layer
        st = self.style.get(key)
        if st is None:
            return
        col = self.color[key] if st.color or not props.color else props.color
        if not st.color and _dark(col):
            col = "#FFFFFF"  # 검은 선은 위성 위에서 안 보임 → 흰색 (원래 색일 때만)
        if entity.dxftype() in ("HATCH", "SOLID", "MPOLYGON", "TRACE"):
            col = col[:7] + FILL_ALPHA
        props.color = col
        props.lineweight = WIDTH_PX[st.width] * 25.4 / 72.0  # mm → 72 dpi 에서 화소

    def hits(self, x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
        b = self.boxes
        return (b[:, 0] <= x1) & (b[:, 2] >= x0) & (b[:, 1] <= y1) & (b[:, 3] >= y0)

    def paint(self, x0: float, y0: float, x1: float, y1: float, px_per_m: float) -> np.ndarray | None:
        hit = self.hits(x0, y0, x1, y1)
        if not hit.any():
            return None
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from ezdxf.addons.drawing import Frontend
        from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration, LineweightPolicy
        from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
        w = max(1, int(math.ceil((x1 - x0) * px_per_m)))
        h = max(1, int(math.ceil((y1 - y0) * px_per_m)))
        fig = plt.figure(figsize=(w / 72.0, h / 72.0), dpi=72)
        try:
            fig.patch.set_alpha(0)
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_axis_off()
            ax.patch.set_alpha(0)
            cfg = Configuration(background_policy=BackgroundPolicy.OFF, lineweight_policy=LineweightPolicy.ABSOLUTE,
                                lineweight_scaling=1.0)
            fe = Frontend(self.ctx, MatplotlibBackend(ax, adjust_figure=False), config=cfg)
            fe.push_property_override_function(self._override)
            fe.draw_entities([self.ents[i] for i in np.nonzero(hit)[0]])
            ax.set_xlim(x0, x1)
            ax.set_ylim(y0, y1)
            ax.set_aspect("auto")
            fig.canvas.draw()
            return np.asarray(fig.canvas.buffer_rgba()).copy()
        finally:
            plt.close(fig)


def _dark(col: str) -> bool:
    try:
        r, g, b = int(col[1:3], 16), int(col[3:5], 16), int(col[5:7], 16)
    except (ValueError, IndexError):
        return False
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 30


def _png(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr, "RGBA").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def render_tiles(op: Opened, epsg: int, styles: list[LayerStyle], out_zip: Path,
                 progress: Callable[[float], None] = lambda p: None, zmin: int = 14, zmax: int = 19) -> dict:
    keys = [s.key for s in styles if s.on]
    bounds = bounds_wgs84(op, epsg, keys, pad_m=100)
    painter = _Painter(op, styles)
    inv = transformer(4326, epsg)
    x0, y0, x1, y1 = tile_range(bounds, zmax)
    bxs = range(x0 - x0 % BLOCK, x1 + 1, BLOCK)
    bys = range(y0 - y0 % BLOCK, y1 + 1, BLOCK)
    total = max(1, len(bxs) * len(bys))
    level: dict[tuple[int, int], bytes] = {}  # 이 단계 타일 (PNG 로 줄여 둠 — 큰 도면에서 메모리 몇 GB 쓰던 것)
    out_zip = Path(out_zip)
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_STORED) as zf:
        def put(z, x, y, arr) -> bytes:
            nonlocal count
            data = _png(arr)
            zf.writestr(f"{z}/{x}/{y}.png", data)
            count += 1
            if out_zip.stat().st_size > MAX_TILES_BYTES:
                raise ValueError("그림 조각이 200MB 를 넘습니다. 레이어를 덜 고르세요")
            return data

        done = 0
        for by in bys:
            for bx in bxs:
                Xg, Yg = _block_grid(bx, by, zmax, inv)
                xa, xb, ya, yb = float(Xg.min()), float(Xg.max()), float(Yg.min()), float(Yg.max())
                img = None
                if painter.hits(xa, ya, xb, yb).any():  # 그릴 것이 없으면 화소 좌표 계산도 안 함
                    img = painter.paint(xa, ya, xb, yb, (TILE * BLOCK) / max(xb - xa, 1e-6))
                if img is not None:
                    X, Y = _interp(Xg), _interp(Yg)
                    hgt, wid = img.shape[:2]
                    cols = np.clip(((X - xa) / (xb - xa) * wid).astype(int), 0, wid - 1)
                    rows = np.clip(((yb - Y) / (yb - ya) * hgt).astype(int), 0, hgt - 1)
                    blk = img[rows, cols]
                    for j in range(BLOCK):
                        for i in range(BLOCK):
                            tx, ty = bx + i, by + j
                            if not (x0 <= tx <= x1 and y0 <= ty <= y1):
                                continue
                            t = blk[j * TILE:(j + 1) * TILE, i * TILE:(i + 1) * TILE]
                            if t[..., 3].any():
                                level[(tx, ty)] = put(zmax, tx, ty, np.ascontiguousarray(t))
                done += 1
                progress(0.85 * done / total)
                if _projected_over(out_zip.stat().st_size, done, total, MAX_TILES_BYTES):
                    raise ValueError("그림 조각이 200MB 를 넘습니다. 레이어를 덜 고르세요")
        for z in range(zmax - 1, zmin - 1, -1):
            kids: dict[tuple[int, int], list[tuple[int, int]]] = {}
            for x, y in level:
                kids.setdefault((x // 2, y // 2), []).append((x, y))
            nxt: dict[tuple[int, int], bytes] = {}
            for (px, py), ks in kids.items():  # 부모 하나씩 (한꺼번에 펼치지 않음)
                big = np.zeros((TILE * 2, TILE * 2, 4), np.uint8)
                for x, y in ks:
                    ox, oy = (x % 2) * TILE, (y % 2) * TILE
                    big[oy:oy + TILE, ox:ox + TILE] = np.asarray(Image.open(io.BytesIO(level[(x, y)])).convert("RGBA"))
                small = np.asarray(Image.fromarray(big, "RGBA").resize((TILE, TILE), Image.LANCZOS))
                if small[..., 3].any():
                    nxt[(px, py)] = put(z, px, py, small)
            level = nxt
            progress(0.85 + 0.15 * (zmax - z) / max(1, zmax - zmin))
    progress(1.0)
    return {"tiles": count, "bytes": out_zip.stat().st_size}
