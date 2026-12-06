"""NAS 산림사업 서버의 사업명 비교(server/app/names.py)가 프로그램(g2b_site.name_score)과 같은지"""
import importlib.util
from pathlib import Path

from boundary_mark.g2b_site import name_score

_p = Path(__file__).resolve().parents[2] / "server" / "app" / "names.py"
_spec = importlib.util.spec_from_file_location("server_names", _p)
server_names = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(server_names)

PAIRS = [
    ("2026년 산불예방숲가꾸기 (신철원 외 1지구)", "2026 산불예방 숲가꾸기(신철원외1지구)"),
    ("2026년 산불예방숲가꾸기 (1지구)", "2026년 산불예방숲가꾸기 (2지구)"),
    ("화천군 큰나무공익조림 사업", "화천 큰나무 공익조림"),
    ("철원군 임도 구조개량", "양구군 사방댐 설치"),
    ("", "무엇"),
]


def test_same_scores():
    for a, b in PAIRS:
        assert server_names.name_score(a, b) == name_score(a, b), (a, b)
