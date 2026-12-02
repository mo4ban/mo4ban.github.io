@echo off
chcp 65001 > nul
cd /d "%~dp0"
where python > nul 2>&1 || (echo Python 3.11 이상을 먼저 설치하세요: https://www.python.org/downloads/ & pause & exit /b 1)
if not exist .venv (
  echo 처음 실행: 필요한 프로그램을 설치합니다. 몇 분 걸릴 수 있습니다.
  python -m venv .venv
  .venv\Scripts\python -m pip install -q -r requirements.txt
  where npm > nul 2>&1 && npm install --silent
)
.venv\Scripts\python -m boundary_mark.server
pause
