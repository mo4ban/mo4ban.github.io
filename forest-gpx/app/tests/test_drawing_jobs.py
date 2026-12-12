"""도면 겹쳐 보기: PC 작업 흐름 (저장 도면 고르기 → 열기 → 만들어 NAS 에 올리기). NAS 는 가짜"""
import json
import time

import ezdxf
import pytest

from forest_suite import drawing_jobs as J
from forest_suite import forest_server as fs

X0, Y0 = 200000.0, 620000.0


def dxf_bytes(tmp_path):
    doc = ezdxf.new("R2010")
    doc.layers.add("경계", color=1)
    doc.modelspace().add_line((X0, Y0), (X0 + 60, Y0), dxfattribs={"layer": "경계"})
    p = tmp_path / "src.dxf"
    doc.saveas(p)
    return p.read_bytes()


class FakeNas:
    def __init__(self, tmp_path, epsg=5186):
        self.calls = []
        self.drawings = []
        info = {"epsg": epsg, "crs_summary": "EPSG:5186", "boundary_layers": ["경계"], "source": "a.dxf",
                "sha256": "s1"}
        self.blobs = {1: dxf_bytes(tmp_path), 2: json.dumps(info).encode()}
        self.files = [{"id": 1, "kind": "도면", "name": "a.dxf"}, {"id": 2, "kind": "도면", "name": "a.도면정보.json"},
                      {"id": 3, "kind": "도면", "name": "b.dxf"}, {"id": 4, "kind": "경계", "name": "a.gpx"}]

    def install(self, mp):
        mp.setattr(fs, "files", lambda pid: list(self.files))
        mp.setattr(fs, "download", lambda pid, fid: (self.blobs[fid], {}))
        mp.setattr(fs, "drawings", lambda pid: {"drawings": list(self.drawings)})

        def rec(name, ret=None):
            def f(*a, **k):
                self.calls.append(name)
                return ret(*a) if callable(ret) else (ret if ret is not None else {"ok": True})
            return f
        mp.setattr(fs, "drawing_create", rec("POST", {"id": 7}))
        mp.setattr(fs, "drawing_patch", rec("PATCH"))
        mp.setattr(fs, "drawing_content", rec("PUT content", lambda did, mode, data: {"version": 1, "mode": mode}))
        mp.setattr(fs, "drawing_workers", rec("PUT workers"))


@pytest.fixture()
def nas(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "WORK", tmp_path / "work")
    n = FakeNas(tmp_path)
    n.install(monkeypatch)
    return n


def wait(run):
    for _ in range(300):
        p = J.progress(run)
        if p["state"] != "running":
            return p
        time.sleep(0.05)
    raise AssertionError("끝나지 않음")


def req(**k):
    base = {"pid": "p1", "drawing_id": None, "name": "03.작업지시도", "mode": "tiles", "epsg": 5186,
            "styles": [{"key": "경계", "name": "사업 경계", "color": "#FF3B30", "width": "normal", "on": True}],
            "worker_ids": [3]}
    return dict(base, **k)


def test_saved_drawings_pairs_info(nas):
    got = J.saved_drawings("p1")
    assert got == [{"fid": 1, "name": "a.dxf", "info_fid": 2, "epsg": 5186}]


def test_open_job_layers_and_preview(nas):
    r = J.open_job("p1", 1)
    assert r["epsg"] == 5186 and [ly["key"] for ly in r["layers"]] == ["경계"]
    assert r["preview"]["features"] and r["preview"]["features"][0]["properties"]["kind"] == "line"


def test_publish_needs_epsg(nas):
    job = J.open_job("p1", 1)["job"]
    with pytest.raises(ValueError, match="좌표계를 먼저 고르세요"):
        J.publish(job, req(epsg=None))


def test_publish_tiles_calls_in_order(nas, monkeypatch):
    monkeypatch.setattr(J, "ZMIN", 18)
    job = J.open_job("p1", 1)["job"]
    p = wait(J.publish(job, req()))
    assert p["state"] == "done", p
    assert nas.calls == ["POST", "PUT content", "PUT workers"]


def test_publish_vector(nas):
    job = J.open_job("p1", 1)["job"]
    p = wait(J.publish(job, req(mode="vector")))
    assert p["state"] == "done", p
    assert nas.calls == ["POST", "PUT content", "PUT workers"]


def test_rename_only_no_rerender(nas):
    nas.drawings = [{"id": 7, "name": "옛 이름", "mode": "tiles", "version": 1, "source": {"fid": 1, "sha256": "s1"},
                     "layers": [{"key": "경계", "name": "경계", "color": "#FF3B30", "width": "normal", "on": True}]}]
    p = wait(J.publish(None, req(drawing_id=7, name="새 이름")))
    assert p["state"] == "done", p
    assert nas.calls == ["PATCH", "PUT workers"]


def test_rerender_source_missing(nas):
    nas.drawings = [{"id": 7, "name": "x", "mode": "tiles", "version": 1, "source": {"fid": 99, "sha256": "zz"},
                     "layers": [{"key": "경계", "name": "경계", "color": "#FF3B30", "width": "normal", "on": True}]}]
    p = wait(J.publish(None, req(drawing_id=7, styles=[dict(req()["styles"][0], color="#0A84FF")])))
    assert p["state"] == "error" and "원본 도면이 사업 자료에 없습니다" in p["msg"]
    assert "PUT content" not in nas.calls


def test_publish_over_cap_stops(nas, monkeypatch):
    from forest_suite import drawing_tiles
    monkeypatch.setattr(drawing_tiles, "MAX_TILES_BYTES", 10)
    monkeypatch.setattr(J, "ZMIN", 19)
    job = J.open_job("p1", 1)["job"]
    p = wait(J.publish(job, req()))
    assert p["state"] == "error" and "레이어를 덜 고르세요" in p["msg"]
    assert "PUT content" not in nas.calls


def test_proxy_allows_drawing_paths():
    assert fs.gps_allowed("GET", "projects/p1/drawings")
    assert fs.gps_allowed("PATCH", "drawings/3")
    assert fs.gps_allowed("DELETE", "drawings/3")
    assert fs.gps_allowed("PUT", "drawings/3/workers")
    assert not fs.gps_allowed("PUT", "drawings/3/content")


def test_publish_route_needs_epsg():
    from fastapi.testclient import TestClient

    from forest_suite import server
    c = TestClient(server.app)
    r = c.post("/api/drawing/publish", json={"pid": "p1", "name": "x", "epsg": None, "styles": []})
    assert r.status_code == 400 and "좌표계를 먼저 고르세요" in r.json()["detail"]
