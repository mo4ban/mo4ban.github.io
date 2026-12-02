"""면적 단위 규칙.

- 내부 계산은 ㎡ (좌표 단위 m)
- 표시는 ha, 소수점 둘째 자리, 셋째 자리 이하 버림(절사)
- 실수 오차로 4.82가 4.8199999…가 되어 4.81로 잘리는 일을 막기 위해
  ㎡ 값을 0.001㎡ 단위로 먼저 정리한 뒤 Decimal 로 버림한다.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_DOWN, ROUND_HALF_EVEN

M2_PER_HA = Decimal(10000)
HA_STEP = Decimal("0.01")


def _m2(m2: float | Decimal) -> Decimal:
    # 0.001㎡(가로세로 3cm) 아래는 좌표 계산 잡음으로 보고 정리
    return Decimal(str(m2)).quantize(Decimal("0.001"), rounding=ROUND_HALF_EVEN)


def ha_trunc(m2: float | Decimal) -> Decimal:
    """㎡ → ha, 소수점 둘째 자리 버림."""
    return (_m2(m2) / M2_PER_HA).quantize(HA_STEP, rounding=ROUND_DOWN)


def fmt_ha(m2: float | Decimal) -> str:
    return f"{ha_trunc(m2)}ha"


def truncation_tolerance_ha(n_parts: int) -> Decimal:
    """지번별로 버림한 값의 합과 전체 버림 값의 최대 차이 (0.01ha × 지번 수 미만)."""
    return HA_STEP * max(n_parts, 1)


def sums_agree(total_m2: float, parts_m2: list[float]) -> tuple[bool, Decimal]:
    """전체 면적(버림)과 지번별 버림 합계를 비교. 절사 차이 범위면 일치."""
    total = ha_trunc(total_m2)
    parts = sum((ha_trunc(p) for p in parts_m2), Decimal(0))
    diff = total - parts
    return abs(diff) < truncation_tolerance_ha(len(parts_m2)), diff
