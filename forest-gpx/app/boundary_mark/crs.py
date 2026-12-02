"""좌표계 판정 (주 후보 5174 / 5186, 그 밖의 원점은 경고용).

DXF 에는 좌표계 정보가 없으므로 근거를 모아 점수로 판정한다.
- 근거 1 (오프라인): 그 좌표계로 놓았을 때 대한민국 범위 안인가
- 근거 2 (오프라인): 사용자가 준 사업지 대략 위치(위경도)와 가까운가
- 근거 3 (브이월드): 그 위치의 실제 지번이 도면/설계 지번과 맞는가  ← 가장 강한 근거
같은 숫자를 5174/5186 으로 해석하면 약 100km 남북으로 어긋나므로, 근거 3이 있으면 거의 확정된다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from pyproj import Transformer

MAIN = [5174, 5186]
OTHERS = [5173, 5175, 5176, 5177, 5185, 5187, 5188]  # 서부·제주·동부·동해 원점 (경고용)
NAMES = {5174: "Korean 1985 수정 중부원점 (Bessel)", 5186: "Korea 2000 중부원점 2010 (GRS80)",
         5173: "Korean 1985 수정 서부", 5175: "Korean 1985 수정 제주", 5176: "Korean 1985 수정 동부",
         5177: "Korean 1985 수정 동해", 5185: "Korea 2000 서부", 5187: "Korea 2000 동부",
         5188: "Korea 2000 동해"}
# 남한 육지+연안의 넉넉한 범위
KOREA = (124.5, 33.0, 131.0, 38.65)

_tr_cache: dict[tuple[int, int], Transformer] = {}


def transformer(src: int, dst: int = 4326) -> Transformer:
    k = (src, dst)
    if k not in _tr_cache:
        _tr_cache[k] = Transformer.from_crs(src, dst, always_xy=True)
    return _tr_cache[k]


def to_wgs84(epsg: int, x: float, y: float) -> tuple[float, float]:
    return transformer(epsg).transform(x, y)


def in_korea(lon: float, lat: float) -> bool:
    return KOREA[0] <= lon <= KOREA[2] and KOREA[1] <= lat <= KOREA[3]


def proj_self_test() -> tuple[bool, str]:
    """설치된 PROJ 가 5174 를 표준 7변수(towgs84)와 같은 결과로 변환하는지 점검."""
    ref = Transformer.from_crs(
        "+proj=tmerc +lat_0=38 +lon_0=127.0028902777778 +k=1 +x_0=200000 +y_0=500000 +ellps=bessel "
        "+units=m +towgs84=-115.80,474.99,674.11,1.16,-2.31,-1.63,6.43 +no_defs", 4326, always_xy=True)
    from pyproj import Geod
    p = (205000, 450000)
    a = to_wgs84(5174, *p)
    b = ref.transform(*p)
    d = Geod(ellps="WGS84").inv(a[0], a[1], b[0], b[1])[2]
    return d < 1.0, f"5174 변환 자체점검: 표준 7변수와 차이 {d:.3f}m"


@dataclass
class Hypothesis:
    epsg: int
    lon: float
    lat: float
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)


@dataclass
class CrsResult:
    epsg: int | None
    decided: bool
    hypotheses: list[Hypothesis]
    warnings: list[str]

    def summary(self) -> str:
        if self.decided:
            return f"EPSG:{self.epsg} ({NAMES[self.epsg]})"
        return "판정 보류 — 브이월드 대조 또는 사업지 위치 입력 필요"


def judge(cx: float, cy: float, hint_lonlat: tuple[float, float] | None = None,
          vworld_scores: dict[int, float] | None = None) -> CrsResult:
    """(cx, cy) = 경계 중심 좌표. vworld_scores = {epsg: 0~1 지번 일치율}."""
    hs = []
    for epsg in MAIN:
        lon, lat = to_wgs84(epsg, cx, cy)
        h = Hypothesis(epsg, lon, lat)
        if in_korea(lon, lat):
            h.score += 1
            h.reasons.append(f"위경도 {lat:.5f}, {lon:.5f} — 대한민국 범위 안")
        else:
            h.score -= 5
            h.reasons.append(f"위경도 {lat:.5f}, {lon:.5f} — 대한민국 범위 밖")
        if hint_lonlat:
            from pyproj import Geod
            d = Geod(ellps="WGS84").inv(lon, lat, *hint_lonlat)[2] / 1000
            if d < 20:
                h.score += 3
            elif d > 50:
                h.score -= 3
            h.reasons.append(f"사업지 위치에서 {d:.1f}km")
        if vworld_scores and epsg in vworld_scores:
            s = vworld_scores[epsg]
            h.score += 6 * s - 2
            h.reasons.append(f"브이월드 지번 일치율 {s:.0%}")
        hs.append(h)
    hs.sort(key=lambda h: -h.score)
    best, second = hs[0], hs[1]
    decided = best.score - second.score >= 3
    warnings = []
    if all(h.score < 0 for h in hs):
        for epsg in OTHERS:
            lon, lat = to_wgs84(epsg, cx, cy)
            if in_korea(lon, lat):
                warnings.append(f"5174/5186 이 아닐 수 있습니다. EPSG:{epsg}({NAMES[epsg]})로 보면 {lat:.4f}, {lon:.4f}")
        decided = False
    return CrsResult(best.epsg if decided else None, decided, hs, warnings)


def mixed_layers(layer_median_y: dict[str, float], boundary_y: float, jump: float = 60000) -> list[str]:
    """경계와 Y 가 약 10만 m 차이 나는 레이어 → 다른 좌표계로 그린 것일 가능성."""
    out = []
    for name, y in layer_median_y.items():
        if y is not None and abs(y - boundary_y) > jump and abs(abs(y - boundary_y) - 100000) < 40000:
            out.append(name)
    return out
