"""빌드 서버에서 실제 나라장터 홈페이지로 검색해 본다 (참고용: 실패해도 빌드는 계속)."""
import json
import sys

sys.path.insert(0, ".")
from boundary_mark import g2b_site  # noqa: E402

op = g2b_site._opener()
from datetime import datetime, timedelta  # noqa: E402
now = datetime.now()
body = g2b_site._payload("", (now - timedelta(days=30)).strftime("%Y%m%d"), now.strftime("%Y%m%d"),
                         g2b_site.find_region("강원특별자치도 철원군"), "1475", 1)
try:
    raw = g2b_site._post(op, body)
except Exception as e:
    print("나라장터 요청 실패:", e)
    sys.exit(1)
print("응답 최상위 키:", list(raw)[:10] if isinstance(raw, dict) else type(raw))
rows = g2b_site._rows(raw)
print("건수:", len(rows))
if rows:
    print("첫 줄 원본:", json.dumps(rows[0], ensure_ascii=False)[:1500])
res = g2b_site.search("", 30, "강원특별자치도 철원군", "1475", opener=op)
for r in res["bids"][:15]:
    print(r["kind"], r["bid_no"], r["name"], "|", r["org"], "|", r["posted"], "|", r["close"], "|", r["presmpt"])
