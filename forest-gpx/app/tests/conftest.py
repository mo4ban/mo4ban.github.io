import sys
from pathlib import Path

# 저장소 어디서 pytest 를 돌려도 boundary_mark 를 찾도록
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
