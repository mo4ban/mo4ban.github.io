# 경계목

## 화면으로 쓰기 (윈도우)
`경계목_실행.bat` 을 더블클릭하면 브라우저에 작업 화면이 열립니다. 처음 한 번은 필요한 프로그램을 설치합니다.
도면 → 경계 레이어 고르기 → 점검 실행 → 좌표계 확인 → GPX 저장 순서로 진행합니다. 브이월드 키는 화면 오른쪽 위 **설정**에서 넣습니다.

## 엔진 (명령줄)

설계도면(DWG/DXF)에서 사업대상지 경계를 뽑아 **DXF 2007 저장 → 원도면 대조 → 좌표계(5174/5186) 판정 → 지번 위치 대조 → GPX** 까지 처리합니다.

## 설치
```
pip install -r requirements.txt
npm install            # DWG 변환용 LibreDWG (ODA File Converter 가 있으면 그것을 먼저 씀)
```

## 사용
```
# 1) 경계 후보 레이어 보기
python -m boundary_mark scan 도면.dwg

# 2) 한 도면 처리
python -m boundary_mark run 도면.dwg --name "2026 ○○ 숲가꾸기" --layer "사업대상지 라인" \
    --cadastre "지적도" --jibun-text "지적도" --design "대상지적" --out 결과폴더

# 3) 여러 도면 (jobs.json)
python -m boundary_mark batch jobs.json
```

- 브이월드 실제 지적 대조: 환경변수 `VWORLD_KEY`, `VWORLD_DOMAIN`(키 발급 때 등록한 서비스 URL)
- 좌표계 판정 근거가 부족하면(브이월드 키도, 사업지 위치 `hint_lonlat` 도 없으면) GPX 를 만들지 않고 보류합니다. `--epsg 5174` 로 직접 지정할 수도 있습니다.

## 규칙
- 면적: ㎡로 계산, ha 소수점 둘째 자리 **버림**
- 지번 대조: 필지 일부만 사업해도 정상. 설계 지번 위에 경계가 있는지(위치 일치), 설계에 없는 지번으로 넘어가는지(지번 외 침범, 0.01ha 미만은 걸침 확인 필요)만 판정. 1㎡ 미만 접촉은 생략
- GPX: WGS84, 구역마다 트랙 1개, 원래 그린 순서, 호(arc)는 5cm 오차로 점을 채움

## 테스트
```
python -m pytest -q tests
```
