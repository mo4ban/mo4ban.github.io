"""프로그램 폴더 위치 (프로그램 이름 '산림사업 통합' 기준)

- DATA: 사람이 여는 결과 폴더  ~/산림사업 통합/ (작업·설계서·준공사진_미리보기 …)
- CONF: 설정·키·캐시         ~/.산림사업 통합/

예전 이름(~/경계목, ~/.boundary_mark)으로 된 폴더가 있으면 처음 켤 때 새 이름으로 옮긴다.
옮기지 못하면(다른 프로그램이 파일을 쓰는 중 등) 이번에는 예전 폴더를 그대로 쓰고 다음에 다시 시도한다.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

APP_NAME = "산림사업 통합"
OLD_DATA, OLD_CONF = "경계목", ".boundary_mark"

log = logging.getLogger(__name__)


def _pick(new: Path, old: Path, migrate: bool) -> Path:
    if new.exists() or not old.exists():
        return new
    if migrate:
        try:
            old.rename(new)
            log.info("폴더 이름 바꿈: %s → %s", old, new)
            return new
        except OSError as e:
            log.warning("예전 폴더를 옮기지 못해 그대로 씀 (%s): %s", e, old)
    return old


def resolve(home: Path | None = None, migrate: bool = True) -> tuple[Path, Path]:
    home = Path(home) if home else Path.home()
    data_env = os.environ.get("FOREST_HOME") or os.environ.get("BOUNDARY_MARK_HOME")
    data = Path(data_env) if data_env else _pick(home / APP_NAME, home / OLD_DATA, migrate)
    conf_env = os.environ.get("FOREST_CONF")
    conf = Path(conf_env) if conf_env else _pick(home / ("." + APP_NAME), home / OLD_CONF, migrate)
    return data, conf


DATA, CONF = resolve(migrate=os.environ.get("FOREST_NO_MIGRATE") != "1")
