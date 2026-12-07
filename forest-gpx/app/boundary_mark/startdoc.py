"""착수계(엑셀·PDF·한글)에서 새 사업 정보 읽기

양식마다 조금씩 달라서 '이름표: 값' 줄을 찾는 방식. 이름표는 띄어 쓴 것('사 업 명')도 같은 것으로 봄.
못 찾은 칸은 비워 두고, 화면에서 사람이 확인·고침."""
from __future__ import annotations

import datetime as _dt
import io
import re
import struct
import zipfile
import zlib

# 이름표(띄어쓰기 뺀 것) → 칸
LABELS = {
    "name": ["사업명", "공사명", "용역명", "과업명", "건명", "사업건명"],
    "location": ["사업위치", "공사위치", "사업장소", "사업지", "대상지", "위치"],
    "area": ["사업면적", "사업량", "면적"],
    "amount": ["계약금액", "도급금액", "도급액", "사업비"],
    "contract_date": ["계약일자", "계약일", "계약년월일"],
    "start_date": ["착수일자", "착수일", "착수년월일", "착공일자", "착공일", "착공년월일"],
    "end_date": ["완료예정일자", "완료예정일", "준공예정일자", "준공예정일", "준공예정년월일", "준공기한", "완료기한",
                 "준공일자", "준공년월일", "준공일", "완료일자", "완료일"],
    "period": ["사업기간", "계약기간", "공사기간", "과업기간", "용역기간"],
    "contractor": ["상호", "업체명", "회사명", "계약업체"],
    "client_label": ["수신", "발주처", "발주기관", "수요기관"],
}
_LABEL_LIST = sorted(((lab, key) for key, labs in LABELS.items() for lab in labs), key=lambda x: -len(x[0]))

_NUM = re.compile(r"^\s*(?:\d{1,2}|[가-하]|[①-⑳])\s*[.)]\s*")
_DATE = re.compile(r"((?:19|20)\d\d)\s*[년.\-/]\s*(\d{1,2})\s*[월.\-/]\s*(\d{1,2})")
_HEAD = {"군수": "군", "시장": "시", "구청장": "구", "도지사": "도", "청장": "청", "소장": "소", "국장": "국",
         "본부장": "본부", "원장": "원", "사장": "", "이사장": ""}


SEP = " ¦ "  # 엑셀 칸 사이 (값이 옆 칸 '(단위: 원)' 같은 것과 섞이지 않게)
_UNIT = re.compile(r"[(\[]\s*단\s*위\s*[:：]?\s*[^)\]]{0,6}[)\]]|단\s*위\s*[:：]\s*(?:천\s*원|원|㎡|ha|m)(?![가-힣A-Za-z])")


class StartDocError(ValueError):
    pass


# ---- 파일 → 글자 줄 ----
def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (_dt.datetime, _dt.date)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _xlsx_lines(data: bytes) -> list[str]:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    out = []
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            cells = [c for c in (_cell(v) for v in row) if c]
            if cells:
                out.append(SEP.join(cells))
    return out


def _xls_lines(data: bytes) -> list[str]:
    import xlrd
    wb = xlrd.open_workbook(file_contents=data)
    out = []
    for ws in wb.sheets():
        for r in range(ws.nrows):
            cells = []
            for c in range(ws.ncols):
                cell = ws.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        cells.append(xlrd.xldate.xldate_as_datetime(cell.value, wb.datemode).strftime("%Y-%m-%d"))
                        continue
                    except Exception:  # noqa: BLE001
                        pass
                t = _cell(cell.value)
                if t:
                    cells.append(t)
            if cells:
                out.append(SEP.join(cells))
    return out


def _pdf_lines(data: bytes) -> list[str]:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = reader.pages[:5]
        plain = "\n".join((pg.extract_text() or "") for pg in pages)
    except Exception as e:  # noqa: BLE001
        raise StartDocError(f"PDF를 열지 못했습니다: {e}") from e
    # 한글에서 만든 PDF 는 이름표와 값이 따로 저장돼 있어 저장 순서대로 읽으면 섞임
    # → 화면 위치(줄) 기준으로 읽은 것을 먼저, 저장 순서로 읽은 것은 못 찾은 칸 보충용으로 뒤에
    try:
        layout = "\n".join((pg.extract_text(extraction_mode="layout") or "") for pg in pages)
    except Exception:  # noqa: BLE001
        layout = ""
    return layout.splitlines() + plain.splitlines()


def _hwpx_lines(data: bytes) -> list[str]:
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted(n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n))
        for n in names:
            xml = z.read(n).decode("utf-8", "replace")
            for para in re.findall(r"<hp:p\b.*?</hp:p>", xml, re.S):
                t = "".join(re.findall(r"<hp:t\b[^>]*>(.*?)</hp:t>", para, re.S))
                t = re.sub(r"<hp:tab[^>]*/>", "\t", t)
                t = re.sub(r"<[^>]+>", "", t)
                t = t.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
                if t.strip():
                    out.append(t)
    return out


# 한글(HWP 5) 문단 글자 속 조정 문자: 8칸짜리(뒤 7칸 건너뜀)
_HWP_LONG = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}
_HWP_PARA_TEXT = 67


def hwp_records_text(raw: bytes) -> list[str]:
    """HWP 본문 레코드 묶음 → 문단 글자 줄"""
    out, i = [], 0
    while i + 4 <= len(raw):
        head = struct.unpack_from("<I", raw, i)[0]
        i += 4
        tag, size = head & 0x3FF, (head >> 20) & 0xFFF
        if size == 0xFFF:
            if i + 4 > len(raw):
                break
            size = struct.unpack_from("<I", raw, i)[0]
            i += 4
        body = raw[i:i + size]
        i += size
        if tag != _HWP_PARA_TEXT:
            continue
        chars, k = [], 0
        n = len(body) // 2
        while k < n:
            c = struct.unpack_from("<H", body, k * 2)[0]
            if c in _HWP_LONG:
                if c == 9:
                    chars.append("\t")
                k += 8
                continue
            if c < 32:
                k += 1
                continue
            chars.append(chr(c))
            k += 1
        t = "".join(chars)
        if t.strip():
            out.append(t)
    return out


def _hwp_lines(data: bytes) -> list[str]:
    import olefile
    try:
        ole = olefile.OleFileIO(io.BytesIO(data))
    except Exception as e:  # noqa: BLE001
        raise StartDocError("한글 파일을 열지 못했습니다. 한글에서 PDF로 저장해서 올려 주세요.") from e
    with ole:
        hdr = ole.openstream("FileHeader").read()
        flags = struct.unpack_from("<I", hdr, 36)[0]
        if flags & 0x2:
            raise StartDocError("암호가 걸린 한글 파일입니다. 암호를 풀거나 PDF로 저장해서 올려 주세요.")
        if flags & 0x4:
            raise StartDocError("배포용 한글 파일은 읽을 수 없습니다. PDF로 저장해서 올려 주세요.")
        out = []
        secs = sorted((e for e in ole.listdir() if len(e) == 2 and e[0] == "BodyText"),
                      key=lambda e: int(re.sub(r"\D", "", e[1]) or 0))
        for e in secs:
            raw = ole.openstream(e).read()
            if flags & 0x1:
                raw = zlib.decompress(raw, -15)
            out += hwp_records_text(raw)
    return out


def text_lines(filename: str, data: bytes) -> list[str]:
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if ext in ("xlsx", "xlsm"):
        lines = _xlsx_lines(data)
    elif ext == "xls":
        lines = _xls_lines(data)
    elif ext == "pdf":
        lines = _pdf_lines(data)
    elif ext == "hwpx":
        lines = _hwpx_lines(data)
    elif ext == "hwp":
        lines = _hwp_lines(data)
    elif ext in ("jpg", "jpeg", "png", "tif", "tiff", "bmp", "gif"):
        raise StartDocError("사진·스캔 파일은 글자를 읽을 수 없습니다. 원본 한글·엑셀 파일이나 PDF로 저장한 파일을 올려 주세요.")
    else:
        raise StartDocError("착수계는 엑셀(xlsx·xls), PDF, 한글(hwp·hwpx) 파일만 읽을 수 있습니다.")
    lines = [re.sub(r"[ \t　\xa0]+", " ", ln).strip() for ln in lines]
    lines = [ln for ln in lines if ln]
    if not lines:
        if ext == "pdf":
            raise StartDocError("PDF에 글자가 없습니다 (스캔한 PDF로 보임). 원본 한글·엑셀 파일을 올려 주세요.")
        raise StartDocError("파일에서 글자를 찾지 못했습니다.")
    return lines


# ---- 글자 줄 → 사업 정보 ----
def _split_label(line: str):
    """'1. 사 업 명 : 값' → ('name', '값'). 이름표가 아니면 None"""
    s = re.sub(r"^[\s¦]+", "", _NUM.sub("", re.sub(r"^[\s¦]+", "", line)))
    compact = re.sub(r"\s", "", s)
    for lab, key in _LABEL_LIST:
        if compact.startswith(lab):
            # 원래 줄에서 이름표 글자 수만큼(띄어쓰기 빼고) 넘김
            k, got = 0, 0
            while k < len(s) and got < len(lab):
                if not s[k].isspace():
                    got += 1
                k += 1
            rest = s[k:]
            if rest[:1] and not re.match(r"[\s:：]", rest[:1]):
                continue  # '위치' 뒤에 붙은 다른 글자(예: '위치도') → 이름표 아님
            # 엑셀: 이름표 다음 칸(':' 칸은 건너뜀) 하나만 값. 옆 칸의 '(단위: 원)' 등은 버림
            parts = [x.strip() for x in rest.split("¦")]
            while parts and re.fullmatch(r"[:：]?", parts[0]):
                parts.pop(0)
            val = parts[0] if parts else ""
            val = _UNIT.sub("", val.lstrip(":：")).strip()
            return key, re.sub(r"\s{2,}", " ", val)
    return None


def _unspace(t: str) -> str:
    """'㈜ 산 천 애' → '㈜산천애' (한 글자씩 띄운 것만)"""
    toks = (t or "").split()
    return "".join(toks) if len(toks) >= 2 and all(len(x) == 1 for x in toks) else (t or "")


def parse_date(text: str) -> str:
    m = _DATE.search(text or "")
    if not m:
        return ""
    y, mo, d = map(int, m.groups())
    try:
        return _dt.date(y, mo, d).isoformat()
    except ValueError:
        return ""


def parse_amount(text: str) -> int | None:
    nums = [int(x.replace(",", "")) for x in re.findall(r"\d{1,3}(?:,\d{3})+|\d{4,}", text or "")]
    nums = [n for n in nums if n >= 1000 and not (1900 <= n <= 2100)]
    return max(nums) if nums else None


def _client_from(compact: str) -> str:
    """'철원군수귀하' → '철원군'"""
    for head in sorted(_HEAD, key=len, reverse=True):
        m = re.search(r"([가-힣]{1,20}?)" + head + r"(?:\(.*?\))?(?:귀하|귀중|$)", compact)
        if m:
            base = m.group(1)
            return base + _HEAD[head] if _HEAD[head] else base + head
    return compact[:80]


def _region(location: str, client: str) -> str:
    """지역 = 시·군 + 착수계 위치 그대로 (예: '철원군 근남면 잠곡리 산54-1임 외 5필지').
    위치에 도 이름이 있으면 빼고 시·군부터, 시·군이 없으면 발주처(○○군) 붙임"""
    toks = (location or "").split()
    k = next((n for n, t in enumerate(toks) if re.fullmatch(r"[가-힣]{1,6}(?:시|군)", t)), None)
    if k is not None:
        return " ".join(toks[k:])
    if toks and re.fullmatch(r"[가-힣]{1,6}(?:시|군)", client or ""):
        return client + " " + " ".join(toks)
    return " ".join(toks)


def parse_lines(lines: list[str]) -> dict:
    raw: dict[str, str] = {}
    client = ""
    for i, ln in enumerate(lines):
        hit = _split_label(ln)
        if hit:
            key, val = hit
            if not val and i + 1 < len(lines) and not _split_label(lines[i + 1]):
                val = lines[i + 1].lstrip(":： ").strip()  # 값이 다음 줄에 있는 양식
            if val and key not in raw:
                raw[key] = val
            continue
        compact = re.sub(r"[\s¦]", "", ln)
        if not client and re.search(r"(귀하|귀중)$", compact) and len(compact) <= 40:
            client = _client_from(compact)
    if not client and raw.get("client_label"):
        client = _client_from(re.sub(r"\s", "", raw["client_label"]))

    out = {"name": raw.get("name", "")[:120], "location": raw.get("location", ""), "area": raw.get("area", ""),
           "contractor": _unspace(raw.get("contractor", ""))[:80], "client": client[:80],
           "contract_date": parse_date(raw.get("contract_date", "")),
           "start_date": parse_date(raw.get("start_date", "")),
           "end_date": parse_date(raw.get("end_date", "")),
           "amount": parse_amount(raw.get("amount", ""))}
    if raw.get("period"):
        ds = [parse_date(p) for p in re.split(r"[~∼～〜]|부터|까지", raw["period"])]
        ds = [d for d in ds if d]
        if ds and not out["start_date"]:
            out["start_date"] = ds[0]
        if len(ds) > 1 and not out["end_date"]:
            out["end_date"] = ds[-1]
    m = re.search(r"(20\d\d)\s*년?", out["name"])
    year = int(m.group(1)) if m else None
    if not year:
        for k in ("start_date", "contract_date"):
            if out[k]:
                year = int(out[k][:4])
                break
    out["year"] = year
    out["region"] = _region(out["location"], client)[:80]
    out["memo"] = memo_of(out)
    out["found"] = [k for k in ("name", "year", "region", "client", "start_date", "end_date", "amount",
                                "contract_date", "contractor", "location", "area") if out.get(k)]
    return out


def memo_of(o: dict) -> str:
    parts = []
    if o.get("area"):
        parts.append("면적: " + o["area"])
    if o.get("amount"):
        parts.append(f"계약금액: {o['amount']:,}원")
    if o.get("contract_date"):
        parts.append("계약일: " + o["contract_date"])
    if o.get("contractor"):
        parts.append("계약자: " + o["contractor"])
    return "\n".join(parts)[:2000]


def read(filename: str, data: bytes) -> dict:
    if len(data) > 30 * 1024 * 1024:
        raise StartDocError("파일이 너무 큽니다 (30MB까지).")
    out = parse_lines(text_lines(filename, data))
    if not out["found"]:
        raise StartDocError("착수계 내용(사업명·계약일 등)을 찾지 못했습니다. 착수계 파일이 맞는지 확인해 주세요.")
    return out
