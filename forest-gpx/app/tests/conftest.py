import os
import sys
from pathlib import Path

# 시험이 실제 사용자 폴더(~/경계목 → ~/산림사업 통합)를 옮기지 않게
os.environ.setdefault("FOREST_NO_MIGRATE", "1")

# 저장소 어디서 pytest 를 돌려도 boundary_mark 를 찾도록
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_fgis_network():
    """시험 중에는 산림청 지도 서버에 실제로 묻지 않는다 (test_fgis 는 가짜 서버로 따로 시험)."""
    from boundary_mark import fgis
    from boundary_mark import fgis_info
    fgis._state["fail_until"] = float("inf")
    fgis_info._state["fail_until"] = float("inf")
    yield
    fgis._state.clear()
    fgis_info._state.clear()
