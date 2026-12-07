"""NAS 공유 폴더 권한 (준공사진 서버 storage.py 와 같은 방식)

도커가 만든 폴더·파일이 윈도우 탐색기에서 안 보이거나 못 고치는 일을 막는다."""
import logging
import os
import stat
import threading
import time
from pathlib import Path

from . import config

log = logging.getLogger("forest.perms")


# ---- 권한 ----
# 시놀로지 ACL 공유 폴더(맨 위에 system.syno_acl_self)에서는 NAS 점검 결과 두 모양만 정상:
#   · 위 폴더 권한을 이어받는 것: 리눅스 권한 0o000 + ACL 속성 없음 (시놀로지가 위에서 그때그때 가져옴)
#   · 관리자가 따로 정한 것: ACL 속성 있음
# 이어받기 표시는 시놀로지 전용이라 도커 안에서는 만들 수 없음 → 서버는 권한을 직접 바꾸지 않고
# 만든 위치를 state/acl_queue.txt 에 적어 두며, DSM 예약 작업이 그 목록만
# synoacltool -enforce-inherit 로 정식 처리함 (공유 폴더 전체가 아니라 서버가 만든 것만).
# ACL을 안 쓰는 공유 폴더는 위 폴더의 소유자·권한(모두 쓰기 제외)을 붙임.


def _is_acl_attr(name: str) -> bool:
    """권한(ACL) 정보만: 시놀로지 ACL(system.syno…)·리눅스 ACL(system.posix_acl…)"""
    n = name.lower()
    return n.startswith("system.") and ("acl" in n or n.startswith("system.syno"))


def _acl_of(p: Path) -> dict:
    acl = {}
    if not hasattr(os, "listxattr"):  # 윈도우(프로그램 시험용)에는 없음. NAS(리눅스)에서만 읽음
        return acl
    try:
        for name in os.listxattr(p):
            if _is_acl_attr(name):
                try:
                    acl[name] = os.getxattr(p, name)
                except OSError:
                    pass
    except OSError:
        pass
    return acl


_root_cache: tuple[float, dict] | None = None


def _root_acl() -> dict:
    """공유 폴더 맨 위의 ACL (1분 동안 기억: 파일을 올릴 때마다 다시 읽지 않게)"""
    global _root_cache
    if _root_cache is None or time.time() - _root_cache[0] > 60:
        _root_cache = (time.time(), _acl_of(config.FILES_ROOT))
    return _root_cache[1]


def _mode_for(mode: int, is_dir: bool) -> int:
    """ACL이 없는 공유 폴더: 위 폴더 권한을 따르되 '모두 쓰기'는 빼서 넓히지 않음 (775/664 이하)"""
    if is_dir:
        return (mode & 0o775) | 0o755
    return (mode & 0o664) | 0o644


# ---- 시놀로지 정식 이어받기 대기 목록 ----
_queue_lock = threading.Lock()
_queued: dict[str, float] = {}  # 최근에 적은 위치 (같은 것을 계속 적지 않게)
_queue_full_logged = False
QUEUE_LIMIT = 10 * 1024 * 1024


def queue_file() -> Path:
    return config.STATE_DIR / "acl_queue.txt"


def _queue(path: Path):
    global _queue_full_logged
    try:
        rel = str(path.resolve().relative_to(config.FILES_ROOT.resolve()))
    except (OSError, ValueError):
        return
    if rel in (".", "") or "\n" in rel:
        return
    q = queue_file()
    now_ = time.time()
    with _queue_lock:
        if now_ - _queued.get(rel, 0) < 600:
            return
        try:
            if q.exists() and q.stat().st_size > QUEUE_LIMIT:
                if not _queue_full_logged:
                    _queue_full_logged = True
                    log.warning("권한 이어받기 목록이 10MB를 넘어 더 적지 않음: DSM 예약 작업을 확인하세요")
                return
            with open(q, "a", encoding="utf-8") as f:
                f.write(rel + "\n")
            _queued[rel] = now_
            _queue_full_logged = False
            if len(_queued) > 5000:
                for k in [k for k, t in _queued.items() if now_ - t >= 600]:
                    del _queued[k]
        except OSError:
            pass


def fit_permissions(path: Path):
    """서버가 만든 폴더·파일 권한 맞추기 (실패해도 저장은 계속).
    ACL 공유 폴더: 권한은 건드리지 않고 정식 이어받기 목록에 올림. 그 밖: 위 폴더 소유자·권한"""
    if _root_acl():
        _queue(path)
        return
    try:
        st = os.stat(path.parent)
    except OSError:
        return
    try:
        os.chown(path, st.st_uid, st.st_gid)
    except (OSError, AttributeError):  # 윈도우에는 chown 없음
        pass
    try:
        os.chmod(path, _mode_for(stat.S_IMODE(st.st_mode), path.is_dir()))
    except OSError:
        pass


def _under_files(p: Path) -> bool:
    try:
        return p.resolve().is_relative_to(config.FILES_ROOT.resolve())
    except OSError:
        return False


def ensure_dir(path: Path):
    """폴더를 만듦. 사업 공유 폴더 안이면 새로 만든 폴더마다 권한 맞추기(ACL 공유 폴더는 이어받기 목록)"""
    if path.is_dir():
        return
    if not _under_files(path):
        path.mkdir(parents=True, exist_ok=True)
        return
    root = config.FILES_ROOT.resolve()
    cur = root
    for part in path.resolve().relative_to(root).parts:
        cur = cur / part
        if not cur.exists():
            cur.mkdir(exist_ok=True)
            fit_permissions(cur)
