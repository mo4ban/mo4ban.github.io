"""나라장터 낙찰 결과 조회 (공공데이터포털 '조달청_나라장터 낙찰정보서비스').

서비스키는 ~/.boundary_mark/koneps.key (첫 줄) 또는 환경변수 KONEPS_KEY.
공고번호로 공사·용역·물품 낙찰 현황을 차례로 찾아 낙찰금액·낙찰률·낙찰업체를 돌려준다.
API 주소가 바뀌어도 쓸 수 있게 신·구 주소를 모두 시도한다.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass

# 낙찰정보서비스: 2026-11 개편 뒤 주소·기능 이름 끝에 02 (입찰공고정보서비스와 같음). 옛 주소는 NO_OPENAPI 로 막힘 → 새 주소부터
AWARD_APIS = [("https://apis.data.go.kr/1230000/as/ScsbidInfoService02", "02"),
              ("https://apis.data.go.kr/1230000/as/ScsbidInfoService", ""),
              ("https://apis.data.go.kr/1230000/ScsbidInfoService", "")]
BASES = [b for b, _ in AWARD_APIS]
_SFX = dict(AWARD_APIS)
OPS = [("공사", "getScsbidListSttusCnstwk"), ("용역", "getScsbidListSttusServc"), ("물품", "getScsbidListSttusThng")]
KEYFILE_NAME = "koneps.key"


class KonepsError(RuntimeError):
    code = ""      # 조달청 결과코드 (07 = 입력범위값 초과 등)
    status = 0


def _too_long(e: Exception) -> bool:
    """조회 기간이 길어서 난 오류인가 (2026-11 개편 뒤 7일 이상이면 07 입력범위값 초과)."""
    t = str(e)
    return getattr(e, "code", "") == "07" or "입력범위" in t or "INPUT_RANGE" in t.upper() or "범위값" in t


@dataclass
class Award:
    kind: str
    bid_no: str
    bid_ord: str
    name: str
    org: str
    winner: str
    amount: int | None
    rate: float | None
    date: str
    participants: int | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def load_key() -> str | None:
    k = os.environ.get("KONEPS_KEY")
    if k:
        return k.strip()
    f = os.path.join(os.path.expanduser("~"), ".boundary_mark", KEYFILE_NAME)
    if os.path.exists(f):
        lines = open(f, encoding="utf-8").read().split()
        return lines[0] if lines else None
    return None


def save_key(key: str) -> None:
    d = os.path.join(os.path.expanduser("~"), ".boundary_mark")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, KEYFILE_NAME)
    with open(p, "w", encoding="utf-8") as f:
        f.write(key.strip() + "\n")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


AWARD_KEYFILE_NAME = "koneps_award.key"


def load_award_key() -> str | None:
    """낙찰정보서비스 키. 따로 넣지 않았으면 입찰공고정보서비스 키를 같이 쓴다."""
    k = os.environ.get("KONEPS_AWARD_KEY")
    if k:
        return k.strip()
    f = os.path.join(os.path.expanduser("~"), ".boundary_mark", AWARD_KEYFILE_NAME)
    if os.path.exists(f):
        t = open(f, encoding="utf-8").read().split()
        if t:
            return t[0]
    return load_key()


def has_own_award_key() -> bool:
    return os.path.exists(os.path.join(os.path.expanduser("~"), ".boundary_mark", AWARD_KEYFILE_NAME))


def save_award_key(key: str) -> None:
    global KEYFILE_NAME
    keep, KEYFILE_NAME = KEYFILE_NAME, AWARD_KEYFILE_NAME
    try:
        save_key(key)
    finally:
        KEYFILE_NAME = keep


def _num(v) -> float | None:
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _items(data: dict) -> list[dict]:
    body = (data.get("response") or {}).get("body") or data.get("body") or {}
    items = body.get("items") or []
    if isinstance(items, dict):  # XML→JSON 변환형: {"item": [...]} 또는 {"item": {...}}
        items = items.get("item", [])
    if isinstance(items, dict):
        items = [items]
    return items


def _award(kind: str, it: dict) -> Award:
    g = lambda *ks: next((str(it[k]) for k in ks if it.get(k) not in (None, "")), "")
    amt = _num(g("sucsfbidAmt", "scsbidAmt"))
    rate = _num(g("sucsfbidRate", "scsbidRate"))
    return Award(kind, g("bidNtceNo"), g("bidNtceOrd"), g("bidNtceNm"), g("dminsttNm", "ntceInsttNm"),
                 g("bidwinnrNm", "sucsfbidCorpNm"), int(amt) if amt is not None else None, rate,
                 g("rlOpengDt", "fnlSucsfDate", "opengDt"),
                 (lambda v: int(v) if v is not None else None)(_num(g("prtcptCnum"))))


def _key_forms(key: str) -> list[str]:
    """공공데이터포털 키는 '인코딩 키'(%가 들어 있음)와 '디코딩 키'가 있다. 둘 다 시도할 수 있게 두 모양을 만든다."""
    key = key.strip()
    if "%" in key:
        return [key, urllib.parse.quote(urllib.parse.unquote(key), safe="")]
    return [urllib.parse.quote(key, safe=""), key]


def _svc_name(base: str) -> str:
    return "입찰공고정보서비스" if "BidPublic" in base else "낙찰정보서비스" if "Scsbid" in base else "조달청 서비스"


def _friendly(code: int, body: str, base: str) -> str:
    """조달청 오류 응답을 짧은 한글로."""
    svc = _svc_name(base)
    if "NO_OPENAPI" in body:
        return f"{svc}: 이 주소의 API 가 없습니다 (조달청 개편). 공공데이터포털에서 새 '{svc}' 활용신청을 확인하세요."
    if "LIMITED_NUMBER" in body or "EXCEEDS" in body:
        return f"{svc}: 오늘 조회 한도를 넘었습니다. 내일 다시 하세요."
    if "SERVICE_KEY" in body or "UNREGISTERED" in body:
        return f"{svc}: 서비스키가 등록되지 않았습니다. 설정의 키와 활용신청을 확인하세요."
    m = re.search(r'"errMsg"\s*:\s*"([^"]+)"|<errMsg>([^<]+)', body)
    return f"{svc} 오류 {code}" + (": " + (m.group(1) or m.group(2)) if m else "")


def _call(base: str, op: str, params: dict, key: str) -> dict:
    q = urllib.parse.urlencode(params)
    last = None
    for k in dict.fromkeys(_key_forms(key)):
        url = f"{base}/{op}?serviceKey={k}&{q}"
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            body = e.read()[:300].decode("utf-8", "replace")
            if e.code in (401, 403):
                last = KonepsError(
                    f"조달청 API 응답 {e.code}: 서비스키가 '{_svc_name(base)}'에 승인되지 않았습니다. "
                    f"공공데이터포털 → 마이페이지 → 개발계정에서 '조달청_나라장터 {_svc_name(base)}'이 '승인'인지 확인하세요. "
                    "승인 직후에는 1~2시간 뒤부터 됩니다. (2026-11 개편 뒤 새 API 는 다시 활용신청해야 할 수 있습니다)"
                    + (f" [{body.strip()[:80]}]" if body.strip() else ""))
                last.status = e.code
                continue  # 다른 모양의 키로 한 번 더
            err = KonepsError(_friendly(e.code, body, base))
            err.status = e.code
            if "NO_OPENAPI" in body:  # 없어진 주소·기능 → 다음 주소로
                last = err
                break
            raise err from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise KonepsError(f"조달청 API 에 연결하지 못했습니다: {e}") from e
        if raw.lstrip().startswith("<"):
            m = re.search(r"<returnAuthMsg>([^<]+)|<errMsg>([^<]+)", raw)
            msg = (m.group(1) or m.group(2)) if m else raw[:120]
            if "SERVICE_KEY_IS_NOT_REGISTERED" in msg or "SERVICE ACCESS DENIED" in msg.upper():
                last = KonepsError(f"서비스키가 '{_svc_name(base)}'에 등록되지 않았습니다 ({msg}). 공공데이터포털에서 이 API 활용신청·승인을 확인하세요.")
                continue
            err = KonepsError("조달청 API 오류: " + msg)
            mc = re.search(r"<(?:returnReasonCode|resultCode)>\s*(\d+)", raw)
            err.code = mc.group(1) if mc else ""
            raise err
        data = json.loads(raw)
        head = (data.get("response") or {}).get("header") or {}
        if head.get("resultCode") == "03":  # 데이터 없음
            return {"response": {"header": head, "body": {"items": [], "totalCount": 0}}}
        if head.get("resultCode") not in (None, "00", "0"):
            err = KonepsError(f"조달청 API 오류 {head.get('resultCode')}: {head.get('resultMsg')}")
            err.code = str(head.get("resultCode"))
            raise err
        return data
    raise last


def find_award(bid_no: str, key: str | None = None) -> list[Award]:
    """공고번호(예: 20241234567, '-00' 차수 포함 가능)로 낙찰 결과 조회."""
    key = key or load_award_key()
    if not key:
        raise KonepsError("낙찰정보서비스 키가 없습니다. 설정에서 넣어 주세요.")
    no = re.sub(r"\s", "", bid_no)
    no, _, _ord = no.partition("-")
    last_err, answered = None, False
    for base in BASES:
        out = []
        for kind, op in OPS:
            try:
                data = _call(base, op + _SFX.get(base, ""), {"numOfRows": 20, "pageNo": 1, "type": "json", "inqryDiv": 4, "bidNtceNo": no}, key)
            except KonepsError as e:
                last_err = e
                continue
            answered = True
            out += [_award(kind, it) for it in _items(data)]
        if out:
            return out
        if answered:  # 주소는 맞는데 아직 낙찰 결과가 없음 (개찰 전)
            return []
    if last_err:
        raise last_err
    return []


# ---------- 입찰공고 찾기 (조달청_나라장터 입찰공고정보서비스) ----------
# 2026-11 개편(v1.3): 주소·기능 이름 끝에 02, 조회기간 한 번에 최대 7일 → 7일씩 나눠 묻는다.
# 개편 전 주소도 차례로 시도한다 (키가 어느 쪽에 신청돼 있는지 모르므로).
BID_APIS = [
    ("https://apis.data.go.kr/1230000/ad/BidPublicInfoService02", "02"),
    ("https://apis.data.go.kr/1230000/ad/BidPublicInfoService", ""),
]
BID_OPS = {"cnstwk": ("공사", "getBidPblancListInfoCnstwkPPSSrch"), "servc": ("용역", "getBidPblancListInfoServcPPSSrch")}
AWARD_SEARCH_OPS = {"cnstwk": "getScsbidListSttusCnstwkPPSSrch", "servc": "getScsbidListSttusServcPPSSrch"}
WINDOW_DAYS = 6       # 2026-11-10 개편: 최대 7일 (7일이면 07 입력범위값 초과) → 6일씩. 그래도 07 이면 스스로 반씩 줄임
MAX_PAGES = 5          # 7일 한 구간에 100건씩 최대 5쪽 (산림 공고는 보통 훨씬 적다)
SPAN = {"limit": None}  # 조달청이 받는 조회 구간 길이 (프로그램이 켜져 있는 동안 기억)
_CACHE: dict = {}      # 같은 조건을 10분 안에 다시 찾으면 다시 묻지 않는다 (하루 호출 수 제한)


def _windows(days: int, now=None):
    from datetime import datetime, timedelta
    end = now or datetime.now()
    start = end - timedelta(days=days)
    out = []
    while end > start:
        b = max(start, end - timedelta(days=WINDOW_DAYS) + timedelta(minutes=1))
        out.append((b.strftime("%Y%m%d%H%M"), end.strftime("%Y%m%d%H%M")))
        end = b - timedelta(minutes=1)
    return out


def _paged(base: str, op: str, params: dict, key: str, rows_per: int = 100, max_pages: int | None = None) -> list[dict]:
    rows = []
    for page in range(1, (max_pages or MAX_PAGES) + 1):
        data = _call(base, op, {**params, "numOfRows": rows_per, "pageNo": page, "type": "json"}, key)
        items = _items(data)
        rows += items
        body = (data.get("response") or {}).get("body") or {}
        total = int(_num(body.get("totalCount")) or 0)
        if len(items) < rows_per or (total and page * rows_per >= total):
            break
    return rows


# ---------- 참가 가능 지역 · 업종(면허) 제한: 조달청 목록 검색이 시·군 이름을 못 받으므로 PC 에서 거른다 ----------
SIDO_WORDS = ("특별자치도", "특별자치시", "특별시", "광역시", "도")


def _region_stem(region: str) -> str:
    """'강원특별자치도 철원군' → '철원', '철원군' → '철원', '강원' → '강원'."""
    t = [w for w in region.replace(",", " ").split() if w]
    if not t:
        return ""
    w = t[-1]
    for suf in ("특별자치도", "특별자치시", "특별시", "광역시", "군", "시", "구", "도"):
        if len(w) > len(suf) + 1 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def _raw_text(it: dict, *parts: str) -> str:
    """이름(…Nm)·목록 항목만 모은다. Y/N 같은 표시값은 뺀다."""
    return " ".join(str(v) for k, v in it.items()
                    if v and str(v).strip() not in ("Y", "N") and any(p.lower() in k.lower() for p in parts)
                    and (k.endswith(("Nm", "List")) or not k.endswith(("Yn", "Cd", "No", "Sno")))).strip()


def _detail(base: str, op: str, it: dict, key: str) -> list[dict]:
    p = {"inqryDiv": 2, "bidNtceNo": it.get("bidNtceNo"), "bidNtceOrd": it.get("bidNtceOrd") or "000"}
    return _paged(base, op, p, key, rows_per=100, max_pages=1)


def _region_names(base: str, sfx: str, it: dict, key: str, budget: list, errs: list) -> str:
    """공고의 참가 가능 지역 이름들 (목록 응답에 있으면 그것, 없으면 공고별로 물어봄)."""
    txt = _raw_text(it, "rgn")
    if txt or budget[0] <= 0:
        return txt
    budget[0] -= 1
    try:
        rows = _detail(base, "getBidPblancListInfoPrtcptPsblRgn" + sfx, it, key)
    except KonepsError as e:
        errs.append(str(e))
        return ""
    return " ".join(_raw_text(r, "rgn") for r in rows).strip() or "제한 없음"


KNOWN_INDUSTRY = {"1475": "산림사업법인(숲가꾸기 및 병해충방제)"}


def _norm(t: str) -> str:
    return re.sub(r"[\s()（）·]", "", t)


def _industry_ok(base: str, sfx: str, it: dict, ind: str, key: str, budget: list) -> bool:
    names = [ind] + ([KNOWN_INDUSTRY[ind], "숲가꾸기및병해충방제"] if ind in KNOWN_INDUSTRY else [])

    def match(t: str) -> bool:
        t = _norm(t)
        return any(_norm(n) in t for n in names)
    if match(_raw_text(it, "indstryty", "lcns")):
        return True
    if budget[0] <= 0:
        return False
    budget[0] -= 1
    try:
        rows = _detail(base, "getBidPblancListInfoLicenseLimit" + sfx, it, key)
    except KonepsError:
        return False
    return any(match(_raw_text(r, "lcns", "indstryty")) for r in rows)


def _save_sample(op: str, it: dict) -> None:
    """조달청 응답 모양을 나중에 확인할 수 있게 한 건만 남긴다 (키는 들어 있지 않음)."""
    try:
        import json
        d = os.path.join(os.path.expanduser("~"), ".boundary_mark")
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, "koneps_sample.json")
        cur = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
        cur[op] = it
        json.dump(cur, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass


def _notice(kind: str, it: dict) -> dict:
    g = lambda *ks: next((str(it[k]).strip() for k in ks if it.get(k) not in (None, "")), "")
    n = lambda *ks: (lambda v: int(v) if v is not None else None)(_num(g(*ks)))
    return {"kind": kind, "bid_no": g("bidNtceNo"), "bid_ord": g("bidNtceOrd") or "000", "name": g("bidNtceNm"),
            "org": g("ntceInsttNm"), "demand": g("dminsttNm"), "posted": g("bidNtceDt"), "close": g("bidClseDt"),
            "open": g("opengDt"), "presmpt": n("presmptPrce"), "budget": n("asignBdgtAmt", "bdgtAmt"),
            "method": g("cntrctCnclsMthdNm"), "award_method": g("sucsfbidMthdNm"), "notice_kind": g("ntceKindNm"),
            "url": g("bidNtceDtlUrl", "bidNtceUrl"), "award": None}


def search_bids(keyword: str, days: int = 30, kinds=("cnstwk", "servc"), org: str = "", region: str = "",
                key: str | None = None, with_awards: bool = True, now=None, industry: str = "",
                award_key: str | None = None) -> dict:
    """공고명에 keyword 가 들어간 공사·용역 입찰공고 (최근 days 일). 낙찰 결과가 있으면 붙인다."""
    akey = award_key or key or load_award_key()
    key = key or load_key() or akey
    if not key:
        raise KonepsError("입찰공고정보서비스 키가 없습니다. 설정에서 넣어 주세요.")
    days = max(1, min(int(days), 92))
    ck = (keyword, days, tuple(kinds), org, region, industry, with_awards, key[-6:])
    hit = _CACHE.get(ck)
    import time
    if hit and time.time() - hit[0] < 600 and now is None:
        return hit[1]
    wins = _windows(days, now)
    notes, errs, used = {}, [], None
    ind = industry.strip()
    stem = _region_stem(region)
    steps = []
    region_relaxed = False

    region_org = (region.replace(",", " ").split() or [""])[-1]

    def fetch(base, sfx, k, with_ind, org_name=None):
        from datetime import timedelta
        got = {}
        kind, op = BID_OPS[k]
        oname = org_name if org_name is not None else org

        def ask(bgn, end):
            p = {"inqryDiv": 1, "inqryBgnDt": bgn, "inqryEndDt": end, "bidNtceNm": keyword or None,
                 "ntceInsttNm": oname or None}
            if with_ind and ind:  # 업종(종목): 숫자면 업종코드, 글자면 업종명
                p["indstrytyCd" if ind.isdigit() else "indstrytyNm"] = ind
            return _paged(base, op + sfx, {a: b for a, b in p.items() if b is not None}, key)

        def chunks(bgn, end, span):
            from datetime import datetime
            b, e = datetime.strptime(bgn, "%Y%m%d%H%M"), datetime.strptime(end, "%Y%m%d%H%M")
            out = []
            while e > b:
                c = max(b, e - span + timedelta(minutes=1))
                out.append((c.strftime("%Y%m%d%H%M"), e.strftime("%Y%m%d%H%M")))
                e = c - timedelta(minutes=1)
            return out

        def one(w):
            """조달청이 '입력범위값 초과(07)'를 주면 그 구간을 반으로 나눠 다시 묻고, 되는 길이를 기억한다."""
            from datetime import datetime
            bgn, end = w
            b, e = datetime.strptime(bgn, "%Y%m%d%H%M"), datetime.strptime(end, "%Y%m%d%H%M")
            span = e - b + timedelta(minutes=1)
            if SPAN["limit"] and span > SPAN["limit"]:
                return [x for c in chunks(bgn, end, SPAN["limit"]) for x in one(c)]
            try:
                return ask(bgn, end)
            except KonepsError as err:
                if not _too_long(err) or span <= timedelta(hours=12):
                    raise
            half = span / 2
            SPAN["limit"] = min(SPAN["limit"] or half, half)
            steps.append(f"조달청이 {span.total_seconds() / 86400:.1f}일 구간을 안 받아 {half.total_seconds() / 86400:.1f}일씩 나눠 물었습니다")
            return [x for c in chunks(bgn, end, half) for x in one(c)]

        results = [one(w) for w in wins]  # 앞 구간에서 배운 길이를 뒤 구간에 쓰도록 차례로 묻는다
        for items in results:
            if items:
                _save_sample(op + sfx, items[0])
            for it in items:
                nt = _notice(kind, it)
                nt["_raw"] = it
                cur = got.get(nt["bid_no"])
                if not cur or nt["bid_ord"] > cur["bid_ord"]:  # 정정공고는 최신 차수만
                    got[nt["bid_no"]] = nt
        return got

    for base, sfx in BID_APIS:
        try:
            notes, steps, budget, derr, relaxed = {}, [], [150], [], {}
            for k in kinds:
                kname = BID_OPS[k][0]
                got = fetch(base, sfx, k, True)
                ind_local = False
                if ind:
                    steps.append(f"{kname}: 업종 {ind} 로 {len(got)}건")
                    if not got:  # 공사 검색은 업종 조건이 안 먹는 경우가 있어, 업종 없이 받아서 PC 에서 거른다
                        if keyword or org:
                            got = fetch(base, sfx, k, False)
                            steps.append(f"{kname}: 업종 빼고 {len(got)}건 받음")
                        elif region_org:  # 전국을 다 받으면 너무 오래 걸리므로 지역 이름을 공고기관으로 좁힌다
                            got = fetch(base, sfx, k, False, org_name=region_org)
                            steps.append(f"{kname}: 업종 빼고 공고기관 '{region_org}' 로 {len(got)}건 받음")
                        else:
                            steps.append(f"{kname}: 업종코드로는 안 나와서 지역·공고명·기관 중 하나를 넣어야 찾을 수 있습니다")
                        ind_local = True
                if stem:
                    for v in got.values():  # 먼저 묻지 않고 알 수 있는 것: 공고·수요기관 이름, 목록의 지역 항목
                        v["region"] = _raw_text(v["_raw"], "rgn")
                        v["_rhit"] = stem in (v["org"] + v["demand"]) or stem in v["region"]
                    rest = [v for v in got.values() if not v["_rhit"]]
                    if len(rest) <= 20:  # 남은 것이 적을 때만 공고마다 참가 지역을 물어본다 (하루 호출 수 제한)
                        for v in rest:
                            if not v["region"]:
                                v["region"] = _region_names(base, sfx, v["_raw"], key, budget, derr)
                                v["_rhit"] = stem in v["region"]
                    hit = {kk: v for kk, v in got.items() if v["_rhit"]}
                    steps.append(f"{kname}: 지역 '{stem}' {len(got)}건 → {len(hit)}건")
                    if not hit and not ind_local:
                        relaxed.update(got)  # 지역이 아무 데도 안 맞으면 마지막에 보여 줄 후보
                    if hit or not ind_local:
                        got = hit
                if ind_local:
                    before = len(got)
                    if before > budget[0] + 50:
                        steps.append(f"{kname}: {before}건은 너무 많아 업종 확인을 못 했습니다. 지역이나 공고명을 넣어 좁혀 주세요.")
                        got = {}
                    else:
                        got = {kk: v for kk, v in got.items() if _industry_ok(base, sfx, v["_raw"], ind, key, budget)}
                        steps.append(f"{kname}: 업종 {ind} 확인 {before}건 → {len(got)}건")
                notes.update(got)
            if derr:
                steps.append(f"참가 지역 조회 실패 {len(derr)}건: {derr[0][:80]}")
            if budget[0] <= 0:
                steps.append("확인할 공고가 많아 150건까지만 자세히 봤습니다. 공고명이나 기관을 넣어 좁혀 주세요.")
            used = base
            if not sfx:
                steps.append("새 주소(02) 키가 승인되지 않아 개편 전 옛 주소로 찾았습니다. 옛 주소는 11월 개편 무렵 자료에서 멈춰 최근 공고가 안 나올 수 있습니다. "
                             "공공데이터포털에서 새 '조달청_나라장터 입찰공고정보서비스' 승인을 확인하세요.")
            break
        except KonepsError as e:
            errs.append(str(e))
            notes = {}
            steps = []
            if not ("승인" in str(e) or "등록되지" in str(e) or "404" in str(e) or getattr(e, "status", 0) == 404
                    or getattr(e, "code", "") in ("20", "30", "31")):
                raise  # 키 문제가 아니면 옛 주소로 넘어가지 않는다 (옛 주소는 11월 개편 무렵 자료에서 멈춰 있음)
    if used is None:
        auth = [e for e in errs if "승인" in e or "등록되지" in e]
        if auth and with_awards:
            # 입찰공고정보서비스는 미승인이어도 낙찰정보서비스가 되면 낙찰 결과만이라도 보여 준다
            try:
                awards = _search_awards(keyword, wins, kinds, akey, org)
            except KonepsError as e2:
                raise KonepsError(auth[0] + " / 낙찰정보서비스도 실패: " + str(e2))
            rows = {}
            for a in awards:
                if not a.bid_no:
                    continue
                rows[a.bid_no] = {"kind": a.kind, "bid_no": a.bid_no, "bid_ord": a.bid_ord or "000", "name": a.name,
                                  "org": a.org, "demand": a.org, "posted": "", "close": a.date, "open": a.date,
                                  "presmpt": None, "budget": None, "method": "", "award_method": "", "notice_kind": "",
                                  "url": "", "award": a.to_dict()}
            res = {"bids": sorted(rows.values(), key=lambda r: r["close"], reverse=True), "base": "낙찰정보서비스만",
                   "windows": len(wins), "award_error": None,
                   "notice_error": "입찰공고정보서비스가 승인되지 않아 낙찰 결과만 보여 줍니다 (마감 전 공고는 안 나옴). "
                                   "공공데이터포털에서 '조달청_나라장터 입찰공고정보서비스'도 활용신청하세요."}
            _CACHE[ck] = (time.time(), res)
            return res
        raise KonepsError((auth or errs or ["입찰공고를 찾지 못했습니다."])[0])
    award_err = None
    if with_awards and notes:
        try:
            for a in _search_awards(keyword, wins, kinds, akey):
                if a.bid_no in notes:
                    notes[a.bid_no]["award"] = a.to_dict()
        except KonepsError as e:  # 낙찰정보 서비스는 따로 활용신청해야 한다
            award_err = str(e)
    for v in notes.values():
        v.pop("_raw", None); v.pop("_rhit", None)
    rows = sorted(notes.values(), key=lambda r: r["posted"], reverse=True)
    res = {"bids": rows, "base": used, "windows": len(wins), "award_error": award_err, "steps": steps,
           "region_relaxed": region_relaxed}
    _CACHE[ck] = (time.time(), res)
    return res


def _search_awards(keyword: str, wins, kinds, key: str, org: str = "") -> list[Award]:
    out, last = [], None
    for base in BASES:
        try:
            for k in kinds:
                for bgn, end in wins:
                    p = {"inqryDiv": 1, "inqryBgnDt": bgn, "inqryEndDt": end}
                    if keyword:
                        p["bidNtceNm"] = keyword
                    if org:
                        p["dminsttNm"] = org
                    out += [_award(BID_OPS[k][0], it) for it in _paged(base, AWARD_SEARCH_OPS[k] + _SFX.get(base, ""), p, key)]
            return out
        except KonepsError as e:
            last, out = e, []
    if last:
        raise last
    return out
