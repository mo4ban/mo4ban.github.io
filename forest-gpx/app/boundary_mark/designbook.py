"""설계서(엑셀) 읽기: 원가계산서 항목과 필지조서(설계 지번·사업면적).

설계사마다 양식이 조금씩 달라서 칸 위치가 아니라 '글자'로 찾는다.
- 원가계산서: '직접노무비'·'일반관리비' 같은 항목 이름이 있는 시트, '금액' 머리글 아래 숫자
- 필지조서: 머리글에 '지번'과 '면적'(또는 '지목')이 있는 시트
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .extract import JIMOK, looks_like_jibun, normalize_jibun


@dataclass
class CostLine:
    label: str      # 원가계산서에 적힌 이름 (예: 직접노무비)
    amount: int     # 원
    kind: str       # material, labor, expense, overhead, profit, vat, total
    blank: bool = False  # 원가계산서에 금액이 빈칸인 항목 (예: 국민건강보험료) — 빈칸 그대로 보여 준다


@dataclass
class ParcelLine:
    address: str
    jibun: str           # 정규화 (예: 산212-1)
    label: str           # 원래 표기
    jimok: str
    parcel_m2: float | None
    work_m2: float | None  # 설계서의 사업(시업)면적
    owner: str = ""        # 소유자 성명
    owner_addr: str = ""   # 소유자 주소
    contact: str = ""      # 소유자 연락처
    memo: str = ""         # 비고


@dataclass
class DesignBook:
    path: str
    project: str | None = None
    contract: int | None = None   # 도급액(총공사비, 부가세 포함)
    supply: int | None = None     # 공급가액(총원가)
    vat: int | None = None
    govt: int = 0                 # 관급자재대 (발주처가 직접 사서 주는 자재, 도급액 밖)
    total_project: int | None = None  # 총사업비(총공사비) = 도급액 + 관급자재대
    cost: list[CostLine] = field(default_factory=list)
    parcels: list[ParcelLine] = field(default_factory=list)
    parcel_tables: list[dict] = field(default_factory=list)  # 필지표 후보들 {sheet, parcels, work_ha, region}
    parcel_sheet: str | None = None
    site: str = ""  # 표지 소재지 글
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
def open_xlsx(path: str, read_only: bool = True):
    """openpyxl 로 연다. 인쇄 제목 등 이름 정의가 깨진('#N/A') 파일은 이름 정의를 뺀 사본으로 다시 연다."""
    import openpyxl
    try:
        return openpyxl.load_workbook(path, data_only=True, read_only=read_only)
    except ValueError:
        import re as _re
        import tempfile
        import zipfile
        tmp = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
        tmp.close()
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_DEFLATED) as zout:
            for it in zin.infolist():
                data = zin.read(it.filename)
                if it.filename == "xl/workbook.xml":
                    data = _re.sub(rb"<definedNames>.*?</definedNames>", b"", data, flags=_re.S)
                zout.writestr(it, data)
        return openpyxl.load_workbook(tmp.name, data_only=True, read_only=read_only)



_SHEET_CACHE: dict = {}
_SHEET_LOCK = __import__("threading").Lock()


def _sheets(path: str) -> list[tuple[str, list[list]]]:
    """시트별 값. 같은 파일은 한 번만 연다 (원가·필지 읽기, 공정·장비, 내역서가 같이 씀 — 큰 파일은 여는 데만 10초)."""
    try:
        st = Path(path).stat()
        key = (str(Path(path).resolve()), st.st_size, st.st_mtime_ns)
    except OSError:
        return _read_sheets(path)
    with _SHEET_LOCK:
        lock = _SHEET_CACHE.setdefault(("lock",) + key, __import__("threading").Lock())
    with lock:  # 같은 파일을 동시에 두 번 열지 않게
        if key not in _SHEET_CACHE:
            _SHEET_CACHE[key] = _read_sheets(path)
            data_keys = [k for k in _SHEET_CACHE if k[0] != "lock"]
            for old in data_keys[:-12]:  # 최근 파일 12개만 남김
                _SHEET_CACHE.pop(old, None)
        return _SHEET_CACHE[key]


def _read_sheets(path: str) -> list[tuple[str, list[list]]]:
    p = Path(path)
    if p.suffix.lower() == ".xls":
        import xlrd
        wb = xlrd.open_workbook(path)
        return [(sh.name, [sh.row_values(r) for r in range(sh.nrows)]) for sh in wb.sheets()]
    wb = open_xlsx(path, read_only=True)  # 수식은 계산된 값으로
    out = []
    for ws in wb.worksheets:
        out.append((ws.title, [list(r) for r in ws.iter_rows(values_only=True)]))
    wb.close()
    return out


def _why(e: Exception) -> str:
    t = str(e)
    if "password" in t.lower() or "encrypt" in t.lower() or "CompDoc" in t:
        return "암호가 걸렸거나 엑셀에서 '다른 이름으로 저장'이 필요한 파일입니다"
    if isinstance(e, PermissionError):
        return "다른 프로그램(엑셀)이 파일을 열고 있습니다. 엑셀을 닫고 다시 넣어 주세요"
    if "zip" in t.lower() or "Unsupported format" in t or "not a valid" in t.lower():
        return "엑셀 파일이 아니거나 깨진 파일입니다"
    return t[:160]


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
TOTAL = ("총원가", "도급액", "도급금액", "도급사업비", "도급공사비", "총공사비", "공사비계", "합계", "총계", "순공사원가", "순원가", "소계", "공급가액",
         "총사업비", "사업비계")
OVERHEAD = ("일반관리비",)
PROFIT = ("이윤",)
MATERIAL = ("재료비", "자재", "작업설", "부산물", "묘목", "약제")
LABOR = ("노무비", "인건비")
EXPENSE = ("경비", "보험", "연금", "퇴직", "분담금", "부담금", "비용", "공제부금", "안전", "보건", "환경보전", "수수료", "기계", "운반", "임차", "손해")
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
    if not ("일반관리비" in text and "이윤" in text and ("총원가" in text or "부가가치세" in text)):
        return 0  # 단가산출서·내역서처럼 원가 항목 일부만 있는 시트는 제외
    nums = sum(1 for r in rows[:80] for c in r if (_num(c) or 0) >= 1000)
    if nums < 5:
        return 0  # 다른 파일을 참조해 값이 #N/A 로 비어 있는 시트
    return sum(k in text for k in ("직접노무비", "일반관리비", "이윤", "부가가치세", "재료비", "경비", "원가계산", "총원가"))


def _amount_col(rows) -> int | None:
    for r in rows[:40]:
        for i, c in enumerate(r):
            if _s(c) in ("금액", "금액(원)", "공사비", "금액（원）"):
                return i
    return None


def parse_cost(rows) -> tuple[list[CostLine], dict]:
    col = _amount_col(rows)
    lines, seen = [], set()
    after_supply = False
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
        if not labels:
            continue
        if amt is None:
            # 금액 칸이 빈 항목(국민건강보험료 등)도 목록에서 없애지 않고 빈칸 줄로 남긴다
            if col is None or after_supply:
                continue
            label = next((l for l in reversed(labels) if _kind(l) in ("material", "labor", "expense")), None)
            if (not label or any(k in label for k in SKIP) or re.sub(r"\s", "", label) in ("재료비", "노무비", "경비")
                    or (label, None) in seen):
                continue
            seen.add((label, None))
            lines.append(CostLine(label, 0, _kind(label), blank=True))
            continue
        label = labels[-1] if _kind(labels[-1]) else next((l for l in reversed(labels) if _kind(l)), labels[-1])
        if any(k in label for k in SKIP):
            continue
        k = _kind(label)
        if not k or (label, amt) in seen:
            continue
        seen.add((label, amt))
        if after_supply and k in ("material", "labor", "expense"):
            k = "govt"  # 총원가 아래에 붙는 자재대는 관급자재 (도급사 몫이 아님)
        if "관급" in label:
            k = "govt"
        lines.append(CostLine(label, int(round(amt)), k))
        if k == "total" and any(t in label for t in ("총원가", "공급가액")):
            after_supply = True
    # 항목 이름이 '재료비/노무비/경비' 처럼 묶음이고 아래 세부 항목이 있으면 묶음은 합계로 본다
    for cat, kind in (("재료비", "material"), ("노무비", "labor"), ("경비", "expense")):
        if sum(1 for l in lines if l.kind == kind) > 1:
            for l in lines:
                if l.label == cat and l.kind == kind:
                    l.kind = "total"
    tot = {"contract": None, "supply": None, "vat": None, "govt": 0, "total_project": None}
    for l in lines:
        if l.kind == "vat":
            tot["vat"] = l.amount
        if l.kind == "govt":
            tot["govt"] += l.amount
        if l.kind == "total" and any(k in l.label for k in ("도급액", "도급금액", "도급공사비", "도급사업비")):
            tot["contract"] = l.amount
        if l.kind == "total" and any(k in l.label for k in ("총공사비", "총사업비")):
            tot["total_project"] = l.amount
        if l.kind == "total" and any(k in l.label for k in ("총원가", "공급가액")):
            tot["supply"] = l.amount
    return lines, tot


# ---------- 필지조서 ----------
WORK_KEYS = ("사업면적", "시업면적", "대상면적", "실시면적", "작업면적", "설계면적", "사업물량", "방제면적", "조림면적", "시행면적")
AREA_KEYS = ("지적면적", "필지면적", "공부면적", "지적", "면적")


def _find_header(rows):
    """'지번'이 있는 줄을 찾고, 그 위아래 줄까지 칸별로 합쳐 머리글을 만든다(병합 셀 대응)."""
    for i, r in enumerate(rows[:40]):
        if not any(_s(c) == "지번" or _s(c).endswith("지번") for c in r):
            continue
        is_data = lambda row: any(looks_like_jibun(str(c)) for c in row if c is not None)
        lo = i
        while lo > max(0, i - 2) and not is_data(rows[lo - 1]):
            lo -= 1
        hi = i + 1
        while hi < min(len(rows), i + 3) and not is_data(rows[hi]):
            hi += 1
        width = max(len(x) for x in rows[lo:hi])
        grid = [[(_s(rows[k][c]) if c < len(rows[k]) and _num(rows[k][c]) is None else "") for c in range(width)]
                for k in range(lo, hi)]
        # 병합 셀: 위 줄이 비었고 아래 줄에 글자가 있으면 왼쪽(병합 시작 칸)의 위 줄 글자를 이어받음
        # 예) '소유자'(병합) 아래 '주소','성명' → '소유자주소','소유자성명'
        for k in range(len(grid) - 1):
            for c in range(width):
                if grid[k][c] or not any(grid[m][c] for m in range(k + 1, len(grid))):
                    continue
                for back in range(1, 5):
                    if c - back < 0:
                        break
                    if grid[k][c - back]:
                        grid[k][c] = grid[k][c - back]
                        break
        head = []
        for c in range(width):
            parts = [grid[k][c] for k in range(len(grid)) if grid[k][c]]
            head.append("".join(dict.fromkeys(parts)))
        text = "".join(head)
        if "면적" in text or "지목" in text or "물량" in text:
            # 데이터 시작: 머리글 줄들 다음 (단위만 있는 줄·번호 줄도 건너뜀)
            return hi, head
    return None, None


def parse_parcels(rows) -> list[ParcelLine]:
    hi, head = _find_header(rows)
    if hi is None:
        return []

    def col(keys, avoid=()):
        for i, c in enumerate(head):
            if any(k in c for k in keys) and not any(a in c for a in avoid):
                return i
        return None
    c_j = next((i for i, c in enumerate(head) if c.endswith("지번") or c == "지번"), None)
    c_jm = col(("지목",))
    c_work = col(WORK_KEYS, avoid=("제외",))
    c_area = col(AREA_KEYS, avoid=WORK_KEYS + ("제외", "단위"))
    addr_cols = [i for i, c in enumerate(head) if i != c_j and i != c_jm
                 and not any(x in c for x in ("지목", "지번", "면적", "물량", "소유자", "성명", "연락"))
                 and (any(k in c for k in ("읍면", "리동", "동리", "소재지", "시군")) or c in ("리", "동", "읍면", "리동"))]
    # 소유자 칸: '소유자' 묶음 안의 성명·주소·연락처 (벌채자·묘목생산자 묶음은 제외)
    others = ("벌채자", "생산자", "시공자", "설계자")
    own = [i for i, c in enumerate(head) if "소유자" in c]
    pick = lambda keys, pool: next((i for i in pool if any(k in head[i] for k in keys)), None)
    c_owner = pick(("성명", "이름"), own) if own else pick(("성명", "소유자"), [i for i, c in enumerate(head) if not any(o in c for o in others)])
    if c_owner is None and own:
        c_owner = own[0]
    c_oaddr = pick(("주소",), own)
    c_contact = pick(("연락", "전화", "휴대"), own) if own else pick(("연락", "전화", "휴대"), [i for i, c in enumerate(head) if not any(o in c for o in others)])
    c_memo = pick(("비고", "메모", "특이"), range(len(head)))
    unit = lambda c: (None if c is None else ("ha" if "ha" in head[c].lower() else ("m2" if ("㎡" in head[c] or "m2" in head[c].lower()) else None)))
    u_work, u_area = unit(c_work), unit(c_area)
    out, last = [], {}
    for r in rows[hi:]:
        if c_j is None or c_j >= len(r):
            continue
        cells = [_s(c) for c in r]
        if any(c in ("합계", "소계", "계", "총계") for c in cells):
            continue
        raw = str(r[c_j]).strip() if r[c_j] is not None else ""
        jm = str(r[c_jm]).strip() if c_jm is not None and c_jm < len(r) and r[c_jm] is not None else ""
        lab = raw + (jm if jm and not raw.endswith(jm) else "")
        if not looks_like_jibun(lab) and not looks_like_jibun(raw):
            continue  # 순번·단위 줄 같은 숫자만 있는 칸은 지번이 아님
        j = normalize_jibun(raw)
        parts = []
        for c in addr_cols:  # 병합 셀로 비어 있으면 위 줄 값
            v = str(r[c]).strip() if c < len(r) and r[c] not in (None, "") else last.get(c, "")
            last[c] = v
            if v:
                parts.append(v)

        def val(c):
            return _num(r[c]) if c is not None and c < len(r) else None
        def txt(c):
            if c is None or c >= len(r) or r[c] in (None, ""):
                return ""
            v = r[c]
            return (str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)).strip()
        out.append(ParcelLine(" ".join(parts), j, lab or raw, jm or (raw[-1] if raw and raw[-1] in JIMOK else ""),
                              val(c_area), val(c_work), txt(c_owner), txt(c_oaddr), txt(c_contact), txt(c_memo)))
    # 단위: 머리글에 없으면 값 크기로 (사업면적이 모두 500 미만이면 ha)
    def conv(attr, u):
        vals = [getattr(p, attr) for p in out if getattr(p, attr) is not None]
        is_ha = u == "ha" or (u is None and vals and max(vals) < (500 if attr == "work_m2" else 100))
        if is_ha:
            for p in out:
                if getattr(p, attr) is not None:
                    setattr(p, attr, getattr(p, attr) * 10000)
    conv("work_m2", u_work)
    conv("parcel_m2", u_area)
    return out


def _site_text(sheets) -> str:
    """표지·설명서의 '소재지/위치' 글 (예: 철원군 동송읍 이평리 산47임 외 25필지)."""
    out = []
    for name, rows in sheets:
        if not any(k in name for k in ("표지", "설명", "개요", "목록", "원가")):
            continue
        for r in rows[:60]:
            for c in r:
                t = re.sub(r"\s+", " ", str(c or "")).strip()
                if re.search(r"(소\s*재\s*지|위\s*치)\s*[:：]", t) or re.search(r"[가-힣]+리\s*산?\s*\d+", t):
                    out.append(t)
    return " ".join(out)[:2000]


def _site_score(t: dict, site: str) -> int:
    if not site:
        return 0
    sc = 0
    words = {w for p in t["parcels"] for w in p.address.split() if len(w) >= 2}
    sc += sum(1 for w in words if w in site or (w + "리") in site or (w + "읍") in site)
    js = {p.jibun for p in t["parcels"]}
    for m in re.finditer(r"외\s*(\d+)\s*필지", site):  # '산47임 외 25필지' → 26필지 표
        if len(js) == int(m.group(1)) + 1:
            sc += 5
            break
    for m in re.finditer(r"(산\s*\d+(?:-\d+)?)", site):
        j = normalize_jibun(m.group(1))
        if j and any(p.jibun == j for p in t["parcels"]):
            sc += 3
    return sc


def pick_parcel_table(tables: list[dict], drawing_jibun: set[str] | None = None, site: str = "") -> dict | None:
    """도면 지번과 가장 많이 겹치는 필지표. 도면이 없으면 표지 소재지와 맞는 표, 그다음 사업면적이 있고 필지가 많은 표."""
    if not tables:
        return None
    if drawing_jibun:
        def score(t):
            js = {p["jibun"] if isinstance(p, dict) else p.jibun for p in t["parcels"]}
            return (len(js & drawing_jibun) / max(len(js), 1), len(js & drawing_jibun))
        best = max(tables, key=score)
        if score(best)[1] > 0:
            return best
    nm = lambda t: t["sheet"].split(":")[-1]
    return max(tables, key=lambda t: (_site_score(t, site), "필지" in nm(t), t["work_ha"] > 0, "조서" in nm(t) or "내역" in nm(t), len(t["parcels"])))


def _project_name(sheets) -> str | None:
    for _name, rows in sheets:
        for r in rows[:30]:
            cells = [str(c).strip() for c in r if c is not None and str(c).strip()]
            for i, c in enumerate(cells):
                if re.sub(r"\s+", "", c) in ("공사명", "사업명", "건명", "용역명"):
                    nxt = [x for x in cells[i + 1:i + 3] if x.strip() not in (":", "：")]
                    if nxt and len(nxt[0]) >= 4:
                        return nxt[0]
                m = re.match(r"^[◎◈○●▶▷■□\-\s]*(공\s*사\s*명|사\s*업\s*명|건\s*명)\s*[:：]\s*(.+)$", c)
                if m and len(m.group(2).strip()) >= 4:
                    return m.group(2).strip()
    order = sorted(sheets, key=lambda t: 0 if "표지" in t[0] else (1 if "개요" in t[0] else 2))
    for name, rows in order:  # 표지·개요의 '2026년 ○○사업' 같은 제목
        if not any(k in name for k in ("표지", "목록", "개요")):
            continue
        for r in rows[:40]:
            for c in r:
                t = re.sub(r"\s+", " ", str(c or "")).strip()
                if 8 <= len(t) <= 70 and re.search(r"20\d\d", t) and re.search(r"사업|숲가꾸기|조림|방제|주사", t) \
                        and not re.search(r"[0-9,]{6,}원|발주|설계자|일자|요율|고시|보험", t):
                    return t
    return None


def read_designbook(path: str | list[str], progress=None) -> DesignBook:
    """설계서 엑셀 하나 또는 여러 개(원가계산서와 필지조서가 다른 파일에 있는 경우).
    progress(i, 이름, 상태, 설명): 파일마다 '읽는 중' → '읽음'/'실패' 를 알린다."""
    paths = [path] if isinstance(path, str) else list(path)
    sheets, failed = [], []
    for i, p in enumerate(paths):
        name = Path(p).name
        if progress:
            progress(i, name, "reading", "")
        try:
            got = _sheets(p)
            sheets += [(f"{name}:{n}" if len(paths) > 1 else n, rows) for n, rows in got]
            if progress:
                progress(i, name, "done", f"시트 {len(got)}개")
        except Exception as e:  # 한 파일이 깨져도 나머지는 읽고, 어느 파일이 왜 안 됐는지 남긴다
            failed.append(name)
            if progress:
                progress(i, name, "failed", _why(e))
    if paths and len(failed) == len(paths):
        raise ValueError("엑셀 파일을 하나도 열지 못했습니다 (" + ", ".join(failed) + ")")
    book = DesignBook(";".join(paths), sheets=[n for n, _ in sheets])
    if failed:
        book.notes.append("열지 못한 파일: " + ", ".join(failed))
    book.project = _project_name(sheets)
    scored = sorted(((n, rows, _cost_sheet_score(rows)) for n, rows in sheets), key=lambda t: -t[2])
    scored = [t for t in scored if t[2] > 0]
    named = [t for t in scored if "원가계산" in t[0]]
    pick = named[0] if named else (scored[0] if scored else None)
    if pick:
        book.cost, tot = parse_cost(pick[1])
        book.contract, book.supply, book.vat = tot["contract"], tot["supply"], tot["vat"]
        book.govt, book.total_project = tot["govt"], tot["total_project"]
        book.notes.append(f"원가계산서: '{pick[0]}' 시트")
        items = sum(l.amount for l in book.cost if l.kind in ("material", "labor", "expense", "overhead", "profit"))
        if book.supply and abs(items - book.supply) > max(1000, book.supply * 0.001):
            book.notes.append(f"항목 합계 {items:,}원이 총원가 {book.supply:,}원과 다릅니다. 항목을 확인하세요.")
        if book.contract is None and book.supply is not None and book.vat is not None:
            # 도급액 = 총원가 + 부가세, 천원 미만 버림 (관급자재대는 제외)
            book.contract = (book.supply + book.vat) // 1000 * 1000
        if book.govt:
            book.notes.append(f"관급자재대 {book.govt:,}원은 발주처 몫이라 도급액·수익 계산에서 뺐습니다.")
    else:
        book.notes.append("원가계산서 시트를 찾지 못했습니다.")
    for n, rows in sheets:
        ps = parse_parcels(rows)
        if ps:
            regions = [p.address.split()[-1] for p in ps if p.address]
            region = max(set(regions), key=regions.count) if regions else ""
            book.parcel_tables.append({"sheet": n, "parcels": ps, "region": region,
                                       "work_ha": round(sum(p.work_m2 or 0 for p in ps) / 10000, 2)})
    book.site = _site_text(sheets)
    t = pick_parcel_table(book.parcel_tables, site=book.site)
    if t:
        book.parcels, book.parcel_sheet = t["parcels"], t["sheet"]
        others = [x["sheet"] for x in book.parcel_tables if x is not t]
        book.notes.append(f"필지조서: '{t['sheet']}' 시트, {len(t['parcels'])}필지, 사업면적 {t['work_ha']}ha"
                          + (f" (다른 필지표 {len(others)}개는 도면과 대조해 고를 수 있음)" if others else ""))
    else:
        book.notes.append("필지조서(지번·면적 표)를 찾지 못했습니다.")
    return book


def use_parcel_table(book: DesignBook, drawing_jibun: set[str]) -> str | None:
    """도면 지번과 가장 맞는 필지표로 바꾼다. 바뀐 시트 이름을 돌려준다."""
    t = pick_parcel_table(book.parcel_tables, drawing_jibun, book.site)
    if t and t["sheet"] != book.parcel_sheet:
        book.parcels, book.parcel_sheet = t["parcels"], t["sheet"]
        return t["sheet"]
    return None
