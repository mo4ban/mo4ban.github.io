"""낙찰률 적용 원가계산서와 예상수익.

- 낙찰 적용 비율 = 낙찰금액 ÷ 설계 도급액 (낙찰금액을 모르면 입력한 비율을 그대로 씀)
- 항목별 낙찰 적용 금액 = 설계 금액 × 비율 (원 단위 버림)
- 예상 지출 = 낙찰 적용 금액 × 투입률(%)   ← 사용자가 '재료비 90% 사용'처럼 미리 정함
- 예상수익 = 낙찰 적용 공급가액 - 예상 지출 합계  (부가가치세는 받아서 내는 돈이라 수익에서 뺌)
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from .designbook import DesignBook

KIND_NAMES = {"material": "재료비", "labor": "노무비", "expense": "경비", "overhead": "일반관리비", "profit": "이윤"}
# 처음 쓰는 기본 투입률(%) — 화면에서 바꾸고 저장해 쓴다
DEFAULT_USE = {"material": 100.0, "labor": 100.0, "expense": 100.0, "overhead": 100.0, "profit": 0.0}
PRESET_FILE = Path.home() / ".boundary_mark" / "presets.json"
ITEM_KINDS = ("material", "labor", "expense", "overhead", "profit")


def award_ratio(book: DesignBook, award_amount: int | None = None, award_rate: float | None = None) -> tuple[float, str]:
    """(적용 비율, 설명). 낙찰금액이 있으면 설계 도급액 대비, 없으면 입력한 낙찰률."""
    if award_amount and book.contract:
        return award_amount / book.contract, f"낙찰금액 {award_amount:,}원 ÷ 설계 도급액 {book.contract:,}원"
    if award_rate:
        r = award_rate / 100 if award_rate > 1.5 else award_rate
        return r, f"낙찰률 {r * 100:.3f}% (예정가격 대비 값을 설계금액에 그대로 적용한 근사치)"
    return 1.0, "낙찰 정보 없음: 설계금액 그대로"


def _vat_of(supply: int, book: DesignBook, design_sum: int) -> int:
    """부가세 = 공급가액 × (설계서 부가세 ÷ 설계서 공급가액), 원 미만 버림 (보통 10%)."""
    vat_d = book.vat or 0
    return supply * vat_d // design_sum if vat_d and design_sum else 0


def _applied_amounts(items: list, ratio: float, book: DesignBook, target: int | None) -> tuple[list[int], int]:
    """항목별 낙찰 적용 금액과 부가세.
    낙찰금액(target)이 있으면 적용 도급액(공급가액 + 부가세)이 낙찰금액과 원 단위까지 같게 맞춘다.
    이윤을 뺀 항목은 비율대로(원 미만 버림), 부가세는 공급가액에 설계서 비율로 계산하고,
    맞지 않는 끝수는 부가세·공급가액 계산을 바꾸지 않고 이윤으로 조절한다 (사용자 지시)."""
    design_sum = sum(l.amount for l in items)
    applied = [math.floor(l.amount * ratio) for l in items]
    if not target or not design_sum or not applied:
        return applied, math.floor((book.vat or 0) * ratio)
    pi = next((i for i, l in enumerate(items) if l.kind == "profit"), max(range(len(items)), key=lambda i: items[i].amount))
    vat_d = book.vat or 0
    s0 = target * design_sum // (design_sum + vat_d) if vat_d else target
    supply = next((x for x in sorted(range(s0 - 3, s0 + 4), key=lambda x: abs(x - s0))
                   if x + _vat_of(x, book, design_sum) == target), None)
    if supply is None:  # 부가세 끝수 때문에 딱 맞는 공급가액이 없으면 가장 가까운 값
        supply = s0
    vat = target - supply
    applied[pi] = supply - (sum(applied) - applied[pi])
    return applied, vat


def analyze(book: DesignBook, ratio: float, use: dict[str, float] | None = None, target: int | None = None) -> dict:
    """use: 항목 이름 또는 종류(material…)별 투입률 %. 항목 이름이 종류보다 우선.
    target: 낙찰금액 (있으면 적용 도급액을 이 금액에 딱 맞춘다)."""
    use = use or {}
    rows, spend_sum, supply_applied = [], 0, 0
    items = [l for l in book.cost if l.kind in ITEM_KINDS]
    amounts, vat_applied = _applied_amounts(items, ratio, book, target if (target and book.contract) else None)
    for l, applied in zip(items, amounts):
        pct = float(use.get(l.label, use.get(l.kind, DEFAULT_USE[l.kind])))
        spend = math.floor(applied * pct / 100)
        rows.append({"label": l.label, "kind": l.kind, "kind_name": KIND_NAMES[l.kind], "design": l.amount,
                     "applied": applied, "use_pct": pct, "spend": spend, "remain": applied - spend})
        spend_sum += spend
        supply_applied += applied
    by_kind = {}
    for r in rows:
        k = by_kind.setdefault(r["kind"], {"name": r["kind_name"], "design": 0, "applied": 0, "spend": 0, "remain": 0})
        for f in ("design", "applied", "spend", "remain"):
            k[f] += r[f]
    profit = supply_applied - spend_sum
    return {"ratio": ratio, "rows": rows, "by_kind": by_kind,
            "design_supply": sum(r["design"] for r in rows), "supply_applied": supply_applied,
            "vat_applied": vat_applied, "contract_applied": supply_applied + vat_applied,
            "spend": spend_sum, "profit": profit,
            "margin_pct": (profit / supply_applied * 100) if supply_applied else 0.0}


# ---------- 투입률 프리셋 ----------
# 기본 제공 프리셋 (예시 값 — 회사 실정에 맞게 고쳐 '내 프리셋'으로 저장해 쓴다). 지우거나 덮어쓸 수 없음.
BUILTIN_PRESETS = {
    "설계 그대로 (100%)": {"material": 100, "labor": 100, "expense": 100, "overhead": 100, "profit": 0},
    "보수적": {"material": 100, "labor": 95, "expense": 95, "overhead": 60, "profit": 0},
    "보통": {"material": 95, "labor": 85, "expense": 85, "overhead": 30, "profit": 0},
    "적극적": {"material": 90, "labor": 75, "expense": 75, "overhead": 10, "profit": 0},
}


def _user_presets() -> dict:
    try:
        data = json.loads(PRESET_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write(data: dict) -> None:
    PRESET_FILE.parent.mkdir(parents=True, exist_ok=True)
    PRESET_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_presets() -> dict:
    """{'builtin': {...}, 'user': {...}, 'default': 이름}"""
    data = _user_presets()
    user = {k: v for k, v in data.items() if not k.startswith("_") and k not in BUILTIN_PRESETS}
    default = data.get("_default") if data.get("_default") in {**BUILTIN_PRESETS, **user} else "보통"
    return {"builtin": BUILTIN_PRESETS, "user": user, "default": default}


def save_preset(name: str, use: dict[str, float]) -> dict:
    if name in BUILTIN_PRESETS:
        raise ValueError("기본 제공 프리셋과 같은 이름은 쓸 수 없습니다. 다른 이름으로 저장하세요.")
    data = _user_presets()
    data[name] = {k: float(v) for k, v in use.items()}
    _write(data)
    return load_presets()


def delete_preset(name: str) -> dict:
    if name in BUILTIN_PRESETS:
        raise ValueError("기본 제공 프리셋은 지울 수 없습니다.")
    data = _user_presets()
    data.pop(name, None)
    if data.get("_default") == name:
        data.pop("_default")
    _write(data)
    return load_presets()


def set_default_preset(name: str) -> dict:
    data = _user_presets()
    if name not in BUILTIN_PRESETS and name not in data:
        raise ValueError("없는 프리셋입니다.")
    data["_default"] = name
    _write(data)
    return load_presets()


def export_xlsx(book: DesignBook, res: dict, ratio_note: str, out: Path) -> Path:
    """낙찰률 적용 원가계산서 + 예상수익을 엑셀로."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "낙찰적용 원가계산서"
    ws.append([book.project or "사업명 미상"])
    ws["A1"].font = Font(size=14, bold=True)
    ws.append([f"적용 비율 {res['ratio'] * 100:.4f}%  ({ratio_note})"])
    ws.append([])
    head = ["구분", "항목", "설계금액", "낙찰 적용 금액", "투입률(%)", "예상 지출", "남는 금액"]
    ws.append(head)
    for c in ws[4]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDE8DF")
    for r in res["rows"]:
        ws.append([r["kind_name"], r["label"], r["design"], r["applied"], r["use_pct"], r["spend"], r["remain"]])
    ws.append([])
    ws.append(["", "공급가액(총원가)", res["design_supply"], res["supply_applied"], "", res["spend"], res["profit"]])
    ws.append(["", "부가가치세", book.vat or 0, res["vat_applied"]])
    ws.append(["", "도급액", (book.contract or 0), res["contract_applied"]])
    ws.append([])
    ws.append(["", "예상수익", "", "", "", "", res["profit"]])
    ws.append(["", "수익률(공급가액 대비, %)", "", "", "", "", round(res["margin_pct"], 2)])
    for row in ws.iter_rows(min_row=5):
        for c in row[2:7]:
            if isinstance(c.value, (int, float)):
                c.number_format = "#,##0" if c.column != 5 else "0.0"
                c.alignment = Alignment(horizontal="right")
    for col, w in zip("ABCDEFG", (10, 30, 16, 16, 10, 16, 16)):
        ws.column_dimensions[col].width = w
    if book.parcels:
        ws2 = wb.create_sheet("필지조서")
        ws2.append(["소재지", "지번", "지목", "필지면적(㎡)", "사업면적(㎡)"])
        for p in book.parcels:
            ws2.append([p.address, p.label, p.jimok, p.parcel_m2, p.work_m2])
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out
