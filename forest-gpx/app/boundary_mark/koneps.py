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

BASES = ["https://apis.data.go.kr/1230000/as/ScsbidInfoService", "https://apis.data.go.kr/1230000/ScsbidInfoService"]
OPS = [("공사", "getScsbidListSttusCnstwk"), ("용역", "getScsbidListSttusServc"), ("물품", "getScsbidListSttusThng")]
KEYFILE_NAME = "koneps.key"


class KonepsError(RuntimeError):
    pass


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
                 g("rlOpengDt", "fnlSucsfDate", "opengDt"))


def _call(base: str, op: str, params: dict, key: str) -> dict:
    # 공공데이터포털 키는 '인코딩된 키'(%가 들어 있음)와 '디코딩된 키'가 있다. 인코딩된 키는 그대로 붙인다.
    q = urllib.parse.urlencode(params)
    k = key if "%" in key else urllib.parse.quote(key, safe="")
    url = f"{base}/{op}?serviceKey={k}&{q}"
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise KonepsError(f"조달청 API 응답 {e.code}") from e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise KonepsError(f"조달청 API 에 연결하지 못했습니다: {e}") from e
    if raw.lstrip().startswith("<"):
        m = re.search(r"<returnAuthMsg>([^<]+)|<errMsg>([^<]+)", raw)
        raise KonepsError("조달청 API 오류: " + ((m.group(1) or m.group(2)) if m else raw[:120]))
    data = json.loads(raw)
    head = (data.get("response") or {}).get("header") or {}
    if head.get("resultCode") not in (None, "00", "0"):
        raise KonepsError(f"조달청 API 오류 {head.get('resultCode')}: {head.get('resultMsg')}")
    return data


def find_award(bid_no: str, key: str | None = None) -> list[Award]:
    """공고번호(예: 20241234567, '-00' 차수 포함 가능)로 낙찰 결과 조회."""
    key = key or load_key()
    if not key:
        raise KonepsError("공공데이터포털 서비스키가 없습니다. 설정에서 넣어 주세요.")
    no = re.sub(r"\s", "", bid_no)
    no, _, _ord = no.partition("-")
    last_err = None
    for base in BASES:
        out = []
        for kind, op in OPS:
            try:
                data = _call(base, op, {"numOfRows": 20, "pageNo": 1, "type": "json", "inqryDiv": 4, "bidNtceNo": no}, key)
            except KonepsError as e:
                last_err = e
                continue
            out += [_award(kind, it) for it in _items(data)]
        if out:
            return out
    if last_err:
        raise last_err
    return []
