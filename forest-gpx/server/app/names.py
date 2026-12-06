"""사업명 비교 · 안전한 폴더/파일 이름

name_score 는 통합 프로그램 boundary_mark/g2b_site.py 의 name_score 와 같은 규칙
(서버는 따로 설치되므로 복사본. app/tests/test_server_names_sync.py 가 둘이 같은지 확인)."""
import re
import unicodedata

BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}


def safe_name(name: str, fallback: str = "이름없음", limit: int = 80) -> str:
    """윈도우·NAS 에서 모두 쓸 수 있는 한 칸 이름 (폴더 구분자·'..'·예약어 없음)"""
    s = unicodedata.normalize("NFC", name or "")
    s = BAD.sub("_", s)
    s = re.sub(r"\.{2,}", ".", s)  # ".." 없음
    s = re.sub(r"\s+", " ", s).strip().strip(".").strip()
    if s.split(".")[0].upper() in _RESERVED:
        s = "_" + s
    if len(s) > limit:
        stem, dot, ext = s.rpartition(".")
        if dot and 0 < len(ext) <= 8:
            s = stem[: limit - len(ext) - 1].rstrip() + "." + ext
        else:
            s = s[:limit].rstrip()
    return s or fallback


def norm(name: str) -> str:
    """같은 사업인지 볼 때 쓰는 이름 (띄어쓰기·괄호 기호·가운뎃점 무시)"""
    s = unicodedata.normalize("NFC", name or "")
    return re.sub(r"[\s()（）\[\]·.,\-_]", "", s).lower()


def _name_key(t: str) -> str:
    t = re.sub(r"\(.*?\)|\[.*?\]", "", t or "")
    t = re.sub(r"20\d\d\s*년?\s*(도)?|사업|용역|공사|설계|실시|긴급|재공고|\s|[^\w가-힣]", "", t)
    return t


def name_score(a: str, b: str) -> float:
    """두 사업명이 얼마나 같은지 0~1. 연도·괄호·'사업' 같은 흔한 말은 빼고 비교."""
    from difflib import SequenceMatcher
    x, y = _name_key(a), _name_key(b)
    if not x or not y:
        return 0.0
    r = SequenceMatcher(None, x, y, autojunk=False).ratio()
    if x in y or y in x:
        r = max(r, 0.9)
    r = min(r, 0.95) if (a or "").strip() != (b or "").strip() else 1.0
    # 괄호 속 지구·권역 이름이 같으면 가산 ('(1지구)', '(갈말권역)')
    pa, pb = re.findall(r"\(([^)]*)\)", a or ""), re.findall(r"\(([^)]*)\)", b or "")
    if pa and pb:
        if any(re.sub(r"\s", "", p) == re.sub(r"\s", "", q) for p in pa for q in pb):
            r = min(1.0, r + 0.1)
        else:  # '(1지구)'와 '(2지구)'는 다른 사업
            r = max(0.0, r - 0.2)
    return round(r, 3)
