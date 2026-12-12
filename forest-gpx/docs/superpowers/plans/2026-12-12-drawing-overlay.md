# 도면 겹쳐 보기 (근로자 앱) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 사무실 프로그램에서 DWG 도면을 사업별로 올리면, 허용한 근로자의 폰 지도(구글 위성) 위에 그 도면이 "그림 조각" 또는 "선·글자" 방식으로 겹쳐 보이게 한다.

**Architecture:** 도면은 경계추출에서 한 번만 열고 '사업에 저장' 때 원본 도면과 `.도면정보.json`(좌표계·경계 레이어)을 사업 자료(종류 '도면')로 저장한다. 현장관리 › 도면은 그 저장 도면을 골라 PC 프로그램(`app/forest_suite`)이 DXF 변환·레이어 목록을 만들고, 고른 방식대로 결과물(타일 zip 또는 GeoJSON)을 만들어 NAS 서버(`server/app`)에 올린다. 서버는 도면 정보·허용 근로자를 DB에 두고 결과물은 사업 폴더 `폰도면/` 에 파일 하나로 보관, 근로자 요청마다 허용·배정을 확인해 내준다. 근로자 앱(`gps-app`, osmdroid)은 허용 목록을 받아 '도면' 칩·목록·범례로 켜고 끈다.

**Tech Stack:** PC: Python 3.12, FastAPI, ezdxf drawing addon + matplotlib(Agg), pyproj, numpy, Pillow · 서버: FastAPI + 표준 라이브러리만 (zipfile, sqlite3) · 앱: Kotlin, osmdroid · 화면: 기존 `app/web` 순수 JS + Leaflet.

**Spec:** `forest-gpx/docs/superpowers/specs/2026-12-12-drawing-overlay-design.md` · 시안 `forest-gpx/prototype/drawing-overlay.html`

## Global Constraints

- 화면 글·오류 문구·주석은 한국말.
- 바탕 위성은 구글 XYZ `https://mt{s}.google.com/vt/lyrs=s&x={x}&y={y}&z={z}` (목록 이름 '구글 위성 (XYZ)').
- 깨지는 글꼴 → **굴림체** (`C:\Windows\Fonts\gulim.ttc` 의 GulimChe). 없으면 `layouts._korean_font()`.
- 보내는 방식 값: `"tiles"`(그림 조각, 기본) · `"vector"`(선·글자).
- 그림 조각 줌 14~19, 범위 = 보낸 레이어 범위 + 100 m. 타일 256 px 투명 PNG, 빈 타일은 넣지 않음.
- 크기 한도: 그림 조각 zip 200 MB, 선·글자 GeoJSON 10 MB. 넘으면 "레이어를 덜 고르세요" 안내하고 올리지 않음.
- 레이어 색 12개(이 순서): `#FFD60A #FF3B30 #0A84FF #30D158 #C6FF00 #FF9F0A #BF5AF2 #FF2D95 #64D2FF #FFFFFF #111111 #8E8E93` + 원래 색(`""`). 굵기 `thin|normal|bold` = z19 에서 1 / 2 / 3.5 px.
- 선·글자 단순화 0.3 m.
- 서버는 새 파이썬 패키지 없이 (이미 있는 FastAPI·표준 라이브러리만). 서버를 바꾸면 `server/app/config.py` VERSION 을 올리고 `산림사업_서버.zip` + `서버_교체_안내.txt`(회사 PC Claude 에 붙여 넣을 안내, 실행 명령 포함)를 함께 낸다.
- 도면은 경계추출 한 곳에서만 연다. 원본 도면은 경계추출 '사업에 저장' 때 사업 자료(종류 '도면')로만 저장하고, 근로자에게는 결과물(타일·GeoJSON)만 간다. 좌표계는 경계추출 판정값(`.도면정보.json` 의 epsg)을 그대로 쓴다.
- 지도 불러오기 규칙(메모 map-loading-pitfalls): PC 내부 서버의 새 느린 작업은 `_own_threads` 의 새 종류 `"drawing": 2` 로만, 기존 종류의 몫을 쓰지 않음.
- 비밀값·키는 저장소에 넣지 않음. 근로자 앱은 고정 출시 서명으로 빌드(이미 GitHub 비밀값 있음).
- 버전: PC 프로그램 1.12.0, 서버 0.5.0, 근로자 앱 versionName 0.3.0 / versionCode 9.

## Review Focus

1. **배정에서 빠진 근로자**가 도면 허용 목록에는 남아 있을 때 → 목록·타일·선글자 모두 403 (Task 4 테스트 `test_unassigned_worker_blocked`).
2. **좌표계 판정 보류**로 경계추출에서 저장된 도면(정보 JSON 의 epsg 가 null) → 현장관리에서 좌표계를 고르기 전에는 '저장' 거부 (Task 6 테스트 `test_publish_needs_epsg`).
3. **다시 올림(판 번호 바뀜)** 중 폰이 옛 판 타일을 요청 → 404 로 조용히 없음, 서버 오류 아님; 옛 파일은 새 파일 저장 뒤에 지움 (Task 4 `test_new_version_replaces_old`).
4. **SHX·큰글꼴·MTEXT 서식 코드**(`\P`, `{\fArial|b0;…}`, `%%d`) → 선·글자는 깨끗한 문자열, 그림 조각은 한글이 네모로 안 나옴 (Task 2 `test_fix_fonts_*`, Task 3 `test_mtext_plain`).
5. **아주 큰 도면**(청양 157 MB 작업지시도) → 화면이 멈추지 않고 진행 % 가 오르며, 한도를 넘으면 안내 후 멈춤 (Task 6 `test_publish_over_cap_stops`, Task 9 수동 확인).

---

## 파일 구조

| 파일 | 책임 |
|---|---|
| `app/forest_suite/server.py` (`biz_collect`) | 경계추출 '사업에 저장' 때 원본 도면 + `.도면정보.json` 함께 저장 |
| `app/forest_suite/drawing_overlay.py` (새) | 저장 도면 DXF 열기(sha256 변환 보관), 레이어 목록, 글꼴 바꾸기, 레이어 스타일 적용 |
| `app/forest_suite/drawing_tiles.py` (새) | 그림 조각(z19 블록 그리기 → 메르카토르로 옮기기 → 아래 줌 만들기 → zip) |
| `app/forest_suite/drawing_vector.py` (새) | 선·글자 GeoJSON 만들기 |
| `app/forest_suite/drawing_jobs.py` (새) | PC 내부 작업: 열기→미리보기→올리기(백그라운드, 진행 %) , 로컬 DXF 보관 |
| `app/forest_suite/forest_server.py` | NAS 도면 API 부르기 + 현장관리 허용 주소 추가 |
| `app/forest_suite/server.py` | `/api/drawing/...` 경로, `LIMIT_N["drawing"]=2` |
| `app/web/sitedraw.js` (새), `site.js`, `index.html`, `app.css` | 현장관리 › 도면 탭 |
| `server/app/db.py` | `drawings`, `drawing_access` 표 |
| `server/app/drawings.py` (새) | 관리자·근로자 도면 API, 파일 보관·내주기 |
| `server/app/main.py`, `config.py` | 라우터 등록, VERSION 0.5.0 |
| `gps-app/.../Api.kt`, `DrawLayers.kt` (새), `MapActivity.kt`, `activity_map.xml` | 도면 칩·목록·범례, 타일/선글자 그리기 |

---

### Task 0: 경계추출 '사업에 저장' 때 원본 도면·도면정보 함께 저장 (PC)

**Files:** Modify `app/forest_suite/server.py` (`biz_collect` boundary 갈래) · Test 새 `app/tests/test_biz_drawing.py`

**Interfaces:**
- Produces: 저장 목록에 `(원본 도면 경로, "도면")` 과 `(<원본이름>.도면정보.json, "도면")` 추가. JSON = `{"epsg": int|null, "crs_summary": str, "boundary_layers": [str], "source": 원본 파일 이름, "sha256": 원본 sha256}`. 원본이 `MAX_UPLOAD_MB`(300) 보다 크면 원본은 빼고 summary 에 `"drawing_skipped": "크기 초과"`.

- [ ] **Step 1: 테스트** — `test_biz_collect_includes_drawing`: 가짜 JOBS 항목(source 파일·out 폴더·report 의 좌표계·고른 레이어) → files 에 원본(`"도면"`)과 `.도면정보.json`(`"도면"`), JSON 의 epsg·boundary_layers·sha256 일치. `test_biz_collect_skips_huge_drawing`.
- [ ] **Step 2:** FAIL → **Step 3:** 구현 (판정 epsg 는 JOBS 의 점검 결과에서, 경계 레이어는 고른 레이어 목록) → **Step 4:** PASS
- [ ] **Step 5: 커밋** "경계추출 사업 저장: 원본 도면·도면정보 함께"

### Task 1: 저장 도면 열기·레이어 목록 (PC)

**Files:**
- Create: `app/forest_suite/drawing_overlay.py`
- Test: `app/tests/test_drawing_overlay.py`

**Interfaces:**
- Consumes: `convert_dwg.convert(dwg: Path, out_dir: Path) -> (Path, str)`, `crs.transformer(src, dst=4326)`, `layouts.frozen_everywhere`, Task 0 의 `.도면정보.json`
- Produces:
  - `@dataclass LayerRow: key: str; name: str; color: str  # 원래 색 '#RRGGBB'; count: int; on: bool`
  - `@dataclass Opened: doc: ezdxf.document.Drawing; dxf: Path; layers: list[LayerRow]; epsg: int | None; crs_summary: str; bounds_xy: tuple[float,float,float,float]`
  - `open_drawing(path: Path, info: dict, cache_dir: Path) -> Opened` — `info` = `.도면정보.json` 내용. DWG 면 변환하되 `cache_dir/{sha256}.dxf` 가 있으면 그대로 씀. epsg·crs_summary 는 info 에서. `info["boundary_layers"]` 는 켜짐.
  - `bounds_wgs84(op: Opened, epsg: int, keys: list[str], pad_m: float = 100) -> tuple[w, s, e, n]`
  - `DEFAULT_OFF = ("표제", "범례", "도곽", "지적", "TITLE", "FRAME", "BORDER", "DEFPOINTS")`

- [ ] **Step 1: 실패하는 테스트** — ezdxf 로 메모리에서 만든 DXF(EPSG:5186 철원 근처 좌표 `(200000, 560000)` 부근 LWPOLYLINE 2개 레이어 `경계`·`지적선`, TEXT 1개 레이어 `표제란`)를 tmp 에 저장:
  - `test_layers_counts_and_default_off`: `[(r.key, r.count, r.on) for r in op.layers]` 에 `("경계", 2, True)`, `("지적선", 1, False)`, `("표제란", 1, False)`.
  - `test_epsg_from_info_and_boundary_on`: info `{"epsg":5186,"boundary_layers":["지적선"]}` → `op.epsg == 5186`, `지적선` 켜짐(끔 낱말보다 우선).
  - `test_dxf_cache_reused`: 같은 sha256 두 번 → `convert` 한 번만 부름(monkeypatch).
  - `test_bounds_pad`: `bounds_wgs84(op, 5186, ["경계"], pad_m=100)` 이 경계보다 위경도로 약 0.0009° 이상 넓음.
- [ ] **Step 2:** `pytest app/tests/test_drawing_overlay.py -v` → FAIL (모듈 없음)
- [ ] **Step 3: 구현** — 레이어 색은 레이어 ACI → `ezdxf.colors.aci2rgb`; 객체 수는 모형 공간에서 레이어별 셈(블록 INSERT 는 1개). 끔 기준: 이름에 `DEFAULT_OFF` 낱말이 있거나 `frozen_everywhere` (단 경계 레이어는 늘 켜짐).
- [ ] **Step 4:** 같은 명령 → PASS
- [ ] **Step 5: 커밋** `git add app/forest_suite/drawing_overlay.py app/tests/test_drawing_overlay.py && git commit -m "도면 겹쳐 보기: 저장 도면 열기·레이어 목록"`

### Task 2: 글꼴 바꾸기·레이어 스타일 (PC)

**Files:** Modify `app/forest_suite/drawing_overlay.py` · Test `app/tests/test_drawing_overlay.py`

**Interfaces:**
- Produces:
  - `fix_fonts(doc) -> list[str]` — 바꾼 원래 글꼴 이름들(중복 없이, 정렬)
  - `@dataclass LayerStyle: key: str; name: str; color: str  # '' = 원래 색; width: str  # thin|normal|bold; on: bool`
  - `PALETTE: tuple[str, ...]` (Global Constraints 의 12색), `WIDTH_PX = {"thin": 1.0, "normal": 2.0, "bold": 3.5}`
  - `effective_color(style: LayerStyle, row: LayerRow) -> str`
  - `check_styles(styles: list[LayerStyle]) -> None` — 색이 PALETTE 나 '' 가 아니면, 굵기가 셋이 아니면, 이름이 0자·40자 초과면 `ValueError`(한국말)

- [ ] **Step 1: 테스트**
  - `test_fix_fonts_missing_shx`: 스타일 `whgtxt.shx` + bigfont `whgdtxt.shx` → 반환 `["whgtxt.shx"]`, 스타일 font 가 굴림체 파일, bigfont 없음.
  - `test_fix_fonts_keeps_available`: `arial.ttf`(있을 때) 는 그대로, 반환 `[]`.
  - `test_check_styles_rejects`: `color="#123456"` → ValueError, `width="huge"` → ValueError, `name="a"*41` → ValueError.
- [ ] **Step 2:** FAIL 확인
- [ ] **Step 3: 구현** — 판단: `ezdxf.fonts.fonts.font_manager.has_font(font)` 가 거짓이거나 bigfont 가 있으면 바꿈. 굴림체 없으면 `layouts._korean_font()`.
- [ ] **Step 4:** PASS
- [ ] **Step 5: 커밋** "도면 겹쳐 보기: 굴림체 바꾸기·레이어 스타일"

### Task 3: 선·글자 GeoJSON (PC)

**Files:** Create `app/forest_suite/drawing_vector.py` · Test `app/tests/test_drawing_vector.py`

**Interfaces:**
- Consumes: `Opened`, `LayerStyle`, `crs.transformer`
- Produces: `to_geojson(op: Opened, epsg: int, styles: list[LayerStyle], tol_m: float = 0.3) -> dict` — FeatureCollection, 좌표 WGS84 소수 7자리. feature `properties`: `{"layer": key, "kind": "line"|"area"|"text"}`, 글자는 `{"text": str, "h": 높이_m, "rot": 도}`. 켜진(on) 레이어만. `MAX_VECTOR_BYTES = 10 * 1024 * 1024`; `vector_bytes(fc) -> bytes` 가 한도 넘으면 `ValueError("선·글자 크기가 10MB 를 넘습니다. 레이어를 덜 고르세요")`.

- [ ] **Step 1: 테스트**
  - `test_line_and_hatch`: LWPOLYLINE(bulge 포함) → `line` 1개, 꼭짓점 수 ≥ 원래; HATCH → `area` 1개(테두리 닫힘).
  - `test_block_exploded`: INSERT 안의 LINE 2개 → `line` 2개, 위치는 INSERT 기준점·축척·회전 반영.
  - `test_mtext_plain`: MTEXT `"{\\fArial|b0;1구역}\\P4.2ha"` → text `"1구역\n4.2ha"`; TEXT `"30%%d"` → `"30°"`.
  - `test_off_layer_excluded` · `test_cap`: 아주 많은 선 → ValueError 문구 일치.
- [ ] **Step 2:** FAIL
- [ ] **Step 3: 구현** — `ezdxf.disassemble.recursive_decompose` 로 블록 풀기, `ezdxf.path.make_path` → `flattening(0.1)` 로 호·원·스플라인 펴기, 변환 뒤 shapely `simplify(tol_m 를 도로 환산)`. MTEXT 는 `plain_text()`.
- [ ] **Step 4:** PASS
- [ ] **Step 5: 커밋** "도면 겹쳐 보기: 선·글자 GeoJSON"

### Task 4: NAS 서버 — 도면 표·API·권한

**Files:**
- Modify: `server/app/db.py` (SCHEMA 에 표 추가), `server/app/main.py` (`app.include_router(drawings.router)`), `server/app/config.py` (`VERSION = "0.5.0"`)
- Create: `server/app/drawings.py`
- Test: `server/tests/test_drawings.py`

**Interfaces:**
- 표:
  ```sql
  CREATE TABLE IF NOT EXISTS drawings (
    id INTEGER PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
    name TEXT NOT NULL, mode TEXT NOT NULL DEFAULT 'tiles',      -- tiles | vector
    version INTEGER NOT NULL DEFAULT 0,                           -- 0 = 아직 결과물 없음
    layers TEXT NOT NULL DEFAULT '[]',                            -- [{key,name,color,width,on}]
    bounds TEXT NOT NULL DEFAULT '',                              -- [w,s,e,n]
    file TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER REFERENCES users(id), created_at REAL NOT NULL, updated_at REAL NOT NULL);
  CREATE TABLE IF NOT EXISTS drawing_access (
    drawing_id INTEGER NOT NULL REFERENCES drawings(id), worker_id INTEGER NOT NULL REFERENCES workers(id),
    PRIMARY KEY(drawing_id, worker_id));
  ```
- 관리자(`current_user`):
  - `GET /api/projects/{pid}/drawings` → `{"drawings":[{id,name,mode,version,layers,bounds,size,workers:[wid],updated_at}]}`
  - `POST /api/projects/{pid}/drawings` body `{name, mode, layers, bounds}` → `{"id"}`
  - `PATCH /api/drawings/{id}` body 일부 `{name?, layers?}` (이름·레이어 이름만이면 판 그대로)
  - `PUT /api/drawings/{id}/workers` body `{"worker_ids":[...]}` — 그 사업 배정자가 아니면 400
  - `PUT /api/drawings/{id}/content?mode=tiles|vector` raw body(`application/zip` 또는 `application/geo+json`) → 사업 폴더 `폰도면/{id}_v{n}.zip|geojson` 저장, version=n, 옛 파일 지움, `perms` 대기열에 등록 → `{"version": n}`
  - `DELETE /api/drawings/{id}` → 파일·허용 지움
- 근로자:
  - `GET /api/w/drawings?project_id=` (Bearer) → `{"drawings":[{id,name,mode,version,bounds,legend:[{name,color,width}]}]}` (켜진 레이어만, version>0 만)
  - `GET /api/w/drawings/{id}/t/{z}/{x}/{y}.png?k=&v=` (k = `_tile_key`) → PNG, 없으면 404, v 가 현재 판이 아니면 404
  - `GET /api/w/drawings/{id}/vector` (Bearer) → GeoJSON + `legend`
  - 허용 확인 함수 `allowed(d, drawing_id: int, worker_id: int) -> dict | None` = drawing_access 있음 **그리고** `gps._assigned` 기준 그 사업 배정 중 **그리고** 사업 안 지워짐.
- 크기 한도: tiles 200 MB, vector 10 MB → 413. zip 은 `zipfile.is_zipfile` + 이름이 모두 `^\d+/\d+/\d+\.png$` 아니면 400.

- [ ] **Step 1: 테스트** (`from test_gps import enroll, setup`)
  - `test_admin_create_and_worker_sees_only_allowed`: 근로자 2명 배정, 도면 허용 1명 → 허용된 사람 목록 1개, 다른 사람 0개.
  - `test_unassigned_worker_blocked`: 허용 뒤 배정 해제(`DELETE /api/assignments/{aid}`) → 목록 0개, 타일 403, vector 403.
  - `test_tile_served_and_key_required`: zip(`19/1/2.png`) 올림 → 올바른 k·v 로 200 + PNG, k 없으면 401, 없는 타일 404.
  - `test_new_version_replaces_old`: 두 번 올림 → version 2, 옛 파일 없음, `v=1` 요청 404.
  - `test_workers_must_be_assigned`: 배정 안 된 근로자 id → 400.
  - `test_bad_zip_rejected` · `test_vector_over_cap_413`.
- [ ] **Step 2:** `cd server && python -m pytest tests/test_drawings.py -v` → FAIL
- [ ] **Step 3: 구현** — 열린 zip 은 `functools.lru_cache(maxsize=16)` 로 경로→`ZipFile` 재사용(새 판이면 경로가 달라 자연히 새로 열림). 감사 기록은 `audit(...)` ("도면 올림/허용/지움").
- [ ] **Step 4:** `python -m pytest -q` 전체 PASS
- [ ] **Step 5: 커밋** "서버 0.5.0: 도면 겹쳐 보기 API·허용 근로자"

### Task 5: 그림 조각 만들기 (PC)

**Files:** Create `app/forest_suite/drawing_tiles.py` · Test `app/tests/test_drawing_tiles.py`

**Interfaces:**
- Consumes: `Opened`, `LayerStyle`, `effective_color`, `WIDTH_PX`, `fix_fonts`, `bounds_wgs84`
- Produces:
  - `tile_range(bounds: tuple[w,s,e,n], z: int) -> tuple[x0, y0, x1, y1]` (포함 범위)
  - `render_tiles(op: Opened, epsg: int, styles: list[LayerStyle], out_zip: Path, progress: Callable[[float], None] = lambda p: None, zmin: int = 14, zmax: int = 19) -> dict` → `{"tiles": n, "bytes": size}`; zip 안 이름 `"{z}/{x}/{y}.png"`
  - `MAX_TILES_BYTES = 200 * 1024 * 1024` 넘으면 `ValueError("그림 조각이 200MB 를 넘습니다. 레이어를 덜 고르세요")`

- [ ] **Step 1: 테스트**
  - `test_tile_range_known`: 철원 한 점 bounds, z=19 → 알려진 x,y (pyproj 로 계산한 값 고정).
  - `test_line_lands_in_right_tile`: EPSG:5186 수평선 1개(빨강 스타일) → z19 에서 선이 지나는 타일의 PNG 에 `#FF3B30` 화소가 있고, 선과 먼 타일은 zip 에 없음.
  - `test_pyramid`: z18 타일이 있고 z19 네 칸을 줄인 것(빨강 화소 있음).
  - `test_color_override`: 같은 선에 `#0A84FF` → 파랑 화소, 빨강 없음.
- [ ] **Step 2:** FAIL
- [ ] **Step 3: 구현 (정해 둔 알고리즘)**
  1. z19 타일 범위를 8×8 타일(2048 px) 블록으로 나눔.
  2. 블록마다 메르카토르 화소 33×33 격자 → 도면 좌표(pyproj) → 나머지 화소는 쌍선형 보간 (좌표계 회전·축척을 화소 단위로 맞춤).
  3. 그 도면 좌표 범위(bbox)에 걸치는 켜진 레이어 객체만 골라(객체 bbox 는 처음 한 번 `ezdxf.bbox` 로 계산해 둠) ezdxf `Frontend.draw_entities` + `MatplotlibBackend` 로 투명 바탕 2048 px 그림. 색·굵기는 `Frontend.push_property_override_function` 로 레이어 스타일 적용, 선 굵기는 `WIDTH_PX`.
  4. numpy 로 그 그림에서 블록 화소를 뽑아(2번 좌표) 256 px 타일로 자름 → 완전히 투명하면 버림.
  5. z18~14 는 아래 단계 네 칸을 붙여 반으로 줄임(Pillow `LANCZOS`).
  6. 그리는 동안 `progress(0~1)`.
- [ ] **Step 4:** PASS
- [ ] **Step 5: 커밋** "도면 겹쳐 보기: 그림 조각 만들기"

### Task 6: PC 작업 흐름·NAS 올리기

**Files:**
- Create: `app/forest_suite/drawing_jobs.py`
- Modify: `app/forest_suite/forest_server.py`, `app/forest_suite/server.py`
- Test: `app/tests/test_drawing_jobs.py`

**Interfaces:**
- Consumes: Task 1·2·3·5 함수, `forest_server._call`, `paths` 의 자료 폴더
- Produces (`drawing_jobs.py`):
  - `saved_drawings(pid: str) -> list[dict]` — 사업 자료 중 종류 '도면' 이면서 짝 `.도면정보.json` 이 있는 것 `[{fid, name, info_fid, epsg}]`
  - `open_job(pid: str, fid: int) -> dict` — 그 원본과 정보 JSON 을 `forest_server.download` 로 받아 `open_drawing` → `{"job", "source", "layers":[LayerRow...], "epsg", "crs_summary", "preview": GeoJSON(켜진 레이어, tol 1 m)}`
  - `preview(job: str, epsg: int) -> dict` (좌표계 바꿔 다시 미리보기)
  - `publish(job: str | None, req: dict) -> str` → 진행 번호(run_id). `req = {pid, drawing_id|None, name, mode, epsg, styles:[LayerStyle dict], worker_ids}`. 백그라운드 스레드: 만들기 → (새면 POST, 아니면 PATCH) → content PUT → workers PUT. `epsg` 없으면 `ValueError("좌표계를 먼저 고르세요")`.
  - `progress(run_id: str) -> {"state": "running|done|error", "pct": int, "msg": str}`
  - 서버 도면의 `layers` 옆에 `source` 필드 `{"fid", "sha256"}` 를 적어 둠. job 없이 drawing_id 만 주면 그 원본을 다시 받아(`DATA/도면변환/{sha256}.dxf` 있으면 그대로) 다시 그림; 원본이 사업 자료에서 지워졌으면 `ValueError("원본 도면이 사업 자료에 없습니다. 경계추출에서 다시 저장하세요")`.
- `forest_server.py`: `drawing_create(pid, body)`, `drawing_patch(id, body)`, `drawing_content(id, mode, data: bytes)`, `drawing_workers(id, ids)`, `drawing_delete(id)`, `drawings(pid)`; `_GPS_PATHS` 에 `projects/[^/]+/drawings` GET, `drawings/\d+` PATCH·DELETE, `drawings/\d+/workers` PUT 추가 (이름 바꾸기·허용은 화면에서 바로).
- `server.py`: `GET /api/drawing/saved?pid=`, `POST /api/drawing/open` JSON `{pid, fid}`, `POST /api/drawing/{job}/preview`, `POST /api/drawing/publish`(JSON), `GET /api/drawing/progress/{id}` — `@_own_threads("drawing")`, `LIMIT_N["drawing"] = 2`.

- [ ] **Step 1: 테스트** (NAS 는 `monkeypatch` 로 `forest_server._call` 가짜)
  - `test_publish_needs_epsg`: `epsg=None` → ValueError 문구.
  - `test_saved_drawings_pairs_info`: 사업 자료에 원본·정보 JSON·짝 없는 DXF → 짝 있는 것만.
  - `test_publish_tiles_calls_in_order`: 새 도면 → 부른 순서 `POST drawings` → `PUT content?mode=tiles` → `PUT workers`, 진행 `done`.
  - `test_rerender_source_missing`: 원본 fid 가 없음 → 진행 `error` + 문구.
  - `test_rename_only_no_rerender`: drawing_id + 이름만 바뀜 → `PATCH` 만, content 안 보냄.
  - `test_publish_over_cap_stops`: `MAX_TILES_BYTES` 를 작게 → 진행 `error` + 한도 문구, content 안 보냄.
  - `test_proxy_allows_drawing_paths`: `gps_allowed("PATCH","drawings/3")` 참, `gps_allowed("PUT","drawings/3/content")` 거짓(올리기는 publish 로만).
- [ ] **Step 2:** FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4:** `python -m pytest -q` (app) 전체 PASS
- [ ] **Step 5: 커밋** "도면 겹쳐 보기: PC 작업 흐름·NAS 올리기"

### Task 7: 현장관리 › 도면 화면 (PC)

**Files:** Create `app/web/sitedraw.js` · Modify `app/web/site.js` (TABS 에 `['drawings','도면']`, 탭 열면 `FXSiteDraw.render(el, ST)`), `app/web/index.html`(스크립트), `app/web/app.css`

**Interfaces:** Consumes Task 6 경로 + `/api/site/projects/{pid}/drawings` 등 · Produces `window.FXSiteDraw = { render(el, st) }`

- [ ] **Step 1: 시안대로 만들기** — 사업 목록(저장 도면 수, 없으면 '경계추출에서 도면 열기' 링크 `#/boundary`) / 폰 도면 목록(+ 저장된 도면에서 고르기 → 작은 목록 창, 진행 막대) / 미리보기 지도(구글 XYZ + 미리보기 GeoJSON, 좌표계 배지·바꾸기) / 보내는 방식 두 칸 / 레이어 목록(체크·이름 고치기·색 네모 → 12색+굵기+원래 색 팝업) / 글꼴 바꾼 알림 / 볼 근로자(이 사업 배정자) / 도면 지우기·저장. 이름·허용만 바꾸면 `/api/site/...` PATCH·PUT, 그 밖엔 publish.
- [ ] **Step 2: 브라우저 확인** — 개발 미리보기(`forest-suite`)에서 견본 `03. 작업지시도(2026년 가을철 큰나무공익조림).dwg` 를 경계추출로 열어 사업에 저장한 뒤: 레이어 목록·미리보기 위치·색 팝업·진행 %·저장 뒤 목록 갱신. 콘솔 오류 없음. 사진을 `prototype/` 시안과 비교.
- [ ] **Step 3: 커밋** "도면 겹쳐 보기: 현장관리 도면 화면"

### Task 8: 근로자 앱 — 도면 칩·목록·범례·그리기

**Files:**
- Create: `gps-app/app/src/main/java/kr/forestsuite/gps/DrawLayers.kt`
- Modify: `Api.kt`, `MapActivity.kt`, `res/layout/activity_map.xml`, `app/build.gradle.kts`(0.3.0 / 9)
- Test: `gps-app/app/src/test/java/kr/forestsuite/gps/DrawLayersTest.kt`

**Interfaces:**
- `Api.drawings(base, token, projectId): JSONObject` (`/api/w/drawings`), `Api.drawingVector(base, token, id): JSONObject`
- `DrawLayers.kt`:
  - `data class DrawInfo(val id: Int, val name: String, val mode: String, val version: Int, val legend: List<LegendItem>)`, `data class LegendItem(val name: String, val color: Int, val widthPx: Float)`
  - `fun parseDrawings(j: JSONObject): List<DrawInfo>`
  - `class DrawSource(server, key, info)` : `OnlineTileSourceBase("Draw${id}v${version}", 14, 19, 256, ".png", …)` → URL `/api/w/drawings/{id}/t/{z}/{x}/{y}.png?k={key}&v={version}` (원본 색 그대로, TileClean 안 씀)
  - `fun vectorOverlays(map, fc: JSONObject, legend): List<Overlay>` — line→Polyline, area→Polygon(채움 알파 0x22), text→기존 `label(..., plain=true)` 모양; 줌 16 미만이면 글자 숨김.
- 켜짐 상태: `Prefs` 에 `drawOn: Set<Int>` (사업별 아님, 도면 id). 403/없어진 도면 → 켜짐에서 빼고 그 소스 캐시 지움.

- [ ] **Step 1: 테스트** — `parseDrawings`: legend 색 `#FFD60A` → `0xFFFFD60A.toInt()`, 굵기 `bold` → 3.5f; 빈 목록. `DrawSource` URL 문자열 일치.
- [ ] **Step 2:** `./gradlew testDebugUnitTest` → FAIL
- [ ] **Step 3: 구현** — 칩 `mDraw`(허용 도면 없으면 숨김, 1개면 눌러 켬/끔, 여러 개면 BottomSheet 목록 + 범례, 칩 글 "도면 1/2"). 지도 여는 `loadZones` 뒤에 도면 목록 받기(네트워크 실패 시 마지막 목록 캐시 사용). 선·글자는 받은 GeoJSON 을 `filesDir/draw/{id}_v{version}.json` 에 보관해 신호 없을 때 그것으로 그림(판이 바뀌면 옛 파일 지움).
- [ ] **Step 4:** 단위 테스트 PASS + `lintDebug` 통과
- [ ] **Step 5: 커밋** "근로자 앱 0.3.0: 도면 겹쳐 보기"

### Task 9: 마무리 — 버전·서버 교체 파일·빌드·실제 확인

(경계추출 화면의 '사업에 저장' 안내 문구에 "원본 도면도 함께 저장 (현장관리 › 도면에서 씀)" 한 줄 추가 포함)

**Files:** `app/forest_suite/__init__.py`(1.12.0), `docs/현황.md`, 서버 zip·안내(저장소 밖 결과물)

- [ ] **Step 1:** 견본 4개로 실측 기록(위치 어긋남 m, 굴림체 바뀜, 처리 시간, 결과 크기) → `docs/현황.md` 에 1.12.0 항목. 청양 157 MB 는 화면 멈춤 없음·한도 안내 확인.
- [ ] **Step 2:** `산림사업_서버.zip` + `서버_교체_안내.txt` 만들기(기존 방식대로, 명령어 포함), 사용자에게 첨부.
- [ ] **Step 3:** 커밋·푸시 → PC 빌드(`산림사업 통합 윈도우 빌드`)·앱 빌드(`근로자 GPS 앱 빌드`) 성공 확인, Actions 링크와 APK 전달.
- [ ] **Step 4:** 서버 교체 뒤 실제 폰으로: 허용 1명만 보임, 허용 해제하면 사라짐, 그림 조각·선글자 둘 다 위성 위 위치 맞음 — 사용자와 함께 확인.
