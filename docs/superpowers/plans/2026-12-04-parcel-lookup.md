# 필지정보통합조회 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 통합프로그램에 '필지정보통합조회' 메뉴 추가 — 지도 클릭/주소 검색(여러 필지)으로 필지 상세 팝업.

**Architecture:** 서버 `boundary_mark/parcelinfo.py` 가 브이월드(data·search·address·NED)를 불러 한 필지 정보로 합친다
(fetch 함수 주입으로 모형 테스트). 화면은 `web/parcels.js` (bids.js 와 같은 모듈 방식), 바탕지도는 app.js 의
`ensureMap` 에서 뺀 `FX.mapLayers()` 를 같이 쓴다.

**Tech Stack:** FastAPI, urllib, Leaflet(vendor), 바닐라 JS.

**Spec:** `docs/superpowers/specs/2026-12-04-parcel-lookup-design.md` · 목업 `forest-gpx/prototype/parcel-lookup-mockup.html`

## Global Constraints
- 키는 서버만 (~/.boundary_mark/vworld.key). 화면 코드에 키 없음.
- 면적: ha = ㎡/10,000 소수 4자리, 평 = round(㎡ × 0.3025).
- 지적 클릭 조회는 확대 15 이상.
- 답·화면 글은 한국말, 설명 글은 짧게.

## Review Focus
- 브이월드 일부 API 실패(NED 권한 없음 등): 그 줄만 '조회 실패', 나머지 표시 → `test_partial_failure`.
- 검색 결과 없음/여러 개: 없음 → 칸 '못 찾음', 여러 개 → 첫 번째 → `test_search_not_found`.
- 같은 필지 두 번 검색/클릭: 캐시, 선택 중복 없음 → `test_cache_hit`.
- 키 없음: 400 + "설정에서 브이월드 키" 안내 → `test_no_key`.
- 산(임야) 지번: PNU 11번째 자리 2 → '산' 표기 → `test_san_label`.

---

### Task 1: 서버 필지 조회 (`parcelinfo.py` + API)
**Files:** Create `boundary_mark/parcelinfo.py`, `tests/test_parcelinfo.py`; Modify `boundary_mark/server.py`.
**Produces:**
- `area_text(m2: float) -> dict` → `{"m2", "ha", "pyeong"}`
- `owner_kind(posesn: str, jimok: str) -> str` (국유림/국유지/공유림/사유림 …)
- `lookup_point(lon, lat, fetch=None) -> dict | None` / `lookup_pnu(pnu, lon, lat, fetch=None)` / `search(q, fetch=None) -> dict | None`
- 결과 dict: `{pnu, jibun, addr, zipcode, area:{m2,ha,pyeong,src}, jimok, owner:{kind,raw,agency}, forest:[...], geometry, raw:{api: json|error}}`
- `GET /api/parcel/at?lon&lat`, `GET /api/parcel/search?q`
- [ ] 모형 응답으로 위 Review Focus 테스트 + 면적·소유 테스트 작성 → 실패 확인 → 구현 → 통과 → 커밋

### Task 2: 화면 (`parcels.js`, 메뉴, 바탕지도 공유)
**Files:** Create `web/parcels.js`; Modify `web/app.js` (VIEWS, route, `FX.mapLayers`), `web/index.html` (nav, view, 홈 카드, script), `web/app.css`.
**Consumes:** Task 1 API.
- [ ] 목업대로: 왼쪽 검색 패널(칸·＋·찾기·찾음/못 찾음·선택 목록·합계), 지도 클릭/ Ctrl+클릭, 팝업(주소·우편번호·면적·지목·산림/산지·소유·PNU·원자료 보기)
- [ ] Playwright 로 API 모형(route) 붙여 검색 3건 + 클릭 확인, 화면 사진 → 커밋

### Task 3: 버전 1.4.0, 빌드, 링크
