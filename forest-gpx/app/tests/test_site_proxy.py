import pytest

from forest_suite import forest_server as fs


def test_gps_allowlist():
    ok = [("GET", "workers"), ("POST", "workers"), ("PATCH", "workers/3"), ("POST", "workers/3/code"),
          ("POST", "workers/3/disconnect"), ("GET", "projects/ab-12/assignments"), ("POST", "projects/ab-12/assignments"),
          ("DELETE", "assignments/9"), ("GET", "gps/sessions"), ("GET", "gps/today"),
          ("GET", "gps/sessions/e2e-session-0001/points"), ("GET", "me"), ("POST", "me/password"),
          ("GET", "admin/users"), ("POST", "admin/users"), ("PATCH", "admin/users/2"),
          ("PUT", "assignments/9/zones"), ("GET", "admin/vworld-key"),
          ("PUT", "assignments/9/group"), ("GET", "projects/ab-12/groups"), ("POST", "projects/ab-12/groups"), ("PATCH", "groups/3"), ("DELETE", "groups/3"),
          ("GET", "projects/ab-12/zone-notes"), ("PUT", "projects/ab-12/zone-notes")]
    bad = [("DELETE", "workers/3"), ("GET", "users"), ("POST", "projects"), ("DELETE", "projects/ab"),
           ("GET", "workers/../users"), ("GET", "gps/sessions/x/points"), ("POST", "w/batch"), ("DELETE", "admin/users/2"), ("GET", "admin/audit"),
           ("PUT", "admin/vworld-key"), ("PUT", "assignments/9")]
    assert all(fs.gps_allowed(m, p) for m, p in ok)
    assert not any(fs.gps_allowed(m, p) for m, p in bad)


def test_gps_export_one_file_and_zip(monkeypatch):
    import io
    import zipfile
    import xml.dom.minidom

    def fake(params):
        wid = params["worker_id"]
        if wid == 9:
            raise fs.ServerError(404, "그날 기록이 없습니다")
        return (f'<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1"><metadata><time>x</time></metadata>\n'
                f'  <trk><name>근로자{wid}</name><trkseg><trkpt lat="38" lon="127"/></trkseg></trk>\n</gpx>\n').encode(), "x"
    monkeypatch.setattr(fs, "gps_gpx", fake)
    data, fn, ct = fs.gps_export("2026-12-06", "", [1, 2, 9], "one", "2026 숲가꾸기 (갈말 1지구)")
    t = data.decode()
    assert t.count("<trk>") == 2 and "근로자1" in t and "근로자2" in t and t.count("</gpx>") == 1
    xml.dom.minidom.parseString(data)
    assert fn == "20261206_2026 숲가꾸기 (갈말 1지구)_근로자2명.gpx" and ct == "application/gpx+xml"
    data, fn, ct = fs.gps_export("2026-12-06", "", [1, 2], "zip", "a/b")
    assert fn.endswith(".zip") and "a_b" in fn
    assert sorted(zipfile.ZipFile(io.BytesIO(data)).namelist()) == ["20261206_a_b_1.gpx", "20261206_a_b_2.gpx"]
    import pytest
    with pytest.raises(fs.ServerError):
        fs.gps_export("2026-12-06", "", [9], "one")


def test_project_boundary_from_gpx(monkeypatch):
    """사업 파일 중 '경계' GPX 만 읽어 구역 선으로 (같은 파일은 다시 안 받음)"""
    from forest_suite import forest_server as fs
    from forest_suite.gpx_export import to_gpx
    gpx = to_gpx([[(127.30, 38.10), (127.31, 38.10), (127.31, 38.11), (127.30, 38.10)]], 4326, "시험 사업")  # 경계추출이 쓰는 것과 같은 GPX
    gpx = gpx.encode() if isinstance(gpx, str) else gpx
    monkeypatch.setattr(fs, "_bcache", {})
    monkeypatch.setattr(fs, "files", lambda pid: [
        {"id": 1, "name": "경계.gpx", "kind": "경계", "size": 10, "sha256": "a"},
        {"id": 2, "name": "경계.dxf", "kind": "경계", "size": 10, "sha256": "b"},
        {"id": 3, "name": "동선.gpx", "kind": "기타", "size": 10, "sha256": "c"}])
    calls = []
    monkeypatch.setattr(fs, "download", lambda pid, fid: (calls.append(fid), (gpx, "application/gpx+xml"))[1])
    r = fs.boundary("p1")
    assert len(r["tracks"]) == 1 and r["tracks"][0]["file"] == "경계.gpx"
    c = r["tracks"][0]["coords"]
    assert c[0] == [38.1, 127.3] and c[0] == c[-1]
    fs.boundary("p1")
    assert calls == [1]  # 두 번째는 기억해 둔 것


def test_parse_boundary_gpx_other_namespaces():
    from forest_suite import forest_server as fs
    g = b'<gpx xmlns="http://www.topografix.com/GPX/1/0"><rte><name>A</name><rtept lat="1" lon="2"/><rtept lat="3" lon="4"/></rte>' \
        b'<trk><trkseg><trkpt lat="x" lon="1"/></trkseg></trk></gpx>'
    assert fs.parse_boundary_gpx(g) == [{"name": "A", "coords": [[1.0, 2.0], [3.0, 4.0]]}]


def test_sketch_upload_goes_to_phone_web(monkeypatch):
    sent = []
    monkeypatch.setattr(fs, "_call", lambda method, path, **kw: sent.append((method, path, kw.get("body"))) or {"id": "ab" * 8})
    gj = {"type": "FeatureCollection", "features": []}
    assert fs.sketch_put("신철원리 그림", gj) == {"id": "ab" * 8}
    assert sent == [("PUT", "/api/m/sketches", {"name": "신철원리 그림", "geojson": gj})]


def test_sketch_list_and_delete_on_phone_web(monkeypatch):
    """'폰으로' 옆 목록: 회사 서버에 올린 그림 목록 받기·지우기 (이상한 번호는 서버에 보내지 않음)"""
    sent = []
    monkeypatch.setattr(fs, "_call", lambda method, path, **kw: sent.append((method, path)) or {"sketches": [], "ok": True})
    assert fs.sketch_list() == {"sketches": [], "ok": True}
    assert fs.sketch_delete("0123456789abcdef") == {"sketches": [], "ok": True}
    assert sent == [("GET", "/api/m/sketches"), ("DELETE", "/api/m/sketches/0123456789abcdef")]
    with pytest.raises(ValueError):
        fs.sketch_delete("../../x")
    assert len(sent) == 2
