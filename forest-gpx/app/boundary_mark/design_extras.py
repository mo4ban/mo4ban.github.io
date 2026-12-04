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


TEMPLATE_SHEET = re.compile(r"(^Sheet\d*$|[가-힣]\d$|\(\d+\)$)")  # 'Sheet1', '공정1', '시방1', '작업지시 (2)' 같은 남은 양식·복사본


def _is_template(nm: str) -> bool:
    return bool(TEMPLATE_SHEET.search(nm.strip()))


def _fnum(v):
    n = _num(v)
    return float(n) if n is not None else None


def _schedule(sheets) -> dict:
    """예정공정표: 공종(작업 단계)과 인원 × 일수, 사업기간."""
    procs, days = [], None
    for name, rows in sheets:
        nm = name.split(":")[-1]
        if "공정" not in nm or _is_template(nm) or "작업기간" in nm:
            continue
        found, seen = [], set()
        for i, r in enumerate(rows):
            if _bad(r):
                continue
            t = _row_text(r)
            m = re.search(r"(?:사업|작업)?\s*기간\s*[:：]?\s*(?:착수일로\s*부터\s*)?(\d+)\s*일", t) or \
                re.search(r"사업기간\s*[:：]?\s*(\d+)", t)
            if m and not days:
                days = int(m.group(1))
            strs = [str(c).strip() for c in r if isinstance(c, str) and str(c).strip()]
            if len(strs) != 1:
                continue
            raw = strs[0]
            nm1 = re.sub(r"\s+", " ", re.sub(r"\(.*?$", "", raw.replace("\n", " "), flags=re.S)).strip()
            key = re.sub(r"[\s·ㆍ.]", "", nm1)
            if not (2 <= len(key) <= 20) or re.search(r"공\s*정\s*표|사업명|구\s*분|공\s*종|비\s*고|^\d", nm1) or key in seen:
                continue
            if any(_num(c) is not None for c in r):
                continue
            seen.add(key)
            # 인원 × 일수: 이름 안 '(3인 x 8일)' 또는 아래 줄 '10 × 2'
            ppl = d = None
            m = re.search(r"(\d+(?:\.\d+)?)\s*인\s*[x×X\*]\s*(\d+(?:\.\d+)?)\s*일?", raw)
            if m:
                ppl, d = float(m.group(1)), float(m.group(2))
            elif i + 1 < len(rows):
                nxt = [c for c in rows[i + 1] if c not in (None, "")]
                if len(nxt) == 3 and str(nxt[1]).strip() in ("×", "x", "X", "*") and _num(nxt[0]) is not None and _num(nxt[2]) is not None:
                    ppl, d = float(_num(nxt[0])), float(_num(nxt[2]))
            found.append({"name": nm1, "people": ppl, "days": d})
        # 같은 표가 '공종 이름(인원)'과 '공종 이름'으로 두 번 나오면 인원 있는 쪽만
        if any(f["people"] is not None for f in found):  # 같은 표의 막대 이름 줄 등 인원 없는 중복은 뺀다
            found = [f for f in found if f["people"] is not None]
        if len(found) > len(procs):
            procs = found
    return {"procs": procs[:20], "days": days}


def _people(sheets) -> dict:
    """총 소요인원, 작업일수, 영림단 평균인원 (작업기간 산출내역서 / 공종별 소요인원 산출내역서)."""
    total = days = team = design_total = plan_total = None
    for name, rows in sheets:
        nm = name.split(":")[-1]
        if _is_template(nm) or not ("작업기간" in nm or "소요인원" in nm):
            continue
        plan_next = False
        for r in rows:
            if _bad(r):
                continue
            t = _row_text(r)
            cells = [c for c in r if c not in (None, "")]
            m = re.search(r"총\s*소요\s*인원\s*[:：]?\s*([\d.]+)", t)
            if m and float(m.group(1)) > 0 and not total:
                total = float(m.group(1))
            m = re.search(r"평균\s*인원\s*[:：]?\s*([\d.]+)", t)
            if m and float(m.group(1)) > 0:
                team = float(m.group(1))
            m = re.search(r"총\s*작업\s*일수\s*[:：]?\s*(\d+)", t)
            if m and int(m.group(1)) > 0:
                days = int(m.group(1))
            if "÷" in t and "】" in t and not days:  # '( 378 ÷ 10 ) + 【…】 53 일'
                after = t.rsplit("】", 1)[1]
                m = re.search(r"(\d+(?:\.\d+)?)", after)
                if m and float(m.group(1)) > 0:
                    days = int(float(m.group(1)))
            if cells and isinstance(cells[0], str) and "설계내역소요인원" in re.sub(r"\s", "", cells[0]) and not design_total:
                v = _num(cells[1]) if len(cells) > 1 else None
                if v:
                    design_total = float(v)
            if plan_next and cells and _num(cells[0]):  # '예정공정표 소요 인원' 다음 줄의 첫 숫자 = 총인원
                plan_total = plan_total or float(_num(cells[0]))
            plan_next = bool(cells and isinstance(cells[0], str) and "예정공정표소요인원" in re.sub(r"\s", "", cells[0]))
    return {"total": total or plan_total or design_total, "days": days, "team": team}


def _design_items(sheets) -> list[dict]:
    """설계내역 공종: 총괄 설계내역서에 금액이 잡힌 공종만 (필지별·남은 양식 시트의 줄은 빼고)."""
    def rows_of(name_ok):
        out = []
        for name, rows in sheets:
            nm = name.split(":")[-1]
            if not name_ok(nm) or _is_template(nm):
                continue
            for r in rows:
                if not r or _bad(r):
                    continue
                strs = [str(c).strip() for c in r if isinstance(c, str) and str(c).strip()]
                if strs and "관급" in strs[0]:
                    break  # 관급자재(발주처가 사서 주는 자재)부터는 도급 공종이 아님
                nums = [_num(c) for c in r if _num(c) is not None]
                if not strs or not nums:
                    continue
                code, label = "", strs[0]
                if CODE.match(label) and len(strs) > 1:
                    code, label = label, strs[1]
                label = re.sub(r"\s+", " ", re.sub(r"^\d+\.\s*", "", label.replace("\n", " "))).strip()
                k = _s(label)
                if any(k == x or k.startswith(x) for x in SKIP_ROW) or len(label) > 30 or len(k) < 2 \
                        or re.fullmatch(r"(공종|구분|작업종|사업종|단가|금액|비고|ha당단가|설계내역서.*)", k):
                    continue
                amt = int(max(nums))
                if amt < 1000:
                    continue
                ui = next((i for i, c in enumerate(r) if isinstance(c, str) and str(c).strip() in UNITS), None)
                qty = unit = None
                if ui is not None:
                    before = [_num(c) for c in r[:ui] if _num(c) is not None]
                    unit, qty = str(r[ui]).strip(), (before[-1] if before else None)
                elif 0 < nums[0] < 1000 and nums[0] != amt:  # 총괄표의 첫 숫자는 보통 면적(ha)
                    unit, qty = "ha", nums[0]
                out.append({"sheet": nm, "name": label, "code": code, "qty": qty, "unit": unit or "", "amount": amt})
        return out
    items = rows_of(lambda nm: "총괄" in nm and "내역" in nm) or rows_of(lambda nm: "총괄" in nm and "설계" in nm)
    if not items:  # 총괄표가 없으면 설계내역서 시트 (필지별·소요인원·산출 시트 제외)
        items = rows_of(lambda nm: ("설계내역" in nm or "내역서" in nm)
                        and not any(k in nm for k in ("필지", "소요인원", "산출", "수량", "임소반", "소반별")))
    seen, uniq = set(), []
    for it in items:
        k = (it["name"], it["amount"], it["code"])
        if k not in seen:
            seen.add(k)
            uniq.append(it)
    # 묶음 줄: 바로 아래 줄들의 금액 합과 같으면 묶음(예: '1. 예방나무주사' = 나무주사 + 입간판 + QR코드)
    for i, it in enumerate(uniq):
        acc = 0
        for j in range(i + 1, len(uniq)):
            acc += uniq[j]["amount"]
            if acc == it["amount"] and j >= i + 2:
                it["group"] = True
                for x in uniq[i + 1:j + 1]:
                    x["sub"] = True
                break
            if acc > it["amount"]:
                break
    return uniq[:30]


def works(sheets) -> dict:
    """작업공정: 예정공정표의 공종·인원·일수, 사업기간, 총 소요인원 ÷ 작업기간 = 1일 소요인원, 설계 공종."""
    sch, ppl = _schedule(sheets), _people(sheets)
    days = sch["days"] or ppl["days"]
    if not days and sch["procs"]:
        ds = [p["days"] for p in sch["procs"] if p["days"]]
        days = int(sum(ds)) if ds else None
    total = ppl["total"]
    if not total and sch["procs"] and all(p["people"] is not None for p in sch["procs"]):
        total = sum(p["people"] * (p["days"] or 0) for p in sch["procs"]) or None
    daily = round(total / days, 1) if total and days else None
    steps = []  # 단가산출서의 단위작업과 ha당 투입 인원
    for name, rows in sheets:
        nm = name.split(":")[-1]
        if not ("단가산출" in nm or "산출" in nm and "단가" in nm) or _is_template(nm):
            continue
        cur = None
        for r in rows:
            if not r or _bad(r):
                continue
            for c in r:
                if isinstance(c, str) and re.match(r"^\s*○\s*\S", c) and len(c.strip()) <= 30:
                    cur = {"step": c.strip().lstrip("○").strip(), "labor": []}
                    steps.append(cur)
                    break
            if cur is None:
                continue
            m = re.search(r"(\d+(?:\.\d+)?)\s+인/ha.*?(특별인부|보통인부|벌목부|기능공|초급기술자|중급기술자|고급기술자|[가-힣]+인부)", _row_text(r))
            if m:
                cur["labor"].append(f"{m.group(2)} {float(m.group(1)):g}인/ha")
    merged = OrderedDict()
    for st in steps:
        m = merged.setdefault(st["step"], {"step": st["step"], "labor": []})
        m["labor"] += [x for x in st["labor"] if x not in m["labor"]]
    steps = [x for x in merged.values() if x["labor"] and "산정" not in x["step"]]
    return {"procs": sch["procs"], "days": days, "total_people": total, "daily_people": daily, "team": ppl["team"],
            "items": _design_items(sheets), "steps": steps[:30]}


def equipment(sheets) -> list[dict]:
    """투입 장비: 장비 이름이 나오는 줄을 모아 규격·단가·출처 시트와 함께."""
    found = OrderedDict()
    for name, rows in sheets:
        nm = name.split(":")[-1]
        if _is_template(nm):  # 'Sheet1'·'시방1' 같은 남은 양식에 적힌 장비는 이 사업 장비가 아님
            continue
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


BULLETS = "⊙○●◎◑◐□■▶▷ㆍ·*"


def _clean_line(t: str) -> str:
    """보여 줄 글: 줄 앞의 칸 이름('작 업 방 법 솎 아 베 기', '특이사항')과 기호·번호를 뗀다."""
    t = t.strip()
    m = re.search("[" + BULLETS + "]", t)
    if m and m.start() > 0 and re.fullmatch(r"[가-힣\s]{2,20}", t[:m.start()].strip() or "x"):
        t = t[m.start():]
    t = re.sub(r"^(특이\s*사항|비\s*고|작\s*업\s*방\s*법\s*및\s*주\s*의\s*사\s*항)\s*", "", t)
    return re.sub(r"^[\s" + BULLETS + r"\-]*(\(?[0-9가-하]{1,2}[.)]\s*)?", "", t).strip()


def _norm_line(t: str) -> str:
    """같은 문장 비교용: 머리 번호·기호, '작업방법 및 주의사항' 같은 머리말, 띄어쓰기·문장부호를 뺀다."""
    t = _clean_line(t)
    t = re.sub(r"\s", "", t)
    t = re.sub(r"^작업방법및주의사항", "", t)
    t = re.sub(r"^[0-9]+[.)]", "", t)
    return re.sub(r"[^\w가-힣]", "", t)


def _similar(a: str, b: str) -> bool:
    if a == b or (len(a) > 15 and (a in b or b in a)):
        return True
    if abs(len(a) - len(b)) > max(len(a), len(b)) * 0.25:
        return False
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.86


KEY_RE = re.compile(r"작업\s*방법|유의|주의|특이|안전|금지|반드시|하여야|해야|※|철저")
SENTENCE_END = re.compile(r"(다|함|것|음|임|요|주의|금지|요망|바람|철저|실시|제거|존치|처리)\s*[.)」]?\s*(\([^)]*\))?\s*$")


def notes(sheets) -> dict:
    """설계 설명서·시방서·작업지시 등의 문장.
    같은 문장이 소반마다·시트마다 되풀이되므로 하나로 줄이고, 거의 같은 시트는 합친다.
    {"sheets": [{sheet, lines, also}], "key": [{text, count, sheets}]}  key = 먼저 볼 작업방법·유의·안전 (중복 제거)"""
    raw = []
    for name, rows in sheets:
        nm = name.split(":")[-1]
        head = _s(" ".join(_row_text(r) for r in rows[:3]))
        if not (any(k in nm for k in NOTE_SHEETS) or any(_s(k) in head for k in NOTE_HEADS)) \
                or re.search(r"[가-힣]\d$", nm):  # '시방1' 같은 빈 양식은 제외
            continue
        lines, seen = [], set()
        for r in rows:
            if _bad(r):
                continue
            t = re.sub(r"\s+", " ", _row_text(r)).strip()
            k = _norm_line(t)
            if len(re.findall(r"\d+\.\d+|\b\d{2,}\b", t)) >= 3:
                continue  # 숫자가 가득한 표 줄(임상·본수표)은 문장이 아님
            if len(t) >= 4 and re.search("[가-힣]", t) and len(k) >= 3 and k not in seen:
                seen.add(k)
                lines.append((t, k))
        if len(lines) >= 3:
            raw.append({"sheet": nm, "lines": lines})
    # 거의 같은 시트(작업지시 (2), (3) … 처럼 내용 80% 이상 겹침)는 앞 시트에 합친다
    kept = []
    for sh in raw:
        keys = {k for _, k in sh["lines"]}
        same = next((k for k in kept if len(keys & k["keys"]) >= 0.8 * len(keys)), None)
        if same:
            same["also"].append(sh["sheet"])
            new = [(t, k) for t, k in sh["lines"] if k not in same["keys"]]  # 그 시트에만 있는 줄 = 특이사항
            if new:
                same["only"].append({"sheet": sh["sheet"], "lines": [t for t, _ in new][:40]})
            continue
        kept.append({"sheet": sh["sheet"], "lines": sh["lines"], "keys": keys, "also": [], "only": []})
    rank = lambda n: (4 if "일반시방" in n else 0 if re.search(r"작업|상세|방법|소반|핵심|\d-\d", n)  # noqa: E731
                      else 1 if re.search(r"특별|전문", n) else 2 if "설명" in n else 3)
    key = []
    for sh in sorted(kept, key=lambda x: rank(x["sheet"])):
        for t, k in sh["lines"]:
            if len(k) < 8 or not KEY_RE.search(t) or not SENTENCE_END.search(t):
                continue  # 표 머리글('사업대상지 사업면적 주요수종 …')처럼 문장이 아닌 줄은 뺀다
            hit = next((x for x in key if _similar(x["_k"], k)), None)
            if hit:
                hit["count"] += 1 + len(sh["also"])
                if sh["sheet"] not in hit["sheets"]:
                    hit["sheets"].append(sh["sheet"])
            elif len(key) < 40:
                key.append({"text": _clean_line(t), "_k": k, "count": 1 + len(sh["also"]), "sheets": [sh["sheet"]]})
    for x in key:
        x.pop("_k")
    # 시트별 내용: 앞 시트에 이미 나온 문장은 빼고 그 시트에만 있는 줄만 (같은 문장 되풀이 없이)
    shown, out = [], []
    for k in kept:
        mine = [t for t, kk in k["lines"] if not any(_similar(kk, x) for x in shown if abs(len(x) - len(kk)) < 40)]
        shown += [kk for _, kk in k["lines"]]
        out.append({"sheet": k["sheet"], "lines": [_clean_line(t) for t in mine][:200], "common": len(k["lines"]) - len(mine),
                    "also": k["also"], "only": k["only"]})
    return {"sheets": [o for o in out if o["lines"] or o["only"]], "key": key}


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


def extras(paths: list[str], photo_dir: Path | None = None) -> dict:
    """공정·장비·설명. 사진은 느려서(큰 엑셀을 통째로 열어야 함) photo_dir 를 줄 때만."""
    sheets = []
    for p in paths:
        try:
            sheets += [(f"{Path(p).name}:{n}" if len(paths) > 1 else n, rows) for n, rows in _sheets(p)]
        except Exception:
            continue
    return {"works": works(sheets), "equipment": equipment(sheets), "notes": notes(sheets),
            **({"photos": photos(paths, photo_dir)} if photo_dir is not None else {})}
