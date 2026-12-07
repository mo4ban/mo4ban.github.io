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
