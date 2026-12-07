"""설정 (도커 환경변수)"""
import os
from pathlib import Path

VERSION = "0.4.3"
NAME = "산림사업 서버"

# NAS 공유 폴더: /<연도>/<사업명>/<종류>/파일
FILES_ROOT = Path(os.environ.get("FILES_ROOT", "/data/files"))
# 데이터베이스 · 로그 (공유 폴더와 분리)
STATE_DIR = Path(os.environ.get("STATE_DIR", "/data/state"))

MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "300"))
TOKEN_DAYS = int(os.environ.get("TOKEN_DAYS", "180"))

# 로그인 실패 제한: 15분에 5번 틀리면 15분 잠금
LOCK_FAILS = 5
LOCK_FAILS_PER_IP = 20
LOCK_MINUTES = 15

TRASH_DIR = ".휴지통"

STATUSES = ("입찰 준비", "진행 중", "준공")
FILE_KINDS = ("설계서", "경계", "필지", "보고서", "사진", "도면", "기타")
