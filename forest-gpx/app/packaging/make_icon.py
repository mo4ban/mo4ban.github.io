"""프로그램 아이콘(packaging/icon.ico)과 화면 로고(web/logo.svg)를 같은 그림으로 만든다.

그림: 짙은 솔잎색 바탕 위에 침엽수 한 그루, 그 둘레를 감싸는 점선 고리(사업 경계·측량을 뜻함)와 위치 점.
작은 크기(16·24px)에서는 경계선을 빼고 나무만 크게 그려 알아보기 쉽게 한다.
실행: python packaging/make_icon.py
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
BG_TOP, BG_BOT = (0x2F, 0x6E, 0x52), (0x17, 0x3B, 0x2C)
TREE = (0xF4, 0xF7, 0xF2)
LINE = (0xF2, 0x8A, 0x5C)
DOT = (0xFF, 0xD2, 0x6E)

# 256 좌표계
TREE_FULL = [[(128, 62), (100, 104), (156, 104)], [(128, 86), (90, 136), (166, 136)], [(128, 114), (80, 170), (176, 170)]]
TRUNK_FULL = (119, 168, 137, 190)
TREE_SMALL = [[(128, 30), (80, 100), (176, 100)], [(128, 66), (64, 154), (192, 154)], [(128, 110), (48, 206), (208, 206)]]
TRUNK_SMALL = (112, 204, 144, 236)


def render(size: int) -> Image.Image:
    s = 8  # 크게 그려 줄이면 가장자리가 매끈하다
    n = 256 * s
    small = size <= 24
    grad = Image.new("RGB", (1, n))
    for y in range(n):
        t = y / (n - 1)
        grad.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOT)))
    bg = grad.resize((n, n))
    mask = Image.new("L", (n, n), 0)
    r = (20 if small else 56) * s
    pad = 0 if small else 8 * s
    ImageDraw.Draw(mask).rounded_rectangle((pad, pad, n - pad, n - pad), r, fill=255)
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    im.paste(bg, (0, 0), mask)
    d = ImageDraw.Draw(im)
    P = lambda pts: [(x * s, y * s) for x, y in pts]  # noqa: E731
    if not small:
        # 점선 고리: 원을 같은 간격의 호 조각으로
        cx, cy, rr, w = 128 * s, 128 * s, 96 * s, 9 * s
        box = (cx - rr, cy - rr, cx + rr, cy + rr)
        for k in range(18):
            st = k * 20 - 90 + 4
            if 300 <= (st + 90) % 360 <= 340:  # 위치 점 자리는 비움
                continue
            d.arc(box, st, st + 12, fill=LINE, width=w)
        a = math.radians(-50)
        px, py = cx + rr * math.cos(a), cy + rr * math.sin(a)
        d.ellipse((px - 15 * s, py - 15 * s, px + 15 * s, py + 15 * s), fill=DOT, outline=LINE, width=6 * s)
    for tri in (TREE_SMALL if small else TREE_FULL):
        d.polygon(P(tri), fill=TREE)
    tx0, ty0, tx1, ty1 = TRUNK_SMALL if small else TRUNK_FULL
    d.rectangle((tx0 * s, ty0 * s, tx1 * s, ty1 * s), fill=TREE)
    return im.resize((size, size), Image.LANCZOS)


def svg() -> str:
    tri = "".join(f'<polygon points="{" ".join(f"{x},{y}" for x, y in t)}"/>' for t in TREE_FULL)
    x0, y0, x1, y1 = TRUNK_FULL
    a = math.radians(-50)
    px, py = 128 + 96 * math.cos(a), 128 + 96 * math.sin(a)
    hexc = lambda c: "#%02X%02X%02X" % c  # noqa: E731
    circ = 2 * math.pi * 96
    seg = circ / 18
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">'
        '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0" stop-color="{hexc(BG_TOP)}"/><stop offset="1" stop-color="{hexc(BG_BOT)}"/>'
        '</linearGradient></defs>'
        '<rect x="8" y="8" width="240" height="240" rx="56" fill="url(#g)"/>'
        f'<circle cx="128" cy="128" r="96" fill="none" stroke="{hexc(LINE)}" stroke-width="9" stroke-linecap="round" '
        f'stroke-dasharray="{seg * 12 / 20:.2f} {seg * 8 / 20:.2f}" transform="rotate(-86 128 128)"/>'
        f'<circle cx="{px:.1f}" cy="{py:.1f}" r="15" fill="{hexc(DOT)}" stroke="{hexc(LINE)}" stroke-width="6"/>'
        f'<g fill="{hexc(TREE)}">{tri}<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}"/></g>'
        '</svg>\n')


def main() -> None:
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    imgs = [render(n) for n in sizes]
    imgs[-1].save(ROOT / "packaging" / "icon.ico", sizes=[(n, n) for n in sizes], append_images=imgs[:-1])
    imgs[-1].save(ROOT / "packaging" / "icon.png")
    (ROOT / "web" / "logo.svg").write_text(svg(), encoding="utf-8")
    render(32).save(ROOT / "web" / "favicon.png")


if __name__ == "__main__":
    main()
