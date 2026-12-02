"""설계서(엑셀) 읽기: 원가계산서 항목과 필지조서(설계 지번·사업면적).

설계사마다 양식이 조금씩 달라서 칸 위치가 아니라 '글자'로 찾는다.
- 원가계산서: '직접노무비'·'일반관리비' 같은 항목 이름이 있는 시트, '금액' 머리글 아래 숫자
- 필지조서: 머리글에 '지번'과 '면적'(또는 '지목')이 있는 시트
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .extract import JIMOK, normalize_jibun


@dataclass
class CostLine:
    label: str      # 원가계산서에 적힌 이름 (예: 직접노무비)
    amount: int     # 원
    kind: str       # material, labor, expense, overhead, profit, vat, total


@dataclass
class ParcelLine:
    address: str
    jibun: str           # 정규화 (예: 산212-1)
    label: str           # 원래 표기
    jimok: str
    parcel_m2: float | None
    work_m2: float | None  # 설계서의 사업(시업)면적


@dataclass
class DesignBook:
    path: str
    project: str | None = None
    contract: int | None = None   # 도급액(총공사비, 부가세 포함)
    supply: int | None = None     # 공급가액(총원가)
    vat: int | None = None
    cost: list[CostLine] = field(default_factory=list)
    parcels: list[ParcelLine] = field(default_factory=list)
    sheets: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def jibun_list(self) -> list[str]:
        out = []
        for p in self.parcels:
            if p.jibun and p.jibun not in out:
                out.append(p.jibun)
        return out


# ---------- 엑셀 → 시트별 행 목록 ----------
def _sheets(path: str) -> list[tuple[str, list[list]]]:
    p = Path(path)
    if p.suffix.lower() == ".xls":
        import xlrd
        wb = xlrd.open_workbook(path)
        return [(sh.name, [sh.row_values(r) for r in range(sh.nrows)]) for sh in wb.sheets()]
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)  # 수식은 계산된 값으로
    out = []
    for ws in wb.worksheets:
        out.append((ws.title, [list(r) for r in ws.iter_rows(values_only=True)]))
    wb.close()
    return out


def _s(v) -> str:
    return re.sub(r"\s+", "", str(v)) if v is not None else ""


def _num(v) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace(",", "").replace("원", "").strip()
    if re.fullmatch(r"-?\d+(\.\d+)?", s):
        return float(s)
    return None


# ---------- 원가계산서 ----------
VAT = ("부가가치세", "부가세")
TOTAL = ("총원가", "도급액", "도급금액", "총공사비", "공사비계", "합계", "총계", "순공사원가", "순원가", "소계", "공급가액",
         "총사업비", "사업비계")
OVERHEAD = ("일반관리비",)
PROFIT = ("이윤",)
MATERIAL = ("재료비", "자재", "작업설", "부산물", "묘목", "약제")
LABOR = ("노무비", "인건비")
EXPENSE = ("경비", "보험료", "공제부금", "안전", "보건", "환경보전", "수수료", "기계", "운반", "임차", "손해")
SKIP = ("구성비", "비율", "요율", "비고", "산출근거", "적용")


def _kind(label: str) -> str | None:
    s = label
    if any(k in s for k in VAT):
        return "vat"
    if any(k in s for k in TOTAL) or s in ("계", "재료비계", "노무비계", "경비계"):
        return "total"
    if any(k in s for k in OVERHEAD):
        return "overhead"
    if any(k == s or s.endswith(k) for k in PROFIT):
        return "profit"
    if any(k in s for k in LABOR):
        return "labor"
    if any(k in s for k in MATERIAL):
        return "material"
    if any(k in s for k in EXPENSE):
        return "expense"
    return None


def _cost_sheet_score(rows) -> int:
    text = "".join(_s(c) for r in rows[:120] for c in r if c is not None)
    return sum(k in text for k in ("직접노무비", "일반관리비", "이윤", "부가가치세", "재료비", "경비", "원가계산"))


def _amount_col(rows) -> int | None:
    for r in rows[:40]:
        for i, c in enumerate(r):
            if _s(c) in ("금액", "금액(원)", "공사비", "금액（원）"):
                return i
    return None


def parse_cost(rows) -> tuple[list[CostLine], dict]:
    col = _amount_col(rows)
    lines, seen = [], set()
    for r in rows:
        if not r:
            continue
        if col is not None and col < len(r):
            amt = _num(r[col])
            labels = [_s(c) for c in r[:col] if _s(c) and _num(c) is None]
        else:  # 금액 머리글이 없으면 줄의 가장 큰 숫자
            nums = [_num(c) for c in r if _num(c) is not None]
            amt = max(nums, key=abs) if nums else None
            labels = [_s(c) for c in r if _s(c) and _num(c) is None]
        if amt is None or not labels:
            continue
        label = labels[-1] if _kind(labels[-1]) else next((l for l in reversed(labels) if _kind(l)), labels[-1])
        if any(k in label for k in SKIP):
            continue
        k = _kind(label)
        if not k or (label, amt) in seen:
            continue
        seen.add((label, amt))
        lines.append(CostLine(label, int(round(amt)), k))
    # 항목 이름이 '재료비/노무비/경비' 처럼 묶음이고 아래 세부 항목이 있으면 묶음은 합계로 본다
    for cat, kind in (("재료비", "material"), ("노무비", "labor"), ("경비", "expense")):
        if sum(1 for l in lines if l.kind == kind) > 1:
            for l in lines:
                if l.label == cat and l.kind == kind:
                    l.kind = "total"
    tot = {"contract": None, "supply": None, "vat": None}
    for l in lines:
        if l.kind == "vat":
            tot["vat"] = l.amount
        if l.kind == "total" and any(k in l.label for k in ("도급액", "도급금액", "총공사비", "총사업비")):
            tot["contract"] = l.amount
        if l.kind == "total" and any(k in l.label for k in ("총원가", "공급가액")):
            tot["supply"] = l.amount
    return lines, tot


# ---------- 필지조서 ----------
def _find_header(rows):
    for i, r in enumerate(rows[:40]):
        cells = [_s(c) for c in r]
        if any("지번" in c for c in cells) and any(("면적" in c) or ("지목" in c) for c in cells):
            return i, cells
    return None, None


def parse_parcels(rows) -> list[ParcelLine]:
    hi, head = _find_header(rows)
    if hi is None:
        return []

    def col(*keys, avoid=()):
        for i, c in enumerate(head):
            if any(k in c for k in keys) and not any(a in c for a in avoid):
                return i
        return None
    c_j = col("지번")
    c_addr = col("소재지", "리", "동", "읍면")
    c_jm = col("지목")
    c_work = col("사업면적", "시업면적", "대상면적", "실시면적", "작업면적", "설계면적")
    c_area = col("지적면적", "필지면적", "공부면적", "면적", avoid=("사업", "시업", "대상", "실시", "작업", "설계"))
    ha_work = c_work is not None and "ha" in head[c_work].lower()
    ha_area = c_area is not None and "ha" in head[c_area].lower()
    out, last_addr = [], ""
    for r in rows[hi + 1:]:
        if c_j is None or c_j >= len(r):
            continue
        raw = str(r[c_j]).strip() if r[c_j] is not None else ""
        jm = str(r[c_jm]).strip() if c_jm is not None and c_jm < len(r) and r[c_jm] is not None else ""
        lab = raw + (jm if jm and not raw.endswith(jm) else "")
        j = normalize_jibun(raw)
        if not j or any(_s(c) in ("합계", "소계", "계", "총계") for c in r):
            continue
        addr = str(r[c_addr]).strip() if c_addr is not None and c_addr < len(r) and r[c_addr] else last_addr
        last_addr = addr

        def m2(c, ha):
            v = _num(r[c]) if c is not None and c < len(r) else None
            if v is None:
                return None
            return v * 10000 if ha else v
        work = m2(c_work, ha_work)
        if work is not None and not ha_work and work < 500 and isinstance(r[c_work], float) and work % 1:
            work *= 10000  # 머리글에 단위가 없고 소수 ha 로 적힌 경우
        jimok = jm or (raw[-1] if raw and raw[-1] in JIMOK else "")
        out.append(ParcelLine(addr, j, lab or raw, jimok, m2(c_area, ha_area), work))
    return out


def _project_name(sheets) -> str | None:
    for _name, rows in sheets:
        for r in rows[:30]:
            cells = [str(c).strip() for c in r if c is not None and str(c).strip()]
            for i, c in enumerate(cells):
                if re.sub(r"\s+", "", c) in ("공사명", "사업명", "건명", "용역명") and i + 1 < len(cells):
                    return cells[i + 1]
                m = re.match(r"^(공\s*사\s*명|사\s*업\s*명|건\s*명)\s*[:：]\s*(.+)$", c)
                if m:
                    return m.group(2).strip()
    return None


def read_designbook(path: str) -> DesignBook:
    sheets = _sheets(path)
    book = DesignBook(path, sheets=[n for n, _ in sheets])
    book.project = _project_name(sheets)
    scored = sorted(((n, rows, _cost_sheet_score(rows)) for n, rows in sheets), key=lambda t: -t[2])
    cost_named = [t for t in scored if "원가계산" in t[0]]
    pick = cost_named[0] if cost_named else (scored[0] if scored and scored[0][2] >= 3 else None)
    if pick:
        book.cost, tot = parse_cost(pick[1])
        book.contract, book.supply, book.vat = tot["contract"], tot["supply"], tot["vat"]
        book.notes.append(f"원가계산서: '{pick[0]}' 시트")
        items = sum(l.amount for l in book.cost if l.kind in ("material", "labor", "expense", "overhead", "profit"))
        if book.supply and abs(items - book.supply) > max(1000, book.supply * 0.001):
            book.notes.append(f"항목 합계 {items:,}원이 총원가 {book.supply:,}원과 다릅니다. 항목을 확인하세요.")
        if book.contract is None and book.supply is not None and book.vat is not None:
            book.contract = book.supply + book.vat
    else:
        book.notes.append("원가계산서 시트를 찾지 못했습니다.")
    for n, rows in sheets:
        ps = parse_parcels(rows)
        if ps:
            book.parcels = ps
            book.notes.append(f"필지조서: '{n}' 시트, {len(ps)}필지")
            break
    else:
        book.notes.append("필지조서(지번·면적 표)를 찾지 못했습니다.")
    return book
