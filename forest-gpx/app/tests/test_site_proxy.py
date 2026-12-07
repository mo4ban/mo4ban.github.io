from boundary_mark import forest_server as fs


def test_gps_allowlist():
    ok = [("GET", "workers"), ("POST", "workers"), ("PATCH", "workers/3"), ("POST", "workers/3/code"),
          ("POST", "workers/3/disconnect"), ("GET", "projects/ab-12/assignments"), ("POST", "projects/ab-12/assignments"),
          ("DELETE", "assignments/9"), ("GET", "gps/sessions"), ("GET", "gps/today"),
          ("GET", "gps/sessions/e2e-session-0001/points"), ("GET", "me"), ("POST", "me/password"),
          ("GET", "admin/users"), ("POST", "admin/users"), ("PATCH", "admin/users/2")]
    bad = [("DELETE", "workers/3"), ("GET", "users"), ("POST", "projects"), ("DELETE", "projects/ab"),
           ("GET", "workers/../users"), ("GET", "gps/sessions/x/points"), ("POST", "w/batch"), ("DELETE", "admin/users/2"), ("GET", "admin/audit")]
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
