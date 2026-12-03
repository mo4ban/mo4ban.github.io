"""나라장터 홈페이지(www.g2b.go.kr)의 '입찰공고목록' 검색을 그대로 쓴다.

공공데이터포털 API 는 참가제한지역을 시·군 단위로 거르지 못하고, 2026-11 개편 뒤 조회 기간 제한도 있어
홈페이지에서 보는 결과와 달랐다. 그래서 홈페이지의 검색 버튼이 보내는 요청을 똑같이 보낸다.
- 참가제한지역: 법정동 코드 10자리 (예: 5178000000 = 강원특별자치도 철원군)
- 업종: 업종코드 4자리 (예: 1475 = 산림사업법인(숲가꾸기 및 병해충방제))
요청 모양은 사용자가 크롬 개발자도구에서 복사해 준 실제 검색 요청(2026-12)을 따른다.
"""
from __future__ import annotations

import html
import http.cookiejar
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

HOME = "https://www.g2b.go.kr/"
SEARCH = "https://www.g2b.go.kr/pn/pnp/pnpe/BidPbac/selectBidPbacScrollTypeList.do"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "Content-Type": "application/json;charset=UTF-8",
    "Accept": "application/json",
    "Origin": "https://www.g2b.go.kr",
    "Referer": "https://www.g2b.go.kr/",
    "User-Agent": UA,
    "Menu-Info": json.dumps({"menuNo": "01175", "menuCangVal": "PNPE001_01", "bsneClsfCd": "%EC%97%85130026",
                             "scrnNo": "00941"}),
    "Target-Id": "btnS0004",
    "submissionid": "mf_wfm_container_tacBidPbancLst_contents_tab2_body_sbmPbancBidPbancLst",
}
KNOWN_INDUSTRY = {"1475": "산림사업법인(숲가꾸기 및 병해충방제)"}
PAGE = 100
MAX_PAGES = 10


class SiteError(RuntimeError):
    pass


# ---------- 시·도 / 시·군·구 → 법정동 코드 ----------
@lru_cache(maxsize=1)
def regions() -> list[dict]:
    """[{code, sido, sigungu, name}] — 시·도 줄은 sigungu 가 빈칸."""
    rows = json.loads((Path(__file__).with_name("regions.json")).read_text(encoding="utf-8"))
    return [{"code": c, "sido": sd, "sigungu": sg, "name": (sd + " " + sg).strip()} for c, sd, sg in rows]


def find_region(text: str) -> dict | None:
    """'강원특별자치도 철원군', '철원군', '철원', '강원 철원군', '5178000000' 모두 받는다."""
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t:
        return None
    rs = regions()
    if t.isdigit():
        return next((r for r in rs if r["code"] == t.ljust(10, "0")), None)
    exact = [r for r in rs if r["name"] == t]
    if exact:
        return exact[0]
    words = t.split()
    last = words[-1]
    sg = [r for r in rs if r["sigungu"] and (r["sigungu"] == last or r["sigungu"].rstrip("시군구") == last.rstrip("시군구"))]
    if len(words) > 1 and sg:  # 시·도 이름 일부로 좁힘 ('강원 철원군')
        sg = [r for r in sg if words[0][:2] in r["sido"]] or sg
    if sg:
        return sg[0]
    sd = [r for r in rs if not r["sigungu"] and (r["sido"] == t or r["sido"].startswith(t[:2]))]
    return sd[0] if sd else None


# ---------- 검색 ----------
def _opener():
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    try:  # 홈페이지를 한 번 열어 세션 쿠키를 받는다
        op.open(urllib.request.Request(HOME, headers={"User-Agent": UA}), timeout=20).read(2000)
    except Exception:
        pass
    return op


def _payload(keyword: str, bgn: str, end: str, rgn: dict | None, ind: str, page: int) -> dict:
    ind = (ind or "").strip()
    return {"dlBidPbancLstM": {
        "untyBidPbancNo": "", "bidPbancNo": "", "bidPbancOrd": "", "prcmBsneUntyNoOrd": "",
        "prcmBsneSeCd": "0000 조070001 조070002 조070003 조070004 조070005 민079999",
        "bidPbancNm": keyword or "", "pbancPstgDt": "", "ldocNoVal": "", "bidPrspPrce": "", "ctrtDmndRcptNo": "",
        "dmstcOvrsSeCd": "", "pbancKndCd": "공440002", "ctrtTyCd": "", "bidCtrtMthdCd": "", "scsbdMthdCd": "",
        "fromBidDt": bgn, "toBidDt": end, "minBidPrspPrce": "", "maxBidPrspPrce": "",
        "bsneAllYn": "Y", "frcpYn": "Y", "rsrvYn": "Y", "laseYn": "Y", "untyGrpGb": "", "dmstNm": "", "pbancPicNm": "",
        "odnLmtLgdngCd": rgn["code"] if rgn else "", "odnLmtLgdngNm": rgn["name"] if rgn else "",
        "intpCd": ind if ind.isdigit() else "", "intpNm": KNOWN_INDUSTRY.get(ind, "" if ind.isdigit() else ind),
        "dtlsPrnmNo": "", "dtlsPrnmNm": "", "slprRcptDdlnYn": "", "lcrtTyCd": "", "isMas": "", "isElpdt": "",
        "oderInstUntyGrpNo": "", "instSearchRangeYn": "", "esdacYn": "", "infoSysCd": "정010029",
        "contxtSeCd": "콘010006", "bidDateType": "R", "brcoOrgnCd": "", "deptOrgnCd": "", "isShop": "",
        "srchTy": "0", "cangParmVal": "", "currentPage": str(page) if page > 1 else "",
        "recordCountPerPage": str(PAGE), "startIndex": (page - 1) * PAGE + 1, "endIndex": page * PAGE}}


def _rows(data) -> list[dict]:
    if isinstance(data, dict):
        for k in ("result", "dlBidPbancLstD", "dlBidPbancLst", "data", "list", "rows"):
            v = data.get(k)
            if isinstance(v, list):
                return v
        for v in data.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
    return data if isinstance(data, list) else []


def _post(op, body: dict) -> dict:
    req = urllib.request.Request(SEARCH, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), headers=HEADERS, method="POST")
    try:
        with op.open(req, timeout=30) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise SiteError(f"나라장터 응답 {e.code}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SiteError(f"나라장터에 연결하지 못했습니다: {getattr(e, 'reason', e)}") from e
    try:
        return json.loads(raw)
    except ValueError as e:
        raise SiteError("나라장터가 검색 결과 대신 다른 화면을 보냈습니다: " + raw[:80].strip()) from e


def _g(it: dict, *ks) -> str:
    """값을 글자로. 나라장터는 괄호 등을 '&#40;' 처럼 보내므로 풀어 준다."""
    return next((html.unescape(html.unescape(str(it[k]))).strip() for k in ks if it.get(k) not in (None, "")), "")


def _num(v: str):
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return None


def _row(it: dict) -> dict:
    no = re.sub(r"\s", "", _g(it, "bidPbancUntyNoOrd", "bidPbancNoOrd", "bidPbancNo", "untyBidPbancNo"))
    base, _, ordv = no.partition("-")
    ordv = ordv or _g(it, "bidPbancOrd", "bidPbancUntyOrd") or "000"
    kind = _g(it, "prcmBsneSeCdNm", "bsneClsfCdNm", "prcmBsneSeNm")
    # 게시일시 칸에 '게시<br/>(마감)' 이 함께 온다: '2026/12/02 18:20<br/>(2026/12/08 11:00)'
    pc = re.split(r"<br\s*/?>", _g(it, "pbancPstgDt", "bidNtceDt"))
    posted = pc[0].strip()
    close = pc[1].strip().strip("()") if len(pc) > 1 else _g(it, "bidPbancLastRcptYmd", "slprRcptDdlnDt", "bidClseDt")
    return {"kind": kind or "-", "bid_no": base, "bid_ord": ordv, "name": _g(it, "bidPbancNm"),
            "org": _g(it, "oderInstUntyGrpNm", "pbancInstUntyGrpNm", "instNm", "ntceInsttNm"),
            "demand": _g(it, "dmstNm", "dmndInstNm", "dminsttNm"),
            "posted": posted, "close": close,
            "open": _g(it, "onbsPrnmntDt", "opengDt"), "presmpt": _num(_g(it, "prspPrce", "bidPrspPrce")),
            "budget": _num(_g(it, "alotBgtAmt")), "method": _g(it, "scsbdMthdNm", "bidCtrtMthdNm"),
            "award_method": _g(it, "scsbdMthdNm"), "notice_kind": _g(it, "pbancKndNm"),
            "state": _g(it, "pbancSttsNm", "bidNtceSttusNm", "bidPgstNm"),
            "url": "", "award": None}


def _save_sample(it: dict) -> None:
    try:
        d = Path.home() / ".boundary_mark"
        d.mkdir(parents=True, exist_ok=True)
        (d / "g2b_site_sample.json").write_text(json.dumps(it, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def search(keyword: str = "", days: int = 30, region: str = "", industry: str = "", kinds=("cnstwk", "servc"),
           org: str = "", now: datetime | None = None, opener=None) -> dict:
    now = now or datetime.now()
    rgn = find_region(region) if region else None
    if region and not rgn:
        raise SiteError(f"참가제한지역 '{region}' 을 찾지 못했습니다. 시·도와 시·군·구를 목록에서 고르세요.")
    op = opener or _opener()
    bgn, end = (now - timedelta(days=int(days))).strftime("%Y%m%d"), now.strftime("%Y%m%d")
    out, sample_done = {}, False
    for page in range(1, MAX_PAGES + 1):
        rows = _rows(_post(op, _payload(keyword, bgn, end, rgn, industry, page)))
        for it in rows:
            if not sample_done:
                _save_sample(it); sample_done = True
            r = _row(it)
            if r["bid_no"]:
                cur = out.get(r["bid_no"])
                if not cur or r["bid_ord"] > cur["bid_ord"]:
                    out[r["bid_no"]] = r
        if len(rows) < PAGE:
            break
    rows = list(out.values())
    want = {"cnstwk": "공사", "servc": "용역"}
    names = [want[k] for k in kinds if k in want]
    if names and len(names) < 2:  # 공사만 / 용역만 (일반용역·기술용역 모두 용역)
        rows = [r for r in rows if any(n in r["kind"] for n in names)]
    if org:
        rows = [r for r in rows if org.replace(" ", "") in (r["org"] + r["demand"]).replace(" ", "")]
    rows.sort(key=lambda r: r["posted"], reverse=True)
    steps = ["나라장터 홈페이지 검색"
             + (f" · 참가제한지역 {rgn['name']}({rgn['code']})" if rgn else "")
             + (f" · 업종 {industry}" + (f" {KNOWN_INDUSTRY[industry]}" if industry in KNOWN_INDUSTRY else "") if industry else "")
             + f" · {bgn}~{end}"]
    return {"bids": rows, "base": "나라장터 홈페이지", "steps": steps, "region": rgn}


# ---------- 사업명으로 공고 찾기 (낙찰정보 불러오기용) ----------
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


def find_by_name(project: str, region: str = "강원특별자치도 철원군", industry: str = "1475",
                 now: datetime | None = None, opener=None, limit: int = 5) -> dict:
    """설계서 사업명과 비슷한 공고를 참가제한지역·업종으로 찾는다.
    사업명에 연도가 있으면 그 해(와 전해 가을)를, 없으면 최근 1년을 90일씩 나눠 찾는다."""
    now = now or datetime.now()
    m = re.search(r"(20\d\d)\s*년", project or "")
    if m:
        y = int(m.group(1))
        bgn, end = datetime(y - 1, 9, 1), min(datetime(y, 12, 31), now)
    else:
        bgn, end = now - timedelta(days=365), now
    if bgn > now:
        bgn, end = now - timedelta(days=365), now
    op = opener or _opener()
    seen, cands, cur, steps = set(), [], end, []
    while cur > bgn:
        start = max(bgn, cur - timedelta(days=90))
        days = (cur - start).days
        res = search("", days, region, industry, now=cur, opener=op)
        steps += res["steps"]
        for r in res["bids"]:
            if r["bid_no"] in seen:
                continue
            seen.add(r["bid_no"])
            r["score"] = round(name_score(project, r["name"]), 3)
            cands.append(r)
        cur = start - timedelta(days=1)
    cands.sort(key=lambda r: -r["score"])
    good = [r for r in cands if r["score"] >= 0.45][:limit]
    return {"candidates": good, "searched": len(cands), "steps": steps,
            "range": f"{bgn:%Y-%m-%d}~{end:%Y-%m-%d}"}
