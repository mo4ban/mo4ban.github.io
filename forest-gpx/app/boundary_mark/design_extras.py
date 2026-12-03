"""설계서(엑셀)에서 사업 분석용 정보 뽑기: 작업공정, 투입 장비, 설명·시방 내용, 사업대상지 사진.

설계사마다 시트 이름과 칸이 달라서 글자 단서로 찾는다. 남아 있는 다른 사업 양식(#REF! 가득한 시트)은 건너뛴다.
"""
from __future__ import annotations

import re
from collections import OrderedDict
from pathlib import Path

from .designbook import _num, _s, _sheets, open_xlsx

UNITS = ("ha", "㎡", "m2", "m", "km", "개", "본", "식", "인", "일", "대", "회", "주", "그루", "㎥", "ℓ", "kg", "톤", "ton", "조", "통", "매", "set")
SKIP_ROW = ("소계", "합계", "총계", "계")
EQUIPMENT = OrderedDict([
    ("천공기", ("천공기",)), ("약제주입기", ("주입기",)), ("엔진톱(체인톱)", ("엔진톱", "체인톱", "기계톱")),
    ("예초기", ("예초기",)), ("굴삭기", ("굴삭기", "굴착기", "포크레인", "백호")), ("집재기·윈치", ("집재기", "윈치", "타워야더")),
    ("트럭·운반차", ("트럭", "화물자동차", "운반차", "덤프")), ("크레인", ("크레인",)), ("파쇄기", ("파쇄기",)),
    ("분무기", ("분무기",)), ("임업용 트랙터", ("트랙터",)), ("지게차", ("지게차",)),
])


def _row_text(r) -> str:
    return " ".join(str(c).strip() for c in r if c not in (None, "") and str(c).strip())


def _bad(r) -> bool:
    """참조가 끊긴 줄(#REF!, #N/A): 남은 양식이거나 다른 파일 값이 비어 있는 줄."""
    return any(isinstance(c, str) and ("#REF" in c or "#N/A" in c) for c in r)


CODE = re.compile(r"^\d+-\d+-\d+-\d+$")  # 임소반 코드 (예: 1-0-2-0)


def works(sheets) -> dict:
    """설계상 작업공정: 내역서 공종(수량·단위·금액), 단가산출서의 단위작업과 투입 인원, 작업기간."""
    items, steps, period = [], [], []
    for name, rows in sheets:
        nm = name.split(":")[-1]
        if ("설계내역" in nm or "내역서" in nm) and "소요인원" not in nm:
            for r in rows:
                if not r or _bad(r):
                    continue
                txt = [str(c).strip() for c in r if isinstance(c, str) and str(c).strip()]
                if not txt:
                    continue
                label = txt[0]
                code = ""
                if CODE.match(label) and len(txt) > 1:  # '1-0-2-0 | 솎아베기(천연림) | 면적 | 금액…'
                    code, label = label, txt[1]
                if "\n" in label or "단가" in label and "ha당" in label:
                    continue
                if any(_s(label) == k or _s(label).startswith(k) for k in SKIP_ROW) or len(label) > 40:
                    continue
                if re.fullmatch(r"[가-힣\s]*(공종|공\s*종|구분|작업종|단가|금액|비고|설계내역서.*)", label):
                    continue
                nums = [_num(c) for c in r if _num(c) is not None]
                if not nums:
                    continue
                ui = next((i for i, c in enumerate(r) if isinstance(c, str) and str(c).strip() in UNITS), None)
                unit, qty = (str(r[ui]).strip(), None) if ui is not None else ("", None)
                if ui is not None:
                    before = [_num(c) for c in r[:ui] if _num(c) is not None]
                    qty = before[-1] if before else None
                elif code:  # 임소반 줄은 첫 숫자가 면적(ha)
                    unit, qty = "ha", nums[0]
                amt = int(max(nums))
                items.append({"sheet": nm, "name": re.sub(r"^\d+\.\s*", "", label), "code": code, "qty": qty,
                              "unit": unit, "amount": amt if amt >= 1000 else None})
        if "단가산출" in nm or "산출" in nm and "단가" in nm:
            cur = None
            for r in rows:
                if not r or _bad(r):
                    continue
                for c in r:
                    if isinstance(c, str) and re.match(r"^\s*○\s*\S", c) and len(c.strip()) <= 30:
                        cur = {"sheet": nm, "step": c.strip().lstrip("○").strip(), "labor": []}
                        steps.append(cur)
                        break
                if cur is None:
                    continue
                t = _row_text(r)
                m = re.search(r"(\d+(?:\.\d+)?)\s+인/ha.*?(특별인부|보통인부|벌목부|기능공|초급기술자|중급기술자|고급기술자|[가-힣]+인부)", t)
                if m:
                    cur["labor"].append(f"{m.group(2)} {float(m.group(1)):g}인/ha")
        if "작업기간" in nm or "공정" in nm:
            for r in rows:
                if _bad(r):
                    continue
                t = _row_text(r)
                for pat in (r"총\s*작업일수\s*[:：]?\s*\d+\s*일", r"총\s*소요인원\s*[:：]?\s*[\d.]+\s*명?", r"착수일로\s*부터.*?\d+\s*일"):
                    m = re.search(pat, t)
                    if m:
                        period.append(re.sub(r"(\d+\.\d{2})\d+", r"\1", m.group(0)))
                first = r[0].strip() if r and isinstance(r[0], str) else ""
                if "공정" in nm and 2 <= len(first) <= 20 and len(_s(first)) >= 2 \
                        and not any(k in _s(first) for k in ("공정", "사업", "구분", "작업종", "단위")) and len(t) < 60:
                    period.append("공정: " + re.sub(r"\s+", " ", first))
    items = [it for it in items if it["amount"] or it["code"]]  # 금액도 임소반도 없는 줄은 설명 글이라 제외
    # 같은 공종이 여러 시트에 반복되면 하나만
    seen, uniq = set(), []
    for it in items:
        k = (it["name"], it["amount"])
        if k not in seen:
            seen.add(k)
            uniq.append(it)
    merged = OrderedDict()  # 같은 단위작업은 하나로, 투입 인원은 합쳐서
    for st in steps:
        m = merged.setdefault(st["step"], {"sheet": st["sheet"], "step": st["step"], "labor": []})
        m["labor"] += [x for x in st["labor"] if x not in m["labor"]]
    steps = [s for s in merged.values() if (s["labor"] or len(s["step"]) <= 15) and "산정" not in s["step"]]
    return {"items": uniq[:80], "steps": steps[:40], "period": list(dict.fromkeys(period))[:30]}


def equipment(sheets) -> list[dict]:
    """투입 장비: 장비 이름이 나오는 줄을 모아 규격·단가·출처 시트와 함께."""
    found = OrderedDict()
    for name, rows in sheets:
        nm = name.split(":")[-1]
        for r in rows:
            if not r or _bad(r):
                continue
            for i, c in enumerate(r):
                if not isinstance(c, str):
                    continue
                for eq, keys in EQUIPMENT.items():
                    if not any(k in c for k in keys):
                        continue
                    e = found.setdefault(eq, {"name": eq, "mentions": 0, "sheets": [], "specs": []})
                    e["mentions"] += 1
                    if nm not in e["sheets"]:
                        e["sheets"].append(nm)
                    # 이름 오른쪽의 규격·단가 (노임자재·자재대 표 형식)
                    rest = [x for x in r[i + 1:i + 4] if x not in (None, "")]
                    spec = next((str(x).strip() for x in rest if isinstance(x, str) and _num(x) is None), "")
                    price = next((_num(x) for x in rest if _num(x) is not None and _num(x) >= 100), None)
                    entry = (c.strip()[:30], spec[:30], int(price) if price else None)
                    if (spec or price) and entry not in [tuple(x.values()) for x in e["specs"]] and len(e["specs"]) < 6:
                        e["specs"].append({"item": entry[0], "spec": entry[1], "price": entry[2]})
    return sorted(found.values(), key=lambda e: -e["mentions"])


NOTE_SHEETS = ("설명", "시방", "유의", "주의", "특기", "기준", "작업상세", "작업방법")
NOTE_HEADS = ("시방서", "설명서", "작업 방법", "작업방법", "작업상세", "산물수집 방법", "유의사항", "주의사항")


def notes(sheets) -> list[dict]:
    """설계 설명서·시방서 등의 문장."""
    out = []
    for name, rows in sheets:
        nm = name.split(":")[-1]
        head = _s(" ".join(_row_text(r) for r in rows[:3]))
        if not (any(k in nm for k in NOTE_SHEETS) or any(_s(k) in head for k in NOTE_HEADS)) \
                or re.search(r"[가-힣]\d$", nm):  # '시방1' 같은 빈 양식은 제외
            continue
        lines = []
        for r in rows:
            if _bad(r):
                continue
            t = re.sub(r"\s+", " ", _row_text(r)).strip()
            if len(t) >= 4 and re.search("[가-힣]", t):
                lines.append(t)
        if len(lines) >= 3:
            out.append({"sheet": nm, "lines": lines[:200]})
    return out


PHOTO_SHEETS = ("사진", "전경", "현장", "위치")


def photos(paths: list[str], out_dir: Path) -> list[dict]:
    """엑셀에 붙은 그림을 꺼낸다. 현장사진 시트의 그림을 앞에, 표지·견적서의 도장·로고 같은 작은 그림은 뒤로."""
    out_dir.mkdir(parents=True, exist_ok=True)
    res = []
    for p in paths:
        if not str(p).lower().endswith((".xlsx", ".xlsm")):
            continue  # 옛 .xls 는 그림을 꺼낼 수 없음
        try:
            wb = open_xlsx(p, read_only=False)  # 그림을 읽으려면 read_only 가 아니어야 함
        except Exception:
            continue
        for ws in wb.worksheets:
            for k, img in enumerate(getattr(ws, "_images", [])):
                try:
                    data = img._data()
                except Exception:
                    continue
                fmt = (getattr(img, "format", None) or "png").lower().replace("jpeg", "jpg")
                row = col = None
                try:
                    a = img.anchor._from
                    row, col = a.row + 1, a.col + 1
                except Exception:
                    pass
                cap = _caption(ws, row, col)
                idx = len(res)
                fn = out_dir / f"{idx}.{fmt}"
                fn.write_bytes(data)
                photo = any(k2 in ws.title for k2 in PHOTO_SHEETS)
                res.append({"id": idx, "sheet": ws.title, "caption": cap, "file": fn.name, "bytes": len(data),
                            "kind": "현장사진" if photo else "기타 그림"})
    res.sort(key=lambda r: (r["kind"] != "현장사진", -r["bytes"] if r["kind"] != "현장사진" else r["id"]))
    return res


def _caption(ws, row, col) -> str:
    if not row or not col:
        return ""
    for dr in (-1, -2, 1, 0, 2, 3):
        rr = row + dr
        if rr < 1:
            continue
        for dc in (0, 1, 2, -1):
            cc = col + dc
            if cc < 1:
                continue
            v = ws.cell(rr, cc).value
            if isinstance(v, str) and v.strip() and len(v.strip()) <= 40:
                return v.strip()
    return ""


def extras(paths: list[str], photo_dir: Path) -> dict:
    sheets = []
    for p in paths:
        try:
            sheets += [(f"{Path(p).name}:{n}" if len(paths) > 1 else n, rows) for n, rows in _sheets(p)]
        except Exception:
            continue
    return {"works": works(sheets), "equipment": equipment(sheets), "notes": notes(sheets),
            "photos": photos(paths, photo_dir)}
