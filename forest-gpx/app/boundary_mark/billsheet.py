"""설계서의 내역서 시트(설계내역서 / 총괄설계내역서 / '…내역서')를 표로 읽는다.

시트마다 칸 배치가 달라서 머리줄(계·노무비·재료비·경비)을 찾아 칸을 정한다.
- 머리줄 왼쪽 칸들: 임반·소반·작업종·면적·단위 같은 글자/수량 칸 (머리 글자 그대로 보여 줌)
- 돈 칸: 계 / 노무비 / 재료비 / 경비 묶음마다 단가·금액 (아래 줄에 '단가','금액'이 없으면 금액만)
- 행 종류: sec(제목줄 [산물수집], '1. 예방나무주사'), sub(소계·합계·총계), item
낙찰률 적용은 화면·엑셀에서 금액 × 직접비 적용 비율(원 미만 버림)로 한다.
"""
from __future__ import annotations

import math
import re

from .designbook import _num, _s
from .design_extras import _is_template

MONEY = (("total", ("합계", "계")), ("labor", ("직접노무비", "노무비", "인건비")),
         ("material", ("재료비",)), ("expense", ("기계경비", "경비")))
MONEY_NAME = {"total": "계", "labor": "노무비", "material": "재료비", "expense": "경비"}
SUB_RE = re.compile(r"^(소계|합계|총계|총합계|계|누계)$")
GOVT_RE = re.compile(r"관급")
SKIP_SHEET = re.compile(r"필지|소요인원|산출|작업기간|관급|조서|임소반별|단가|일위|수량|집계표")
BAD = ("#REF", "#N/A", "#DIV", "#VALUE", "#NAME")


def _txt(v) -> str:
    """글자 칸: 줄바꿈·여러 칸 띄움은 한 칸으로 (띄어쓰기는 살림)."""
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""


def _t(v) -> str:
    return re.sub(r"\s+", "", _s(v))


def _fmt_text(v: str) -> str:
    """엑셀 소수 찌꺼기 정리: '93.41000000000001' → '93.41'."""
    if re.fullmatch(r"-?\d+\.\d{5,}", v):
        return f"{float(v):.4f}".rstrip("0").rstrip(".")
    if re.fullmatch(r"-?\d+\.0", v):
        return v[:-2]
    return v


def _money_key(t: str) -> str | None:
    if not t or len(t) > 8:
        return None
    for key, words in MONEY:
        if t in words:
            return key
    return None


def _find_header(rows):
    """(머리줄 번호, {돈 묶음: 칸}) — 계와 노무비/재료비/경비 중 둘 이상이 한 줄에 있으면 머리줄."""
    for i, r in enumerate(rows[:30]):
        cols = {}
        for c, v in enumerate(r):
            k = _money_key(_t(v))
            if k and k not in cols:
                cols[k] = c
        if "total" in cols and len(cols) >= 3:
            return i, cols
    return None, None


def _is_bad(v) -> bool:
    return isinstance(v, str) and any(b in v for b in BAD)


def _clean_num(v):
    if v is None or _is_bad(v):
        return None
    n = _num(v)
    if n is None:
        return None
    return round(n, 4) if abs(n - round(n)) > 1e-6 else int(round(n))


def parse_bill(rows) -> dict | None:
    hi, money = _find_header(rows)
    if hi is None:
        return None
    head = rows[hi]
    sub = rows[hi + 1] if hi + 1 < len(rows) else []
    sub_t = [_t(v) for v in sub]
    has_sub = any(t in ("단가", "금액") or t.endswith("단가") for t in sub_t)
    width = max(len(r) for r in rows)
    note_col = next((c for c, v in enumerate(head) if _t(v) in ("비고", "비 고")), None)
    starts = sorted(money.values())
    first_money = starts[0]
    last_bound = note_col if note_col is not None and note_col > starts[-1] else None
    data = rows[hi + (2 if has_sub else 1):]

    def numeric_count(c):
        return sum(1 for r in data if c < len(r) and _clean_num(r[c]) is not None)

    groups = []
    for key, c in sorted(money.items(), key=lambda kv: kv[1]):
        nxt = [s for s in starts if s > c]
        end = nxt[0] if nxt else (last_bound if last_bound is not None else min(c + 2, width))
        span = list(range(c, max(end, c + 1)))
        unit = amt = None
        for x in span:
            t = sub_t[x] if x < len(sub_t) else ""
            if "단가" in t and unit is None:
                unit = x
            elif "금액" in t and amt is None:
                amt = x
        if amt is None:
            cands = [x for x in span if x != unit]
            amt = max(cands, key=lambda x: (numeric_count(x), x)) if cands else c
        groups.append({"key": key, "name": MONEY_NAME[key], "unit": unit, "amount": amt})

    # 왼쪽 글자·수량 칸: 머리 글자가 있는 칸 (머리가 여러 칸에 걸치면 첫 칸)
    left = []
    for c in range(first_money):
        name = _s(head[c]) if c < len(head) else ""
        name = re.sub(r"\s+", " ", name).strip()
        if name and not re.match(r"^\(?\s*단위\s*[:：]", name):
            left.append({"col": c, "name": name.replace(" ", "") if len(name) <= 12 else name})
    if not left:
        left = [{"col": 0, "name": "구분"}]
    # 머리 칸이 없는 왼쪽 칸 값은 앞 칸에 붙인다 (병합된 머리)
    left_cols = [x["col"] for x in left]

    out, govt = [], False
    for r in data:
        cells = [r[c] if c < len(r) else None for c in range(width)]
        texts = []
        for i, lc in enumerate(left):
            stop = left_cols[i + 1] if i + 1 < len(left) else first_money
            vals = [_txt(cells[c]) for c in range(lc["col"], stop) if _txt(cells[c]) and not _is_bad(cells[c])]
            texts.append(" ".join(_fmt_text(v).replace("\n", " ") for v in vals))
        nums = {}
        for g in groups:
            nums[g["key"]] = {"unit": _clean_num(cells[g["unit"]]) if g["unit"] is not None else None,
                              "amount": _clean_num(cells[g["amount"]])}
        bad = any(_is_bad(cells[g["amount"]]) for g in groups)
        note = _txt(cells[note_col]) if note_col is not None and note_col < len(cells) else ""
        if _is_bad(note):
            note = ""
        label = next((t for t in texts if t), "")
        lt = _t(label)
        # 머리 반복(쪽마다 다시 찍힌 머리) 건너뛰기
        if _money_key(_t(cells[money["total"]])) == "total" or lt in ("단가", "금액"):
            continue
        if label.startswith("※"):
            break
        has_money = any(v["amount"] for v in nums.values()) or any(v["unit"] for v in nums.values())
        any_num = any(v["amount"] is not None or v["unit"] is not None for v in nums.values())
        if GOVT_RE.search(label) and not has_money or (GOVT_RE.search(label) and re.match(r"^\d+\.", label)):
            govt = True
        elif re.match(r"^\d+\.", label) or label.startswith(("[", "［", "【")):
            govt = False
        is_sub = bool(SUB_RE.match(lt))
        if is_sub and re.match(r"^(총계|합계|총합계)$", lt):
            govt = False
        texts_nonnum = [t for t in texts if t and _clean_num(t) is None]
        if not has_money:
            if bad or any_num or "내역서" in lt or lt.startswith("(단위"):
                continue
            # 금액 없는 글자줄: 제목줄로 ([…], '1. …'), 아니면 버림
            if govt and label and not is_sub and not re.match(r"^\d+\.", label):  # 관급자재 이름만 있는 줄
                out.append({"type": "item", "texts": texts, "label": label, "money": nums, "note": note, "govt": True})
            elif texts[0] and texts_nonnum and len(texts_nonnum) <= 2 and not is_sub and len(label) <= 40:
                out.append({"type": "sec", "texts": texts, "label": label, "govt": govt})
            continue
        if bad and not any(v["amount"] for v in nums.values()):
            continue
        if not any(texts) and not note:  # 이름 없는 금액 줄 (옆에 적어 둔 검산 값 등)
            continue
        typ = "sub" if is_sub else ("sec" if re.match(r"^\d+\.", label) else "item")
        row = {"type": typ, "texts": texts,
               "label": label, "money": nums, "note": note, "govt": govt and not is_sub}
        out.append(row)
    # 끝에 붙은 빈 제목줄 정리
    while out and out[-1]["type"] == "sec" and "money" not in out[-1]:
        out.pop()
    if not any(r.get("money", {}).get("total", {}).get("amount") for r in out if r["type"] != "sec" or "money" in r):
        return None
    return {"left": [x["name"] for x in left], "groups": [{"key": g["key"], "name": g["name"], "unit": g["unit"] is not None} for g in groups],
            "rows": out, "has_note": note_col is not None}


def _rank(name: str) -> int:
    n = re.sub(r"^[\d.\s]+", "", name).replace(" ", "")
    if n == "설계내역서":
        return 0
    if "총괄" in n and "내역" in n:
        return 1
    if "설계내역서" in n:
        return 2
    return 3


def _total(b: dict, key: str = "total") -> int:
    if not any(g["key"] == key for g in b["groups"]):
        return 0
    subs = [r for r in b["rows"] if r["type"] == "sub" and r["money"][key]["amount"] is not None]
    tot = [r for r in subs if re.match(r"^(총계|합계|총합계)$", _t(r["label"]))]
    grand = [r for r in tot if _t(r["label"]) in ("총계", "총합계")]
    if grand:
        return grand[0]["money"][key]["amount"]
    if tot:  # 사업마다 합계가 따로 있으면 더한다
        return sum(r["money"][key]["amount"] for r in tot)
    items = [r["money"][key]["amount"] or 0 for r in b["rows"] if r["type"] == "item" and not r["govt"]]
    return sum(items)


def bills(sheets) -> dict:
    """{'sheets': [{sheet, left, groups, rows, total}], 'default': 시트 이름 or None}"""
    found = []
    for name, rows in sheets:
        nm = name.strip()
        if not ("내역서" in nm or "설계내역" in nm) or _is_template(nm) or SKIP_SHEET.search(nm):
            continue
        try:
            b = parse_bill(rows)
        except Exception:  # 양식이 크게 다른 시트는 건너뜀
            b = None
        if not b:
            continue
        b["sheet"] = nm
        b["total"] = _total(b)
        b["totals"] = {g["key"]: _total(b, g["key"]) for g in b["groups"]}
        if not b["total"]:
            continue
        found.append(b)
    found.sort(key=lambda b: _rank(b["sheet"]))
    return {"sheets": found, "default": found[0]["sheet"] if found else None}


def applied(v, k: float):
    """낙찰 적용 값: 원 미만 버림 (착수계 설계내역서처럼)."""
    if v is None or isinstance(v, str):
        return v
    return math.floor(v * k)  # 원가계산서 직접비와 같은 방식


def labor_label(cost_lines) -> str | None:
    """내역서 노무비에 해당하는 원가계산서 항목 (직접노무비). 투입률을 원가계산서와 같이 쓴다."""
    labor = [l.label for l in cost_lines if l.kind == "labor"]
    return next((x for x in labor if "직접" in x), labor[0] if labor else None)


def labor_pct(cost_lines, use: dict) -> float:
    lab = labor_label(cost_lines)
    if lab and lab in use:
        return float(use[lab])
    return float(use.get("labor", 100.0))
