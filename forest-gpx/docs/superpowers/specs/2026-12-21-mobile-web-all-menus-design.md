# 폰 웹 전체 메뉴 (조회만) — 설계

목업: `prototype/mobile-all-menus-mockup.html`·`.png`, 필지 화면은 `prototype/mobile-parcels-mockup.html`·`.png` (사용자 승인 2026-12-21 "목업대로 진행").

## 왜

사무실 PC 프로그램(산림사업 통합)의 메뉴를 현장에서 폰으로 **보기만** 하려고. 주소는 지금 폰 웹 그대로
`https://ytjun03.myds.me/m/` (NAS 산림사업 서버), 같은 로그인.

## 목표 / 안 하는 것

- 목표: 폰 아래 탭 **오늘 · 사업 · 필지 · 입찰 · 더보기**.
  - 사업: 목록(찾기·연도·진행 중/준공) → 상세(경계 지도 + 도면 겹쳐 보기, 발주처·기간·낙찰·필지, 파일 열기) → **사업분석**.
  - 사업분석: 그 사업의 '설계서' 파일을 서버가 읽어 원가·수익률(낙찰금액·투입률 바꿔 보기), 작업공정, 투입 장비, 필지·소유자, 대상지 사진.
  - 필지: 지번 찾기(쉼표 여러 개)·지도 눌러 고르기, 합계, 필지 정보(면적·소유·산림기능·산지구분·용도지역·임상), 지번 복사, 길 찾기(폰 지도 앱), 바탕(구글 위성 기본/일반/지형), 겹쳐 보기(지적도·산림기능·임상도·등고선·PC 에서 그린 것), 내 위치.
  - 입찰: 나라장터 공고·낙찰 찾기(지역·종류 거르기), 누르면 자세히 + 원문 링크.
  - 더보기: 지금 있는 현장 지도·근로자, 준공사진 링크, 경계추출 'PC 전용' 안내, 설정·로그아웃.
- 안 하는 것: 폰에서 저장·고치기·올리기·엑셀 만들기(전부 PC). 경계추출 기능. 준공사진 서버(5443) 손대기.
- 실패로 볼 것: 브이월드 키 등 비밀이 저장소·화면·주소줄에 드러남, 로그인 없이 자료가 보임, 지금 폰 웹(오늘·지도·근로자)이나 근로자 앱(GPS 기록)이 망가짐.

## 접근 (고른 것: A)

- **A. PC 패키지 `forest_suite` 를 서버에 같이 넣어 그대로 씀 (고름).** 필지·설계서·입찰 계산은 PC 와 같은 코드 하나. 서버 zip 을 만들 때 `app/forest_suite` 를 `server/app/forest_suite` 로 복사해 넣는다(저장소에는 복사본을 두지 않음).
- B. 서버용으로 필요한 부분만 다시 씀 — 같은 계산이 두 벌이 되어 버림.
- C. PC 가 켜져 있을 때 PC 를 거쳐 보기 — 사무실 PC 가 꺼지면 안 됨.

## 정한 것 (내 판단)

- **서버 라이브러리 추가**: shapely, pyproj, openpyxl, xlrd, pillow, pyshp, contourpy, numpy → 이미지 다시 만들어야 함. `nas_setup.py update` 가 NAS 의 `requirements.txt` 와 다르면 Dockerfile·requirements 를 올리고 `up -d --build`.
- **서버 쪽 forest_suite 폴더**: 서버가 `forest_suite` 를 부르기 전에 `FOREST_HOME=/data/state/suite`, `FOREST_CONF=/data/state/suite/conf`, `FOREST_NO_MIGRATE=1` 을 정한다(docker-compose 는 안 바꿈). 타일 캐시도 여기.
- **키·자료 옮기기**: `nas_setup.py data` (새 동작) 가 이 PC 의 `~/.산림사업 통합/` 에서 `vworld.key`, `koneps.key`, `koneps_award.key`(있으면), `presets.json`, `forestfn.sqlite`, `topo.sqlite` 를 NAS `state/suite/conf/` 로 그대로 올린다. 화면·로그에 키 내용을 찍지 않는다. 사용자는 로그인 창에 DSM 계정만 넣는다.
- **로그인**: 새 API 는 전부 `current_user`. 지도 타일은 `<img>` 라 머리글을 못 붙이므로 `/api/m/tilekey` 가 12시간짜리 무작위 타일 열쇠를 주고 타일 주소에 `k=` 로 붙인다(메모리 보관, 로그인 토큰은 주소에 안 씀).
- **구글 위성**: 폰이 구글 XYZ 를 바로 불러옴(서버 안 거침). 지적도·산림기능·임상도·등고선은 서버가 받아 와 캐시.
- **API 이름**: 새 것은 `/api/m/...` 아래 (`server/app/mweb.py` 라우터 하나 + `server/app/suite.py` 가 forest_suite 연결).
  - `GET /api/m/analysis/{pid}` 설계서 읽기 시작/상태(설계서 파일 id·수정 시각이 같으면 메모리 캐시 재사용, 한 번에 하나씩).
  - `POST /api/m/analysis/{pid}/analyze` {award_amount, use} → 원가·수익률. `GET …/extras`, `…/photos`, `…/photo/{name}`, `GET /api/m/presets`.
  - `GET /api/m/parcel/at|search`, `POST /api/m/parcel/detail|forest`, `GET /api/m/tiles/{cadastral|fgis/<kind>}/z/x/y?k=`, `GET /api/m/contour`.
  - `GET /api/m/bids`, `GET /api/m/regions`.
  - `GET|PUT /api/m/sketches` PC 통합조회에서 그린 것(GeoJSON) 보관. PC 통합조회에 '폰에서 보기로 올리기' 버튼.
- **폰 화면 파일**: `m.js` 는 공통(로그인·탭·api) 만 조금 고쳐 `window.FM` 로 내보내고, 새 화면은 `mbiz.js`(사업·사업분석), `mparcels.js`(필지), `mbids.js`(입찰). 탭은 오늘·사업·필지·입찰·더보기, 지도·근로자는 더보기 안으로.
- 파일 열기: PDF·사진·엑셀은 토큰으로 받아 blob 으로 열기/받기.
- 서버 VERSION 0.5.0 → 0.6.0, 새 `산림사업_서버.zip` + `서버_교체_안내.txt`.

## 단계 (각 단계 시험 통과 뒤 다음)

1. 공통·탭·사업 목록/상세 (서버 변경 없음 — 기존 API).
2. 서버에 forest_suite 붙이기 + 사업분석.
3. 필지 (타일 열쇠, 타일·필지 API, 화면).
4. 입찰.
5. PC 그린 것 올리기/보기, 폰 크기 확인, zip·안내.

## 빌더에게 맡김

화면 세부 모양(목업 범위 안), 오류 문구, 캐시 크기.
