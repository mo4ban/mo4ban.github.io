"""경계추출 '사업에 저장': 원본 도면과 도면정보(좌표계·경계 레이어)를 종류 '도면'으로 함께 저장"""
import hashlib
import json

from forest_suite import server as S


def _job(tmp_path, size=10):
    folder = tmp_path / "job"
    out = folder / "결과"
    out.mkdir(parents=True)
    (out / "사업.gpx").write_text("<gpx/>", encoding="utf-8")
    src = folder / "03.작업지시도.dwg"
    src.write_bytes(b"x" * size)
    S.JOBS["t1"] = {"id": "t1", "file": src.name, "folder": str(folder), "source": str(src), "out": str(out),
                    "boundary_layers": ["사업대상지", "구역"],
                    "report": {"좌표계": {"판정": "EPSG:5186 (중부원점)", "epsg": 5186, "확정": True}}}
    return src


def test_biz_collect_includes_drawing(tmp_path):
    src = _job(tmp_path)
    try:
        files, summary, _ = S.biz_collect(S.BizSave(pid="p", source="boundary", id="t1"))
    finally:
        S.JOBS.pop("t1", None)
    kinds = {p.name: k for p, k in files}
    assert kinds["03.작업지시도.dwg"] == "도면"
    info_path = next(p for p, k in files if p.name == "03.작업지시도.도면정보.json")
    assert kinds[info_path.name] == "도면"
    info = json.loads(info_path.read_text(encoding="utf-8"))
    assert info["epsg"] == 5186
    assert info["boundary_layers"] == ["사업대상지", "구역"]
    assert info["source"] == "03.작업지시도.dwg"
    assert info["sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()
    assert kinds["사업.gpx"] == "경계"


def test_biz_collect_undecided_crs_saves_null_epsg(tmp_path):
    _job(tmp_path)
    S.JOBS["t1"]["report"]["좌표계"] = {"판정": "판정 보류", "epsg": 5186, "확정": False}
    try:
        files, _, _ = S.biz_collect(S.BizSave(pid="p", source="boundary", id="t1"))
    finally:
        S.JOBS.pop("t1", None)
    info_path = next(p for p, k in files if p.name.endswith(".도면정보.json"))
    assert json.loads(info_path.read_text(encoding="utf-8"))["epsg"] is None


def test_biz_collect_skips_huge_drawing(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "DRAWING_MAX_BYTES", 5)
    _job(tmp_path, size=10)
    try:
        files, summary, _ = S.biz_collect(S.BizSave(pid="p", source="boundary", id="t1"))
    finally:
        S.JOBS.pop("t1", None)
    names = [p.name for p, _ in files]
    assert "03.작업지시도.dwg" not in names
    assert not any(n.endswith(".도면정보.json") for n in names)
    assert summary["boundary"]["drawing_skipped"] == "크기 초과"
