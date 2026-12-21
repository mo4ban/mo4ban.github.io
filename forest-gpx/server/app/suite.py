"""PC 통합 프로그램의 계산 코드(forest_suite)를 서버에서 같이 쓰기 위한 연결

- 서버 zip 에는 `app/forest_suite/` 로 들어간다 (zip 만들 때 PC 쪽 `app/forest_suite` 를 복사, 저장소에는 복사본 없음).
- 개발·시험 때는 저장소의 `app/forest_suite` 를 그대로 쓴다.
- forest_suite 의 설정·캐시 폴더(키·타일 캐시·산림기능 자료)는 서버 상태 폴더 안 `suite/` 로.
  브이월드 키는 근로자 앱용으로 이미 받아 둔 `state/vworld.key` (PC 프로그램이 올림)를 같이 씀.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import config

_ready = False


def home() -> Path:
    return config.STATE_DIR / "suite"


def ensure() -> None:
    """forest_suite 를 처음 부르기 전에 한 번: 폴더 위치를 정하고 import 경로를 잡는다."""
    global _ready
    if _ready:
        return
    os.environ.setdefault("FOREST_HOME", str(home()))
    os.environ.setdefault("FOREST_CONF", str(home() / "conf"))
    os.environ.setdefault("FOREST_NO_MIGRATE", "1")
    here = Path(__file__).resolve().parent
    for base in (here, here.parents[1] / "app"):  # 서버 zip 안 → 저장소(개발)
        if (base / "forest_suite" / "__init__.py").is_file():
            if str(base) not in sys.path:
                sys.path.insert(0, str(base))
            break
    _ready = True
    sync_keys()


def sync_keys() -> None:
    """근로자 앱용으로 저장해 둔 브이월드 키(state/vworld.key, 같은 형식)를 forest_suite 설정 폴더로 이어 줌"""
    src = config.STATE_DIR / "vworld.key"
    dst = Path(os.environ.get("FOREST_CONF") or home() / "conf") / "vworld.key"  # forest_suite 가 실제로 보는 곳
    try:
        data = src.read_bytes()
    except OSError:
        return
    try:
        if dst.read_bytes() == data:
            return
    except OSError:
        pass
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".part")
    tmp.write_bytes(data)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, dst)


def available() -> bool:
    ensure()
    try:
        import forest_suite  # noqa: F401
        return True
    except ImportError:
        return False
