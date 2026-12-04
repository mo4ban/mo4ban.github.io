"""낙찰률 적용 원가계산서와 예상수익.

- 낙찰 적용 비율 = 낙찰금액 ÷ 설계 도급액 (낙찰금액을 모르면 입력한 비율을 그대로 씀)
- 항목별 낙찰 적용 금액: 착수계 방식 (직접비만 비율로 줄이고 나머지는 요율로 다시 계산, applied_amounts 참고)
- 예상 지출 = 낙찰 적용 금액 × 투입률(%)   ← 사용자가 '재료비 90% 사용'처럼 미리 정함
- 예상수익 = 낙찰 적용 공급가액 - 예상 지출 합계  (부가가치세는 수익에서 제외)
"""
from __future__ import annotations

import re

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


# ---------- 낙찰 적용 원가계산 (착수계 방식) ----------
# 직접비(직접재료비·직접노무비·기계경비 등)만 같은 비율 k 로 줄이고,
# 간접비·보험료·일반관리비·이윤은 줄인 금액을 바탕으로 설계서와 같은 요율로 다시 계산한다 (원 미만 버림).
# 국민건강·국민연금·노인장기요양보험료, 산업안전보건관리비는 원설계금액 그대로 (사용자 지시, 착수계와 같음).
# 낙찰금액이 있으면 총원가 + 부가세 = 낙찰금액 이 되도록 k 를 찾고, 남는 끝수는 이윤으로 맞춘다.
FIXED_WORDS = ("건강보험", "국민연금", "노인장기요양", "산업안전보건관리비", "안전관리비")
# (항목 이름에 들어간 말, 계산 바탕)  M=재료비 L=노무비 E=경비 O=일반관리비, dm/dl/dE = 직접재료비/직접노무비/산출경비
# D = 재료비 + 직접노무비 + 산출경비(기계경비·운반비 등 내역서에서 나온 경비) — 환경보전비·지급보증서 발급수수료의 바탕.
# 바탕이 여러 개('D|ML')면 설계서 금액이 맞게 나오는 첫 바탕을 쓴다.
RATE_RULES = (("간접재료", "dm"), ("간접노무", "dl"), ("산업재해", "L"), ("산재", "L"), ("고용보험", "L"),
              ("석면", "L"), ("임금채권", "L"), ("퇴직공제", "dl"), ("기타경비", "ML"), ("기타법정", "ML"),
              ("환경보전", "D|ML"), ("보증서", "D|dE|ML"), ("보증수수료", "D|dE|ML"))


def _sig3(x: float) -> float:
    """요율을 설계서에 적힌 모양(18.4%, 5.86%, 0.006% …)으로: 유효숫자 3자리."""
    if x <= 0:
        return 0.0
    return float(f"{x:.3g}")


def _role(l) -> tuple[str, str | None]:
    if l.kind == "overhead":
        return "rate", "MLE"
    if l.kind == "profit":
        return "rate", "LEO"
    if any(w in l.label for w in FIXED_WORDS):
        return "fixed", None
    for w, base in RATE_RULES:
        if w in l.label:
            return "rate", base
    return "direct", None


def _recalc(items: list, roles: list, rates: list, direct: list[float]) -> tuple[list[int], int]:
    """직접비 금액(direct, 항목 순서대로)으로 나머지를 요율로 다시 계산. (항목별 금액, 총원가)"""
    amt = [0] * len(items)
    for i, (role, _) in enumerate(roles):
        if role == "direct":
            amt[i] = math.floor(direct[i])
        elif role == "fixed":
            amt[i] = items[i].amount

    def total(kind):
        return sum(amt[i] for i, l in enumerate(items) if l.kind == kind)

    def dsum(kind):
        return sum(amt[i] for i, l in enumerate(items) if l.kind == kind and roles[i][0] == "direct")

    # 재료비·노무비 안의 간접비 → 경비 안의 요율 항목 → 일반관리비 → 이윤 차례로
    for stage in (("material", "labor"), ("expense",), ("overhead",), ("profit",)):
        for i, l in enumerate(items):
            if l.kind not in stage or roles[i][0] != "rate":
                continue
            base = roles[i][1]
            b = {"dm": dsum("material"), "dl": dsum("labor"), "dE": dsum("expense"), "L": total("labor"),
                 "D": total("material") + dsum("labor") + dsum("expense"),
                 "ML": total("material") + total("labor"),
                 "MLE": total("material") + total("labor") + total("expense"),
                 "LEO": total("labor") + total("expense") + total("overhead")}[base]
            amt[i] = math.floor(b * rates[i] + 1e-6)
    return amt, sum(amt)


def _plan(items: list):
    """항목마다 역할(직접비/고정/요율)과 설계서에서 거꾸로 구한 요율. 설계서를 다시 계산해 안 맞는 항목은 직접비처럼 비율로."""
    roles = [_role(l) for l in items]
    alts = [(b or "").split("|")[1:] for _, b in roles]  # 맞지 않으면 다음에 해 볼 바탕
    roles = [(r, b.split("|")[0] if b else b) for r, b in roles]
    rates = [0.0] * len(items)
    d_amt = [l.amount for l in items]

    def base_of(base, amt):
        t = lambda k: sum(amt[i] for i, l in enumerate(items) if l.kind == k)  # noqa: E731
        d = lambda k: sum(amt[i] for i, l in enumerate(items) if l.kind == k and roles[i][0] == "direct")  # noqa: E731
        return {"dm": d("material"), "dl": d("labor"), "dE": d("expense"), "D": t("material") + d("labor") + d("expense"),
                "L": t("labor"), "ML": t("material") + t("labor"),
                "MLE": t("material") + t("labor") + t("expense"), "LEO": t("labor") + t("expense") + t("overhead")}[base]
    # 요율 구하기 → 설계 금액 그대로 넣어 다시 계산 → 1원 넘게 다른 항목은 요율 대신 비율(직접비)로 바꾸고 요율을 처음부터 다시
    for _ in range(len(items) * 4 + 1):
        for i, (role, base) in enumerate(roles):
            if role != "rate":
                continue
            b = base_of(base, d_amt)
            if b <= 0 or not items[i].amount:
                roles[i] = ("direct", None) if items[i].amount else ("rate", base)
                rates[i] = 0.0
            else:
                rates[i] = _sig3(items[i].amount / b)
        amt, _ = _recalc(items, roles, rates, [float(x) for x in d_amt])
        bad = [i for i, (role, _) in enumerate(roles) if role == "rate" and abs(amt[i] - items[i].amount) > 1]
        if not bad:
            break
        for i in bad:
            if alts[i]:
                roles[i] = ("rate", alts[i].pop(0))
            else:
                roles[i] = ("direct", None)
                rates[i] = 0.0
    return roles, rates


def applied_amounts(book: DesignBook, ratio: float, target: int | None = None) -> tuple[list, list[int], int, float, str]:
    """(항목들, 낙찰 적용 금액들, 부가세, 직접비 비율 k, 경고)."""
    items = [l for l in book.cost if l.kind in ITEM_KINDS]
    if not items:
        return items, [], 0, ratio, ""
    if not target and ratio != 1.0 and book.contract:
        # 낙찰률만 알면 낙찰금액 = 설계 도급액 × 낙찰률 로 보고 같은 방식으로 (직접비에만 낙찰률을 곱하면 도급액이 더 커짐)
        target = math.floor(book.contract * ratio)
    design_supply = sum(l.amount for l in items)
    vat_rate = _sig3((book.vat or 0) / design_supply) if design_supply and book.vat else 0.0
    roles, rates = _plan(items)

    def run(k):
        amt, sup = _recalc(items, roles, rates, [l.amount * k for l in items])
        return amt, sup, math.floor(sup * vat_rate + 1e-6)
    if target and book.contract:
        warn = ""
        if sum(run(0.0)[1:]) > target:
            warn = "낙찰금액이 고정 항목(산업안전보건관리비 등)만으로도 모자랄 만큼 작습니다. 낙찰금액을 확인하세요."
        elif sum(run(2.0)[1:]) < target:
            warn = "낙찰금액이 설계 도급액의 2배가 넘습니다. 낙찰금액을 확인하세요."
        lo, hi = 0.0, 2.0
        for _ in range(60):  # 총원가 + 부가세 가 낙찰금액을 넘지 않는 가장 큰 k
            mid = (lo + hi) / 2
            _, sup, vat = run(mid)
            if sup + vat <= target:
                lo = mid
            else:
                hi = mid
        k = lo
        amt, sup, vat = run(k)
        # 끝수: 부가세·공급가액 계산은 그대로 두고 이윤으로 맞춘다
        want = next((x for x in sorted(range(sup - 5, sup + 15), key=lambda x: abs(x - sup))
                     if x + math.floor(x * vat_rate + 1e-6) == target), target - vat)
        pi = next((i for i, l in enumerate(items) if l.kind == "profit"),
                  max(range(len(items)), key=lambda i: items[i].amount))
        amt[pi] += want - sup
        return items, amt, target - want, k, warn
    return items, [l.amount for l in items], book.vat or 0, 1.0, ""


def analyze(book: DesignBook, ratio: float, use: dict[str, float] | None = None, target: int | None = None) -> dict:
    """use: 항목 이름 또는 종류(material…)별 투입률 %. 항목 이름이 종류보다 우선.
    target: 낙찰금액 (있으면 적용 도급액을 이 금액에 딱 맞춘다)."""
    use = use or {}
    rows, spend_sum, supply_applied = [], 0, 0
    items, amounts, vat_applied, k, warn = applied_amounts(book, ratio, target if (target and book.contract) else None)
    for l, applied in zip(items, amounts):
        pct = float(use.get(l.label, use.get(l.kind, DEFAULT_USE[l.kind])))
        spend = math.floor(applied * pct / 100)
        rows.append({"label": l.label, "kind": l.kind, "kind_name": KIND_NAMES[l.kind], "design": l.amount,
                     "blank": getattr(l, "blank", False), "applied": applied, "use_pct": pct, "spend": spend, "remain": applied - spend})
        spend_sum += spend
        supply_applied += applied
    by_kind = {}
    for r in rows:
        bk = by_kind.setdefault(r["kind"], {"name": r["kind_name"], "design": 0, "applied": 0, "spend": 0, "remain": 0})
        for f in ("design", "applied", "spend", "remain"):
            bk[f] += r[f]
    profit = supply_applied - spend_sum
    return {"ratio": ratio, "direct_ratio": k, "warning": warn, "rows": rows, "by_kind": by_kind,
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


def export_xlsx(book: DesignBook, res: dict, ratio_note: str, out: Path, bill: dict | None = None) -> Path:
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
        if r["blank"]:  # 원가계산서에서 빈칸인 항목은 빈칸 그대로
            ws.append([r["kind_name"], r["label"], None, None, None, None, None])
        else:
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
    from .billsheet import labor_pct
    lp = labor_pct(book.cost, {r["label"]: r["use_pct"] for r in res["rows"]} | {"labor": next(
        (r["use_pct"] for r in res["rows"] if r["kind"] == "labor"), 100.0)})
    for sh in (bill or {}).get("sheets", []):
        _bill_sheet(wb, sh, res.get("direct_ratio", 1.0), lp)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out


def _bill_sheet(wb, sh: dict, k: float, labor_pct: float = 100.0) -> None:
    """설계서 내역서를 낙찰 적용 값(설계 × 직접비 적용 비율, 원 미만 버림)으로. 관급자재는 그대로."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from .billsheet import applied
    name = re.sub(r"[\\/:*?\[\]]", "_", "낙찰적용_" + sh["sheet"].split(":")[-1])[:31]
    ws = wb.create_sheet(name)
    ws.append([f"{sh['sheet'].split(':')[-1]} (낙찰 적용)"])
    ws["A1"].font = Font(size=14, bold=True)
    ws.append([f"설계 금액 × 직접비 적용 비율 {k * 100:.6f}% (원 미만 버림, 관급자재는 그대로) · 노무비 투입률 {labor_pct:g}%"])
    # 왼쪽 칸 중 모든 줄이 비었거나 0인 칸은 뺀다 (화면과 같게, 첫 칸은 늘 둔다)
    keep = [i == 0 or any((r["texts"][i] or "").strip() not in ("", "0") and not re.fullmatch(r"0(\.0+)?", (r["texts"][i] or "").strip())
                          for r in sh["rows"]) for i in range(len(sh["left"]))]
    h1 = [n for n, k in zip(sh["left"], keep) if k]
    h2 = [""] * len(h1)
    nleft = len(h1)
    for g in sh["groups"]:
        if g["unit"]:
            h1 += [g["name"], ""]
            h2 += ["단가", "금액"]
        else:
            h1.append(g["name"])
            h2.append("금액")
        if g["key"] == "labor":
            if g["unit"]:
                h1 += [f"투입 노무비 ({labor_pct:g}%)", ""]
                h2 += ["투입 단가", "투입 금액"]
            else:
                h1.append(f"투입 노무비 ({labor_pct:g}%)")
                h2.append("투입 금액")
    if sh.get("has_note"):
        h1.append("비고")
        h2.append("")
    ws.append(h1)
    ws.append(h2)
    for row in ws.iter_rows(min_row=3, max_row=4):
        for c in row:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="DDE8DF")
    for r in sh["rows"]:
        vals = [t for t, k in zip(r["texts"], keep) if k]
        m = r.get("money")
        kk = 1.0 if r.get("govt") else k
        for g in sh["groups"]:
            v = (m or {}).get(g["key"], {})
            if g["unit"]:
                vals.append(applied(v.get("unit"), kk))
            vals.append(applied(v.get("amount"), kk))
            if g["key"] == "labor":
                spend = lambda x: math.floor(x * labor_pct / 100) if x is not None else None  # noqa: E731
                if g["unit"]:
                    vals.append(spend(applied(v.get("unit"), kk)))
                vals.append(spend(applied(v.get("amount"), kk)))
        if sh.get("has_note"):
            vals.append(r.get("note", ""))
        ws.append(vals)
        if r["type"] != "item":
            for c in ws[ws.max_row]:
                c.font = Font(bold=True)
    n0 = nleft
    for row in ws.iter_rows(min_row=5):
        for c in row[n0:]:
            if isinstance(c.value, (int, float)):
                c.number_format = "#,##0"
                c.alignment = Alignment(horizontal="right")
