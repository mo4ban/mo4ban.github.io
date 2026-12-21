"""NAS 자동 설치 도우미 — 실제 NAS 없이 확인할 수 있는 부분 (가짜 NAS 로 전체 흐름까지)"""
import io
import json
import re
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nas_setup as ns  # noqa: E402

SHARE_OUT = """SYNOSHARE data dump:
	 Name .......[준공사진]
	 Comment ....[]
	 Path .......[/volume2/준공사진]
	 Deny list ..[]
	 RW list ....[admin,@administrators,@현장]
	 RO list ....[]
	 fBrowseable [yes]
"""
JK = {"UUID": "abc", "description": "junkong", "backend": {"fqdn": "localhost", "port": 8765, "protocol": 0},
      "frontend": {"acl": None, "fqdn": "corp.myds.me", "port": 5443, "protocol": 1, "https": {"hsts": True}},
      "customize_headers": [{"name": "X-Forwarded-For", "value": "$proxy_add_x_forwarded_for"}], "proxy_read_timeout": 600}


def test_parse():
    s = ns.parse_share(SHARE_OUT)
    assert s["Path"] == "/volume2/준공사진" and s["RW list"] == "admin,@administrators,@현장" and s["RO list"] == ""
    assert ns.parse_api('warn: x\n{"data": {"a": 1}, "success": true}\n') == {"data": {"a": 1}, "success": True}
    assert ns.parse_api("oops")["success"] is False


def test_clone_proxy_keeps_template():
    e = ns.clone_proxy(JK, "corp.myds.me")
    assert "UUID" not in e and e["frontend"]["port"] == 5444 and e["backend"]["port"] == 8766
    assert e["proxy_read_timeout"] == 600 and e["frontend"]["https"]["hsts"] is True
    assert len(e["customize_headers"]) == 1 and JK["frontend"]["port"] == 5443  # 원본은 그대로
    d = ns.clone_proxy(None, "corp.myds.me")
    assert d["frontend"]["fqdn"] == "corp.myds.me" and d["customize_headers"][0]["name"] == "X-Forwarded-For"


def test_tar_and_compose():
    y = ns.compose_for("/volume2/docker", "/volume2/산림사업").decode()
    assert "/volume1" not in y and "/volume2/산림사업:/data/files" in y and "/volume2/docker/forest/state" in y
    names = tarfile.open(fileobj=io.BytesIO(ns.build_tar("/volume1/docker", "/volume1/산림사업", True))).getnames()
    assert "app/main.py" in names and "app/gps.py" in names and "docker-compose.yml" in names and "tools/nas_setup.py" in names
    assert not any("__pycache__" in n or n.startswith("state") for n in names)
    upd = tarfile.open(fileobj=io.BytesIO(ns.build_tar("/volume1/docker", "/volume1/산림사업", False))).getnames()
    assert "docker-compose.yml" not in upd and "app/main.py" in upd
    # 관리자 휴대폰 화면(app/m)도 같이, 폴더 먼저
    for n in ("app/m", "app/m/index.html", "app/m/m.js", "app/m/icon-192.png", "app/m/leaflet/leaflet.js", "app/m/leaflet/images/marker-icon.png", "app/mobile.py"):
        assert n in upd, n
    assert upd.index("app/m") < upd.index("app/m/index.html")


def test_upnp_services():
    xml = b"""<root xmlns="urn:schemas-upnp-org:device-1-0"><device><deviceList><device><serviceList>
      <service><serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType><controlURL>/ctl/IPConn</controlURL></service>
      <service><serviceType>urn:schemas-upnp-org:service:Layer3Forwarding:1</serviceType><controlURL>/x</controlURL></service>
      </serviceList></device></deviceList></device></root>"""
    assert ns.upnp_services(xml, "http://192.168.0.1:1900/igd.xml") == [
        ("http://192.168.0.1:1900/ctl/IPConn", "urn:schemas-upnp-org:service:WANIPConnection:1")]


def test_conf_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(ns.Path, "home", lambda: tmp_path)
    assert ns.conf_dir().name == ".산림사업 통합"
    (tmp_path / ".boundary_mark").mkdir()
    assert ns.conf_dir().name == ".boundary_mark"  # 예전 프로그램만 있으면 예전 폴더 (새 프로그램이 옮김)
    (tmp_path / ".산림사업 통합").mkdir()
    assert ns.conf_dir().name == ".산림사업 통합"


class FakeNas:
    """명령 → 답. 실제로 무엇을 실행하려 했는지 기록"""
    def __init__(self):
        self.cmds, self.shares, self.entries, self.files = [], {"docker": "/volume1/docker", "준공사진": "/volume1/준공사진"}, [JK], {}
        self.tasks = [{"id": 7, "name": "준공사진 권한", "owner": "root", "type": "script"}]
        self.container = False

    def run(self, cmd, sudo=True, data=None, check=True, timeout=900):
        self.cmds.append(cmd)
        m = re.match(r"synoshare --get (\S+)", cmd)
        if m:
            p = self.shares.get(m.group(1))
            return f" Path .......[{p}]\n RW list ....[@administrators,@현장]\n RO list ....[]\n" if p else "error"
        m = re.match(r"synoshare --add (\S+) \S+ (\S+)", cmd)
        if m:
            self.shares[m.group(1)] = m.group(2)
            return ""
        if cmd.startswith("cat > "):
            self.files[cmd[6:].strip("'")] = data
            return ""
        if "docker ps" in cmd:
            return "Up 1 minute" if self.container else ""
        if "docker compose version" in cmd:
            return "y"
        if " up -d --build" in cmd:
            self.container = True
            return ""
        if "curl -fsS" in cmd:
            return '{"ok":true,"name":"산림사업 서버","version":"0.2.1"}'
        if "docker logs" in cmd:
            return "INFO started"
        if "처음_관리자_비밀번호" in cmd:
            return ""
        return ""

    def put(self, data, path):
        self.run(f"cat > {path}", sudo=False, data=data)

    def api(self, api, method, version, **kw):
        self.cmds.append(f"API {api}.{method} {json.dumps(kw, ensure_ascii=False)}")
        if api.endswith("ReverseProxy") and method == "list":
            return {"success": True, "data": {"entries": self.entries}}
        if api.endswith("ReverseProxy") and method == "create":
            self.entries.append(dict(kw["entry"], UUID="new"))
            return {"success": True}
        if api.endswith("CRT"):
            return {"success": True, "data": {"certificates": [
                {"id": "le", "desc": "myds", "services": [{"display_name": "corp.myds.me:5443", "service": "abc"}]},
                {"id": "self", "is_default": True, "services": [{"display_name": "corp.myds.me:5444", "service": "new"}]}]}}
        if api.endswith("Certificate.Service"):
            return {"success": True}
        if api == "SYNO.Core.TaskScheduler" and method == "list":
            return {"success": True, "data": {"tasks": self.tasks}}
        if method == "get":
            return {"success": True, "data": {"id": 7, "name": "준공사진 권한", "owner": "root", "type": "script",
                                              "enable": True, "schedule": {"repeat_min": 5},
                                              "extra": {"script": "Q=/volume1/docker/junkong/state/acl_queue.txt"}}}
        if method == "create":
            self.tasks.append({"id": 8, "name": kw["name"], "owner": "root", "type": "script"})
            return {"success": True}
        return {"success": False}


def test_install_flow_on_fake_nas(capsys):
    nas = FakeNas()
    docker, share = ns.find_volume_paths(nas)
    assert (docker, share) == ("/volume1/docker", "/volume1/산림사업")
    for dry in (True, False):
        ns.step_share(nas, share, dry)
        ns.step_files(nas, docker, share, True, dry)
        ns.step_container(nas, docker, dry, restart=True)
        e = ns.step_proxy(nas, "corp.myds.me", dry)
        if e:
            ns.step_cert(nas, e, dry)
        ns.step_acl(nas, docker, share, dry)
        if dry:
            assert "산림사업" not in nas.shares and len(nas.entries) == 1 and not nas.container  # check 는 아무것도 안 바꿈
    out = capsys.readouterr().out
    assert "산림사업" in nas.shares and nas.container
    assert nas.entries[-1]["frontend"]["port"] == 5444 and nas.entries[0]["frontend"]["port"] == 5443
    assert any("Certificate.Service.set" in c and '"id": "le"' in c for c in nas.cmds)  # 준공사진과 같은 인증서
    assert any(t["name"] == ns.TASK_NAME for t in nas.tasks)
    created = next(c for c in nas.cmds if "TaskScheduler" in c and ".create" in c)
    assert "/volume1/docker/forest/state/acl_queue.txt" in created and "R=/volume1/산림사업" in created
    tar = next(v for k, v in nas.files.items() if k.endswith(".tar"))
    assert "app/gps.py" in tarfile.open(fileobj=io.BytesIO(tar)).getnames()
    assert not any("junkong" in c and ("rm " in c or "docker restart" in c) for c in nas.cmds)  # 준공사진은 건드리지 않음
    assert "✗" not in out


def test_upnp_soap_against_fake_router():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    maps = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            act = self.headers["SOAPAction"].split("#")[1].strip('"')
            port = re.search(r"<NewExternalPort>(\d+)<", body).group(1)
            if act == "AddPortMapping":
                maps[port] = re.search(r"<NewInternalClient>([^<]+)<", body).group(1)
                code, out = 200, "<ok/>"
            elif port in maps:
                code, out = 200, f"<NewInternalClient>{maps[port]}</NewInternalClient><NewInternalPort>{port}</NewInternalPort><NewEnabled>1</NewEnabled>"
            else:
                code, out = 500, "<errorCode>714</errorCode>"
            self.send_response(code)
            self.end_headers()
            self.wfile.write(out.encode())
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url, st = f"http://127.0.0.1:{srv.server_port}/ctl", "urn:schemas-upnp-org:service:WANIPConnection:1"
    assert ns.mapping(url, st, 5444) is None
    ns.upnp_find = lambda: [(url, st)]
    ns.step_router("192.168.0.10", dry=False)
    assert maps == {"5444": "192.168.0.10"}
    assert ns.mapping(url, st, 5444)["NewInternalClient"] == "192.168.0.10"
    srv.shutdown()


def test_acl_task_retries_without_unsupported_field_and_moves_off_rcd():
    """실제 NAS 에서 나온 거부: 'monthly_week not supported' → 그 칸을 빼고 다시 만들고, 부팅 스크립트는 정리"""
    nas = FakeNas()
    base_api, base_run = nas.api, nas.run

    def api(a, method, version, **kw):
        if method == "get":
            return {"success": True, "data": {"id": 7, "name": "준공사진 권한", "owner": "root", "type": "script", "enable": True,
                                              "schedule": {"repeat_min": 5, "monthly_week": []},
                                              "extra": {"script": "Q=/volume1/docker/junkong/state/acl_queue.txt"}}}
        if method == "create" and "monthly_week" in json.dumps(kw):
            nas.cmds.append("REJECT monthly_week")
            return {"success": False, "error": {"code": 4800, "errors": "monthly_week not supported"}}
        return base_api(a, method, version, **kw)

    def run(cmd, **k):
        if "rc.d/forest-acl.sh && echo y" in cmd:
            return "y"
        return base_run(cmd, **k)
    nas.api, nas.run = api, run
    ns.step_acl(nas, "/volume1/docker", "/volume1/산림사업", dry=False)
    assert "REJECT monthly_week" in nas.cmds
    assert any(t["name"] == ns.TASK_NAME for t in nas.tasks)
    assert any("rm -f /usr/local/etc/rc.d/forest-acl.sh" in c for c in nas.cmds)


def test_tar_carries_pc_calc_code():
    """폰 웹 필지·사업분석·입찰이 쓰는 PC 계산 코드(forest_suite)도 app/forest_suite 로 같이 올라감"""
    upd = tarfile.open(fileobj=io.BytesIO(ns.build_tar("/volume1/docker", "/volume1/산림사업", False))).getnames()
    for n in ("app/forest_suite", "app/forest_suite/__init__.py", "app/forest_suite/parcelinfo.py",
              "app/forest_suite/designbook.py", "app/forest_suite/g2b_site.py", "app/forest_suite/regions.json", "app/mweb.py"):
        assert n in upd, n
    assert not any(n.endswith((".mjs", ".pyc")) or "__pycache__" in n for n in upd)
    assert upd.index("app/forest_suite") < upd.index("app/forest_suite/__init__.py")


def test_update_rebuilds_image_when_requirements_change():
    nas = FakeNas()
    nas.container = True
    nas.remote = {"requirements.txt": "fastapi==0.115.12\n", "Dockerfile": (ns.PKG / "Dockerfile").read_text("utf-8")}
    orig = nas.run

    def run(cmd, **kw):
        m = re.match(r"cat (\S+)/forest/(requirements\.txt|Dockerfile) 2>/dev/null", cmd)
        if m:
            nas.cmds.append(cmd)
            return nas.remote.get(m.group(2), "")
        if "test -f" in cmd and "docker-compose.yml" in cmd:
            nas.cmds.append(cmd)
            return "y"
        return orig(cmd, **kw)
    nas.run = run
    rebuild = ns.step_files(nas, "/volume1/docker", "/volume1/산림사업", False, False)
    assert rebuild is True
    tar = tarfile.open(fileobj=io.BytesIO(next(v for k, v in nas.files.items() if k.endswith(".tar"))))
    assert "requirements.txt" in tar.getnames() and "Dockerfile" in tar.getnames() and "docker-compose.yml" not in tar.getnames()
    ns.step_container(nas, "/volume1/docker", False, restart=True, rebuild=True)
    assert any(" up -d --build" in c for c in nas.cmds) and not any(c == "docker restart forest-server" for c in nas.cmds)


def test_update_only_restarts_when_requirements_same():
    nas = FakeNas()
    nas.container = True
    same = {"requirements.txt": (ns.PKG / "requirements.txt").read_text("utf-8"), "Dockerfile": (ns.PKG / "Dockerfile").read_text("utf-8")}
    orig = nas.run

    def run(cmd, **kw):
        m = re.match(r"cat (\S+)/forest/(requirements\.txt|Dockerfile) 2>/dev/null", cmd)
        if m:
            return same[m.group(2)]
        if "test -f" in cmd and "docker-compose.yml" in cmd:
            return "y"
        return orig(cmd, **kw)
    nas.run = run
    assert ns.step_files(nas, "/volume1/docker", "/volume1/산림사업", False, False) is False
    ns.step_container(nas, "/volume1/docker", False, restart=True, rebuild=False)
    assert "docker restart forest-server" in nas.cmds and not any(" up -d --build" in c for c in nas.cmds)
