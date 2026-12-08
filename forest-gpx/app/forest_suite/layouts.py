"""배치(종이 공간) 정보: 인쇄되는 화면 범위, 표제란(공사명·위치), 범례, 배치 그림.

경계 레이어를 고를 때 참고한다.
- 뷰포트가 보여 주는 모형 범위 안에 있는 닫힌 도형 → 실제로 인쇄되는 사업 경계일 가능성이 높다
- 뷰포트에서 꺼 둔(동결) 레이어 → 인쇄되지 않는 보조선
- 표제란의 '위치 : ○○군 ○○면 ○○리 산00' → 좌표계 판정용 사업지 위치
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from shapely.geometry import box


@dataclass
class Viewport:
    bbox: tuple[float, float, float, float]  # 모형 좌표 범위
    frozen: list[str] = field(default_factory=list)


@dataclass
class LayoutInfo:
    name: str
    viewports: list[Viewport]
    texts: list[str]
    location: str | None = None   # 표제란 '위치'
    project: str | None = None    # 표제란 '공사명/사업명' 다음 줄
    legend: list[str] = field(default_factory=list)


def _txt(e) -> str:
    try:
        s = e.plain_text() if e.dxftype() == "MTEXT" else e.dxf.text
    except Exception:
        return ""
    return re.sub(r"\s+", " ", (s or "").replace("\n", " ")).strip()


def _viewports(lay) -> list[Viewport]:
    out = []
    for v in lay.query("VIEWPORT"):
        if v.dxf.get("id", 0) == 1:  # 배치 전체를 나타내는 기본 뷰포트
            continue
        try:
            c = v.dxf.view_center_point
            h = float(v.dxf.view_height)
            w = h * float(v.dxf.width) / max(float(v.dxf.height), 1e-9)
            if h <= 0 or w <= 0:
                continue
            frozen = list(getattr(v, "frozen_layers", []) or [])
            out.append(Viewport((c.x - w / 2, c.y - h / 2, c.x + w / 2, c.y + h / 2), frozen))
        except Exception:
            continue
    return out


LOC_RE = re.compile(r"^(?:위\s*치|사업\s*위치|소재지)\s*[:：]\s*(.+)$")


def read_layouts(doc) -> list[LayoutInfo]:
    infos = []
    for lay in doc.layouts:
        if lay.name == "Model" or len(lay) == 0:
            continue
        items = []  # (y, x, layer, text)
        for e in lay:
            t = e.dxftype()
            if t in ("TEXT", "MTEXT"):
                s = _txt(e)
                if s:
                    items.append((e.dxf.insert.y, e.dxf.insert.x, e.dxf.layer, s))
            elif t == "INSERT":
                for a in getattr(e, "attribs", []):
                    s = _txt(a)
                    if s:
                        items.append((a.dxf.insert.y, a.dxf.insert.x, a.dxf.layer, s))
        texts = [s for *_r, s in items]
        loc = next((m.group(1).strip() for s in texts if (m := LOC_RE.match(s))), None)
        legend = [s for _y, _x, L, s in items if "범례" in L and "범례" not in s.replace(" ", "")
                  and not re.search(r"TEL|FAX|\d{3,}-\d{3,}|도\s|로\s\d", s)]
        infos.append(LayoutInfo(lay.name, _viewports(lay), texts, loc, None, legend[:20]))
    return infos


def viewport_hits(infos: list[LayoutInfo], rings) -> tuple[int, int]:
    """닫힌 도형 중 몇 개가 인쇄 범위(뷰포트) 안에 있는지 (안에 있는 수, 전체)."""
    boxes = [box(*v.bbox) for li in infos for v in li.viewports]
    if not boxes:
        return 0, len(rings)
    n = sum(1 for r in rings if any(b.contains(r.geom.representative_point()) for b in boxes))
    return n, len(rings)


def frozen_everywhere(infos: list[LayoutInfo], layer: str) -> bool:
    vps = [v for li in infos for v in li.viewports]
    return bool(vps) and all(layer in v.frozen for v in vps)


KOREAN_FONTS = ["malgun.ttf", "NanumGothic.ttf", "NotoSansCJK-Regular.ttc", "NotoSansKR-Regular.otf", "gulim.ttc"]


def _korean_font() -> str | None:
    from ezdxf.fonts import fonts
    for f in KOREAN_FONTS:
        try:
            if fonts.font_manager.has_font(f):
                return f
        except Exception:
            pass
    return None


def render_layout(doc, name: str, out: Path, dpi: int = 110) -> Path:
    """배치 하나를 PNG 로. 한글이 네모로 깨지지 않게 글꼴을 한글 글꼴로 바꿔서 그린다."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import Frontend, RenderContext
    from ezdxf.addons.drawing.config import BackgroundPolicy, Configuration
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend

    font = _korean_font()
    if font:
        for st in doc.styles:
            st.dxf.font = font
            if st.dxf.hasattr("bigfont"):
                st.dxf.discard("bigfont")
    lay = doc.layouts.get(name)
    fig = plt.figure(figsize=(16.5, 11.7), dpi=dpi)
    ax = fig.add_axes([0, 0, 1, 1])
    ctx = RenderContext(doc)
    ctx.set_current_layout(lay)
    Frontend(ctx, MatplotlibBackend(ax), config=Configuration(background_policy=BackgroundPolicy.WHITE)) \
        .draw_layout(lay, finalize=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=dpi)
    plt.close(fig)
    return out
