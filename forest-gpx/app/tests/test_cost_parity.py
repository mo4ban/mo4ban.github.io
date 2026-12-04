"""화면(web/app.js)의 낙찰 적용 계산이 서버(cost.applied_amounts)와 원 단위까지 같은지 node 로 확인."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from boundary_mark.cost import analyze, award_ratio
from tests.test_cost_award import galmal

APP = Path(__file__).resolve().parents[1] / "web" / "app.js"


def _js(book, amount, rate=None):
    src = APP.read_text(encoding="utf-8")
    code = src[src.index("  const COST_FIXED"):src.index("  function calc() {")]
    data = {"book": {"cost": [l.__dict__ for l in book.cost], "vat": book.vat, "contract": book.contract},
            "amount": amount, "rate": rate}
    script = ("const D=" + json.dumps(data, ensure_ascii=False) + ";const state={design:{book:D.book},award:{amount:D.amount}};\n"
              + code + "\nconst KINDS=['material','labor','expense','overhead','profit'];"
              "const items=D.book.cost.filter(l=>KINDS.includes(l.kind));"
              "const r=D.amount?D.amount/D.book.contract:(D.rate||1);console.log(JSON.stringify(appliedAmounts(items,r)));")
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
@pytest.mark.parametrize("amount", [None, 90_811_000, 87_654_000, 99_000_000])
def test_js_matches_python(amount):
    book = galmal()
    ratio = award_ratio(book, amount)[0]
    res = analyze(book, ratio, {}, amount)
    js = _js(book, amount)
    assert js["amts"] == [r["applied"] for r in res["rows"]]
    assert js["vat"] == res["vat_applied"]


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_js_matches_python_rate_only():
    book = galmal()
    res = analyze(book, 0.8992, {})
    js = _js(book, None, 0.8992)
    assert js["amts"] == [r["applied"] for r in res["rows"]]
    assert js["vat"] == res["vat_applied"]
    assert js["warn"] == res["warning"] == ""


@pytest.mark.skipif(not shutil.which("node"), reason="node 없음")
def test_js_matches_python_with_env_and_guarantee_fee():
    import math
    from boundary_mark.designbook import CostLine as C
    book = galmal()
    base = 7_986_016 + 48_411_768 + 290_994
    i = next(n for n, l in enumerate(book.cost) if l.label == "기타경비") + 1
    book.cost[i:i] = [C("환경보전비", math.floor(base * 0.005), "expense"),
                      C("건설기계대여금지급보증서", math.floor(base * 0.0017), "expense")]
    ratio = award_ratio(book, 90_811_000)[0]
    res = analyze(book, ratio, {}, 90_811_000)
    js = _js(book, 90_811_000)
    assert js["amts"] == [r["applied"] for r in res["rows"]]
