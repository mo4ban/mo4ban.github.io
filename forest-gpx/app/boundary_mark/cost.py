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


def analyze(book: DesignBook, ratio: float, use: dict[str, float] | None = None) -> dict:
    """use: 항목 이름 또는 종류(material…)별 투입률 %. 항목 이름이 종류보다 우선."""
    use = use or {}
    rows, spend_sum, supply_applied = [], 0, 0
    for l in book.cost:
        if l.kind not in ITEM_KINDS:
            continue
        applied = math.floor(l.amount * ratio)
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
    vat_applied = math.floor((book.vat or 0) * ratio)
    profit = supply_applied - spend_sum
    return {"ratio": ratio, "rows": rows, "by_kind": by_kind,
            "design_supply": sum(r["design"] for r in rows), "supply_applied": supply_applied,
            "vat_applied": vat_applied, "contract_applied": supply_applied + vat_applied,
            "spend": spend_sum, "profit": profit,
            "margin_pct": (profit / supply_applied * 100) if supply_applied else 0.0}


# ---------- 투입률 설정 저장 (이름 붙여 여러 개) ----------
def load_presets() -> dict:
    try:
        return json.loads(PRESET_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"기본": dict(DEFAULT_USE)}


def save_preset(name: str, use: dict[str, float]) -> dict:
    ps = load_presets()
    ps[name] = {k: float(v) for k, v in use.items()}
    PRESET_FILE.parent.mkdir(parents=True, exist_ok=True)
    PRESET_FILE.write_text(json.dumps(ps, ensure_ascii=False, indent=2), encoding="utf-8")
    return ps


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
