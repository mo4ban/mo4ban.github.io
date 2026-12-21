"""산림사업 서버 NAS 자동 설치·업데이트 (회사 PC 에서 실행)

사람은 뜨는 창에 DSM 관리자 로그인만 하면 나머지를 한다. 비밀번호는 창에서만 받고 화면·로그·파일에 남기지 않는다.

    python nas_setup.py check   --lan 192.168.0.10          아무것도 바꾸지 않고 지금 상태만
    python nas_setup.py install --lan 192.168.0.10          처음 설치 (이미 된 단계는 건너뜀)
    python nas_setup.py update  --lan 192.168.0.10          서버 프로그램(app)만 바꾸고 재시작·확인

이미 돌고 있는 준공사진 서버(5443→8765) 설정을 본떠서 같은 모양으로 5444→8766 을 만든다
(그래서 이 NAS 의 DSM 버전에 맞는 설정이 그대로 나온다). 준공사진 서버는 읽기만 하고 바꾸지 않는다.

필요: Python 3.10+, `pip install paramiko`. DSM 관리자(administrators 그룹) 계정.
SSH 가 꺼져 있으면 잠깐 켰다가 끝나면 다시 끈다.
"""
from __future__ import annotations

import argparse
import copy
import io
import json
import os
import re
import shlex
import socket
import ssl
import sys
import tarfile
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
PKG = HERE.parent  # Dockerfile · docker-compose.yml · app/ 가 있는 폴더
NAME = "산림사업 서버"
SHARE = "산림사업"
PORT_OUT, PORT_IN = 5444, 8766          # 바깥 HTTPS · NAS 안
JK_OUT, JK_IN = 5443, 8765              # 본뜰 준공사진 서버
TASK_NAME = "산림사업 서버 권한 이어받기"
PATHS = "export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/syno/bin:/usr/syno/sbin; "
ACL_SCRIPT = r'''Q={docker}/forest/state/acl_queue.txt
R={share}
[ -s "$Q" ] || exit 0
W="$Q.work.$$"
mv "$Q" "$W" || exit 0
sleep 2
RR=$(realpath "$R") || exit 0
sort -u "$W" | while IFS= read -r p; do
  case "$p" in ""|/*|..|../*|*/..|*/../*) continue ;; esac
  f="$R/$p"
  [ -e "$f" ] && [ ! -L "$f" ] || continue
  case "$(realpath "$f")" in "$RR"/*) /usr/syno/bin/synoacltool -enforce-inherit "$f" ;; esac
done
rm -f "$W"
'''


def say(msg: str) -> None:
    print(msg, flush=True)


def ok(msg):
    say("  ✓ " + msg)


def warn(msg):
    say("  ! " + msg)


class Stop(RuntimeError):
    pass


# ============================== 로그인 창 ==============================
def ask_window(title: str, fields: list[tuple[str, bool]], note: str = "") -> list[str] | None:
    """작은 입력 창. fields: (이름, 비밀글?) → 값들 (취소하면 None). 창이 안 되면 터미널에서 묻는다."""
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception:  # noqa: BLE001 — 화면 없는 환경
        import getpass
        if not sys.stdin.isatty():
            raise Stop("입력 창을 띄울 수 없습니다. 이 스크립트는 회사 PC 화면에서 실행해야 합니다.")
        return [(getpass.getpass if secret else input)(label + ": ") for label, secret in fields]
    root.title(title)
    root.attributes("-topmost", True)
    root.resizable(False, False)
    out: list[str] | None = None
    frm = tk.Frame(root, padx=18, pady=14)
    frm.pack()
    tk.Label(frm, text=title, font=("Malgun Gothic", 12, "bold")).grid(row=0, column=0, columnspan=2, sticky="w")
    if note:
        tk.Label(frm, text=note, justify="left", fg="#4C5A52", wraplength=360).grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 8))
    ents = []
    for i, (label, secret) in enumerate(fields):
        tk.Label(frm, text=label).grid(row=i + 2, column=0, sticky="w", pady=3)
        e = tk.Entry(frm, width=30, show="●" if secret else "")
        e.grid(row=i + 2, column=1, pady=3)
        ents.append(e)

    def done(_=None):
        nonlocal out
        out = [e.get() for e in ents]
        root.destroy()
    btns = tk.Frame(frm)
    btns.grid(row=len(fields) + 2, column=0, columnspan=2, sticky="e", pady=(10, 0))
    tk.Button(btns, text="취소", command=root.destroy, width=8).pack(side="right", padx=(6, 0))
    tk.Button(btns, text="확인", command=done, width=8).pack(side="right")
    root.bind("<Return>", done)
    ents[0].focus_force()
    root.lift()
    root.mainloop()
    return out


def show_window(title: str, text: str) -> None:
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        r.attributes("-topmost", True)
        messagebox.showinfo(title, text, parent=r)
        r.destroy()
    except Exception:  # noqa: BLE001
        say(text)


# ============================== DSM 웹 API (HTTPS, SSH 켜기용) ==============================
class Dsm:
    def __init__(self, lan: str, domain: str, port: int):
        self.lan, self.domain, self.port, self.sid = lan, domain, port, None
        self.ctx = ssl.create_default_context()

    def _get(self, params: dict) -> dict:
        url = f"https://{self.lan}:{self.port}/webapi/entry.cgi?" + urllib.parse.urlencode(params)
        # 회사 안(LAN IP)으로 붙되, 인증서는 myds 주소 이름으로 확인 (검사 끄지 않음)
        conn = _https_conn(self.lan, self.port, self.domain, self.ctx)
        conn.request("GET", url[url.index("/webapi"):])
        r = conn.getresponse()
        return json.loads(r.read() or b"{}")

    def login(self, user: str, pw: str, otp: str = "") -> dict:
        p = {"api": "SYNO.API.Auth", "version": 6, "method": "login", "account": user, "passwd": pw,
             "session": "forest_setup", "format": "sid"}
        if otp:
            p["otp_code"] = otp
        r = self._get(p)
        if r.get("success"):
            self.sid = r["data"]["sid"]
        return r

    def call(self, api: str, method: str, version: int, **kw) -> dict:
        p = {"api": api, "method": method, "version": version, "_sid": self.sid}
        p.update({k: (json.dumps(v) if isinstance(v, (dict, list, bool)) else v) for k, v in kw.items()})
        return self._get(p)

    def logout(self):
        if self.sid:
            try:
                self._get({"api": "SYNO.API.Auth", "version": 6, "method": "logout", "session": "forest_setup", "_sid": self.sid})
            except Exception:  # noqa: BLE001
                pass


def _https_conn(host: str, port: int, sni: str, ctx: ssl.SSLContext, timeout=20):
    import http.client

    class C(http.client.HTTPSConnection):
        def connect(self):
            sock = socket.create_connection((host, port), timeout)
            self.sock = ctx.wrap_socket(sock, server_hostname=sni)
    return C(host, port, timeout=timeout, context=ctx)


def https_json(host: str, port: int, sni: str, method: str, path: str, body=None, token=None):
    conn = _https_conn(host, port, sni, ssl.create_default_context())
    h = {"Content-Type": "application/json", "Host": f"{sni}:{port}"}
    if token:
        h["Authorization"] = "Bearer " + token
    conn.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=h)
    r = conn.getresponse()
    data = r.read()
    try:
        return r.status, json.loads(data or b"null")
    except ValueError:
        return r.status, data.decode("utf-8", "replace")[:300]


# ============================== SSH ==============================
class Nas:
    def __init__(self, lan: str, user: str, pw: str, port: int = 22):
        try:
            import paramiko
        except ImportError:
            raise Stop("paramiko 가 없습니다: pip install paramiko")
        self.pw = pw
        self.c = paramiko.SSHClient()
        self.c.set_missing_host_key_policy(paramiko.AutoAddPolicy())  # 회사 안 LAN 주소, 처음 한 번
        self.c.connect(lan, port=port, username=user, password=pw, timeout=20, allow_agent=False, look_for_keys=False)
        fp = self.c.get_transport().get_remote_server_key().get_fingerprint().hex()
        ok(f"NAS SSH 연결 ({lan}:{port}, 호스트 키 {fp[:16]}…)")

    def run(self, cmd: str, sudo: bool = True, data: bytes | None = None, check: bool = True, timeout: int = 900) -> str:
        full = PATHS + cmd
        if sudo:
            full = "sudo -S -p '' sh -c " + shlex.quote(full)
        stdin, stdout, stderr = self.c.exec_command(full, timeout=timeout)
        if sudo:
            stdin.write(self.pw + "\n")
            stdin.flush()
        if data is not None:
            stdin.write(data)
            stdin.flush()
        stdin.channel.shutdown_write()
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        code = stdout.channel.recv_exit_status()
        if check and code != 0:
            raise Stop(f"NAS 명령 실패 ({code}): {cmd[:120]}\n{(err or out).strip()[:800]}")
        return out

    def put(self, data: bytes, path: str):
        # 관리자 권한 없이 /tmp 에 먼저 → 나중에 sudo 로 옮김 (sudo 비밀번호와 파일 내용이 섞이지 않게)
        self.run(f"cat > {shlex.quote(path)}", sudo=False, data=data)

    def api(self, api: str, method: str, version: int, **kw) -> dict:
        args = " ".join(f"{k}={shlex.quote(json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list, bool)) else str(v))}"
                        for k, v in kw.items())
        out = self.run(f"synowebapi --exec api={api} method={method} version={version} {args}", check=False)
        return parse_api(out)

    def close(self):
        self.c.close()


def parse_api(out: str) -> dict:
    """synowebapi 출력에서 JSON 부분만"""
    i = out.find("{")
    if i < 0:
        return {"success": False, "raw": out[-300:]}
    try:
        return json.JSONDecoder().raw_decode(out[i:])[0]
    except ValueError:
        return {"success": False, "raw": out[-300:]}


def parse_share(out: str) -> dict:
    """synoshare --get 출력 → {Name, Path, RW list, …}"""
    return {m.group(1).strip(" ."): m.group(2) for m in re.finditer(r"^\s*([^\[\n]+?)\s*\.*\[(.*)\]\s*$", out, re.M)}


# ============================== 단계 ==============================
def find_volume_paths(nas: Nas) -> tuple[str, str]:
    """docker 공유 폴더 경로, 산림사업 공유 폴더 경로 (없으면 만들 자리)"""
    d = parse_share(nas.run("synoshare --get docker", check=False))
    docker = d.get("Path")
    if not docker:
        raise Stop("docker 공유 폴더가 없습니다 (Container Manager 가 설치돼 있나요?)")
    s = parse_share(nas.run(f"synoshare --get {SHARE}", check=False)).get("Path")
    if not s:
        jk = parse_share(nas.run("synoshare --get 준공사진", check=False)).get("Path")
        vol = (jk or docker).split("/")[1]
        s = f"/{vol}/{SHARE}"
    return docker, s


def step_share(nas: Nas, share_path: str, dry: bool):
    if parse_share(nas.run(f"synoshare --get {SHARE}", check=False)).get("Path"):
        return ok(f"공유 폴더 '{SHARE}' 있음 ({share_path})")
    tpl = parse_share(nas.run("synoshare --get 준공사진", check=False))
    rw = tpl.get("RW list") or "@administrators,@users"
    ro = tpl.get("RO list") or ""
    if dry:
        return warn(f"공유 폴더 '{SHARE}' 없음 → 만들 예정 (읽기/쓰기: {rw})")
    nas.run(f"synoshare --add {SHARE} {shlex.quote('산림사업 통합 사업 파일')} {shlex.quote(share_path)} '' "
            f"{shlex.quote(rw)} {shlex.quote(ro)} 1 0")
    if not parse_share(nas.run(f"synoshare --get {SHARE}", check=False)).get("Path"):
        raise Stop("공유 폴더를 만들지 못했습니다")
    ok(f"공유 폴더 '{SHARE}' 만듦 (준공사진과 같은 권한: {rw})")


def compose_for(docker: str, share: str) -> bytes:
    y = (PKG / "docker-compose.yml").read_text("utf-8")
    y = y.replace("/volume1/docker", docker).replace("/volume1/산림사업", share)
    return y.encode("utf-8")


def suite_dir() -> Path | None:
    """PC 계산 코드(forest_suite): 서버 zip 안이면 app/forest_suite, 저장소면 ../app/forest_suite"""
    for d in (PKG / "app" / "forest_suite", PKG.parent / "app" / "forest_suite"):
        if (d / "__init__.py").is_file():
            return d
    return None


def suite_files() -> list[Path]:
    d = suite_dir()
    if not d:
        return []
    return [f for f in sorted(d.rglob("*")) if f.is_file() and "__pycache__" not in f.parts and f.suffix in (".py", ".json")]


def build_tar(docker: str, share: str, full: bool, image: bool = False) -> bytes:
    """full: 처음 설치(전부), 아니면 app·README·tools 만 (docker-compose.yml·state 는 그대로).
    image: 라이브러리 목록이 바뀐 업데이트 → Dockerfile·requirements.txt 도 (이미지 다시 만들기)"""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        def add_bytes(name, data):
            ti = tarfile.TarInfo(name)
            ti.size, ti.mtime, ti.mode = len(data), int(time.time()), 0o644
            t.addfile(ti, io.BytesIO(data))

        def add_dir(name):
            ti = tarfile.TarInfo(name)
            ti.type, ti.mode, ti.mtime = tarfile.DIRTYPE, 0o755, int(time.time())
            t.addfile(ti)
        app_files = [f for f in sorted((PKG / "app").rglob("*")) if f.is_file() and "__pycache__" not in f.parts
                     and "forest_suite" not in f.relative_to(PKG / "app").parts[:1]
                     and (f.suffix == ".py" or "m" in f.relative_to(PKG / "app").parts[:1])]  # 프로그램 + 관리자 휴대폰 화면(app/m)
        for d in sorted({f.parent for f in app_files} - {PKG / "app"}):  # 하위 폴더(app/m 등)도 만들어지게
            add_dir("app/" + d.relative_to(PKG / "app").as_posix())
        for f in app_files:
            add_bytes("app/" + f.relative_to(PKG / "app").as_posix(), f.read_bytes())
        sf = suite_files()  # 폰 웹 필지·사업분석·입찰 계산 (PC 프로그램과 같은 코드)
        if sf:
            base = suite_dir()
            for d in sorted({f.parent for f in sf}):
                add_dir("app/forest_suite" + ("/" + d.relative_to(base).as_posix() if d != base else ""))
            for f in sf:
                add_bytes("app/forest_suite/" + f.relative_to(base).as_posix(), f.read_bytes())
        for f in sorted(HERE.glob("*.py")):
            add_bytes("tools/" + f.name, f.read_bytes())
        add_bytes("README.md", (PKG / "README.md").read_bytes())
        if full or image:
            add_bytes("Dockerfile", (PKG / "Dockerfile").read_bytes())
            add_bytes("requirements.txt", (PKG / "requirements.txt").read_bytes())
        if full:
            add_bytes("docker-compose.yml", compose_for(docker, share))
    return buf.getvalue()


def local_version() -> str:
    m = re.search(r'VERSION\s*=\s*"([^"]+)"', (PKG / "app" / "config.py").read_text("utf-8"))
    return m.group(1) if m else "?"


def image_changed(nas: Nas, base: str) -> bool:
    """NAS 의 Dockerfile·requirements.txt 가 이 버전과 다르면 이미지를 다시 만들어야 함 (새 라이브러리)"""
    for name in ("requirements.txt", "Dockerfile"):
        there = nas.run(f"cat {base}/{name} 2>/dev/null || true", check=False)
        if there.replace("\r\n", "\n").strip() != (PKG / name).read_text("utf-8").replace("\r\n", "\n").strip():
            return True
    return False


def step_files(nas: Nas, docker: str, share: str, full: bool, dry: bool) -> bool:
    """서버 파일 올리기. 돌려주는 값: 이미지를 다시 만들어야 하는지"""
    base = f"{docker}/forest"
    exists = nas.run(f"test -f {base}/docker-compose.yml && echo y || true").strip() == "y"
    full = full and not exists
    image = exists and image_changed(nas, base)
    if dry:
        warn(f"{base} 에 {'전체 파일' if full else 'app 폴더'}를 올릴 예정 (서버 {local_version()})"
             + (" · 새 라이브러리가 있어 이미지를 다시 만듦 (몇 분)" if image else ""))
        return image
    tmp = f"/tmp/forest_{uuid.uuid4().hex[:8]}.tar"
    nas.put(build_tar(docker, share, full, image=image), tmp)
    nas.run(f"mkdir -p {base}/state {base}/app && "
            f"(test -d {base}/app.old && rm -rf {base}/app.old; cp -a {base}/app {base}/app.old) && "
            f"rm -rf {base}/app/* && tar -xf {tmp} -C {base} && rm -f {tmp}")
    ok(f"파일 올림 → {base} ({'처음 설치' if full else 'app 교체, 예전 것은 app.old'}"
       + (", Dockerfile·requirements.txt 새로" if image else "") + ")")
    return image


def docker_cmd(nas: Nas) -> str:
    if nas.run("docker compose version >/dev/null 2>&1 && echo y || true").strip() == "y":
        return "docker compose"
    if nas.run("command -v docker-compose >/dev/null 2>&1 && echo y || true").strip() == "y":
        return "docker-compose"
    raise Stop("docker 명령을 찾지 못했습니다 (Container Manager 설치 확인)")


def step_container(nas: Nas, docker: str, dry: bool, restart: bool, rebuild: bool = False):
    running = nas.run("docker ps --filter name=^forest-server$ --format '{{.Status}}' 2>/dev/null || true").strip()
    if dry:
        return (ok if running else warn)(f"컨테이너 forest-server: {running or '없음 → 만들 예정'}"
                                         + (" · 이미지 다시 만들 예정" if running and rebuild else ""))
    if running and rebuild:
        say("  … 새 라이브러리로 이미지 다시 만드는 중 (몇 분, 그동안 폰 웹·근로자 앱이 잠깐 끊김)")
        nas.run(f"cd {docker}/forest && {docker_cmd(nas)} -p forest up -d --build", timeout=1800)
        ok("이미지 다시 만들고 컨테이너 새로 시작")
    elif running and restart:
        nas.run("docker restart forest-server")
        ok("컨테이너 재시작")
    elif not running:
        say("  … 이미지 만드는 중 (처음엔 몇 분)")
        nas.run(f"cd {docker}/forest && {docker_cmd(nas)} -p forest up -d --build", timeout=1800)
        ok("컨테이너 시작 (Container Manager → 컨테이너 에 forest-server 로 보임)")
    for _ in range(45):
        out = nas.run(f"curl -fsS http://127.0.0.1:{PORT_IN}/api/health || true").strip()
        if out.startswith("{"):
            h = json.loads(out)
            if h.get("name") != NAME:
                raise Stop(f"{PORT_IN} 포트에 다른 프로그램이 있습니다: {out[:120]}")
            ok(f"NAS 안 서버 응답: {h.get('name')} {h.get('version')}")
            break
        time.sleep(2)
    else:
        raise Stop("서버가 응답하지 않습니다. 로그:\n" + nas.run("docker logs --tail 60 forest-server 2>&1 || true"))
    log = nas.run("docker logs --tail 200 forest-server 2>&1 || true")
    bad = [ln for ln in log.splitlines() if re.search(r"Traceback|ERROR|Error:", ln)]
    (warn if bad else ok)("로그 " + ("오류 있음:\n    " + "\n    ".join(bad[-8:]) if bad else "오류 없음"))


def proxy_entries(nas: Nas) -> list[dict]:
    r = nas.api("SYNO.Core.AppPortal.ReverseProxy", "list", 1)
    if not r.get("success"):
        raise Stop(f"역방향 프록시 목록을 못 읽었습니다: {r}")
    return r["data"].get("entries", [])


def clone_proxy(tpl: dict | None, domain: str) -> dict:
    """준공사진 항목을 본떠 5444→8766 (머리글·HSTS·시간 제한 등은 그대로)"""
    e = copy.deepcopy(tpl) if tpl else {
        "backend": {"fqdn": "localhost", "port": PORT_IN, "protocol": 0},
        "frontend": {"acl": None, "fqdn": domain, "port": PORT_OUT, "protocol": 1, "https": {"hsts": True}},
        "customize_headers": [{"name": "X-Forwarded-For", "value": "$proxy_add_x_forwarded_for"}],
        "proxy_connect_timeout": 60, "proxy_read_timeout": 300, "proxy_send_timeout": 300,
        "proxy_http_version": 1, "proxy_intercept_errors": False}
    for k in ("UUID", "_key", "uuid", "id"):
        e.pop(k, None)
    e["description"] = "forest (산림사업 서버)"
    e["backend"].update({"fqdn": "localhost", "port": PORT_IN, "protocol": 0})
    e["frontend"].update({"port": PORT_OUT, "protocol": 1})
    e["frontend"]["fqdn"] = e["frontend"].get("fqdn") or domain
    hs = e.setdefault("customize_headers", []) or []
    if not any(h.get("name", "").lower() == "x-forwarded-for" for h in hs):
        hs.append({"name": "X-Forwarded-For", "value": "$proxy_add_x_forwarded_for"})
    e["customize_headers"] = hs
    return e


def step_proxy(nas: Nas, domain: str, dry: bool) -> dict:
    es = proxy_entries(nas)
    mine = [e for e in es if (e.get("frontend") or {}).get("port") == PORT_OUT]
    if mine:
        b = mine[0].get("backend") or {}
        if b.get("port") != PORT_IN:
            raise Stop(f"5444 역방향 프록시가 이미 다른 곳({b})으로 가고 있습니다. 직접 확인이 필요합니다.")
        ok(f"역방향 프록시 5444 → localhost:{PORT_IN} 있음")
        return mine[0]
    tpl = next((e for e in es if (e.get("backend") or {}).get("port") == JK_IN or (e.get("frontend") or {}).get("port") == JK_OUT), None)
    e = clone_proxy(tpl, domain)
    if dry:
        warn(f"역방향 프록시 5444 없음 → {'준공사진(5443) 항목을 본떠' if tpl else '기본값으로'} 만들 예정 ({e['frontend']['fqdn']})")
        return {}
    r = nas.api("SYNO.Core.AppPortal.ReverseProxy", "create", 1, entry=e)
    if not r.get("success"):
        raise Stop(f"역방향 프록시를 만들지 못했습니다: {r}")
    mine = [x for x in proxy_entries(nas) if (x.get("frontend") or {}).get("port") == PORT_OUT]
    if not mine:
        raise Stop("역방향 프록시를 만들었다고 했지만 목록에 없습니다")
    ok(f"역방향 프록시 만듦: https://{e['frontend']['fqdn']}:{PORT_OUT} → localhost:{PORT_IN} (준공사진 항목 본뜸)")
    return mine[0]


def step_cert(nas: Nas, entry: dict, dry: bool):
    r = nas.api("SYNO.Core.Certificate.CRT", "list", 1)
    if not r.get("success"):
        return warn(f"인증서 목록을 못 읽었습니다 (확인 필요): {r}")
    certs = r["data"].get("certificates", [])

    def svc(match):
        for c in certs:
            for s in c.get("services", []):
                if match(s):
                    return c, s
        return None, None
    def is_port(p):
        def m(s):
            if str(s.get("display_name", "")).endswith(f":{p}"):
                return True
            return p == PORT_OUT and bool(entry.get("UUID")) and s.get("service") == entry.get("UUID")
        return m
    jc, _ = svc(is_port(JK_OUT))
    mc, ms = svc(is_port(PORT_OUT))
    want = jc or next((c for c in certs if c.get("is_default")), None)
    if not ms:
        return warn("5444 항목의 인증서 칸을 찾지 못했습니다 (기본 인증서를 씀 — 아래 HTTPS 확인 결과를 보세요)")
    if want and mc and want.get("id") == mc.get("id"):
        return ok(f"인증서: {want.get('desc') or (want.get('subject') or {}).get('common_name')} (준공사진과 같음)")
    if dry:
        return warn("5444 인증서를 준공사진과 같은 것으로 바꿀 예정")
    r = nas.api("SYNO.Core.Certificate.Service", "set", 1,
                settings=[{"service": ms, "old_id": mc.get("id") if mc else "", "id": want.get("id")}])
    (ok if r.get("success") else warn)("인증서 지정 " + ("완료" if r.get("success") else f"실패: {r}"))


def strip_key(obj, key: str) -> bool:
    """중첩된 dict 에서 key 를 모두 뺌. 뺀 게 있으면 True"""
    hit = False
    if isinstance(obj, dict):
        if key in obj:
            obj.pop(key)
            hit = True
        for v in obj.values():
            hit = strip_key(v, key) or hit
    return hit


def create_task(nas: Nas, tasks: list, script: str) -> bool:
    """준공사진 권한 작업을 본떠 작업 스케줄러에 만들기. DSM 이 '<칸> not supported' 로 거부하면 그 칸을 빼고 다시"""
    tpl = None
    for t in tasks:
        if t.get("owner") == "root" and t.get("type") in ("script", "user_script"):
            g = nas.api("SYNO.Core.TaskScheduler", "get", 3, id=t["id"])
            sc = json.dumps(g.get("data") or {}, ensure_ascii=False)
            if g.get("success") and ("docker/junkong" in sc or "acl_queue" in sc):
                tpl = g["data"]
                break
    if not tpl:
        warn("본뜰 준공사진 권한 작업을 찾지 못함")
        return False
    skip = ("id", "next_trigger_time", "action", "can_edit", "can_delete", "can_run", "real_owner", "last_work_time")
    r = {}
    for api, ver in (("SYNO.Core.TaskScheduler.Root", 4), ("SYNO.Core.TaskScheduler", 4), ("SYNO.Core.TaskScheduler", 3)):
        body = {k: copy.deepcopy(v) for k, v in tpl.items() if k not in skip}
        body["name"] = TASK_NAME
        body["extra"] = dict(body.get("extra") or {}, script=script)
        for _ in range(8):
            r = nas.api(api, "create", ver, **body)
            if r.get("success"):
                return True
            m = re.search(r"([A-Za-z_]+) not supported", json.dumps(r))
            if not (m and strip_key(body, m.group(1))):
                break
    warn(f"작업 스케줄러로 만들지 못함 ({r})")
    return False


def step_acl(nas: Nas, docker: str, share: str, dry: bool):
    script = ACL_SCRIPT.format(docker=docker, share=share)
    lst = nas.api("SYNO.Core.TaskScheduler", "list", 3, offset=0, limit=500, sort_by="name", sort_direction="ASC")
    tasks = (lst.get("data") or {}).get("tasks", []) if lst.get("success") else []
    if any(t.get("name") == TASK_NAME for t in tasks):
        return ok(f"작업 스케줄러 '{TASK_NAME}' 있음")
    has_rc = nas.run("test -x /usr/local/etc/rc.d/forest-acl.sh && echo y || true").strip() == "y"
    if dry:
        return (ok if has_rc else warn)("권한 이어받기: " + ("부팅 스크립트로 돌고 있음 → 작업 스케줄러로 옮겨 볼 예정" if has_rc
                                                        else "없음 → 만들 예정 (5분마다, root)"))
    if create_task(nas, tasks, script):
        if has_rc:  # 예전에 부팅 스크립트로 들어간 것은 정리 (작업 스케줄러가 대신함)
            nas.run("/usr/local/etc/rc.d/forest-acl.sh stop; rm -f /usr/local/etc/rc.d/forest-acl.sh", check=False)
            ok("부팅 스크립트는 멈추고 지움 (작업 스케줄러로 옮김)")
        return ok(f"작업 스케줄러 '{TASK_NAME}' 만듦 (5분마다, root — DSM 작업 스케줄러 화면에 보임)")
    if has_rc:
        return ok("권한 이어받기: 부팅 스크립트로 돌고 있음 (작업 스케줄러에는 못 넣음)")
    warn("→ 부팅 스크립트로 대신")
    # 대신: /usr/local/etc/rc.d (NAS 를 켤 때 자동 시작, 5분마다 반복)
    acl = f"{docker}/forest/state/acl_fix.sh"
    rc = ("#!/bin/sh\n# 산림사업 서버 권한 이어받기 (5분마다)\ncase \"$1\" in\n  start)\n"
          f"    (while true; do sh {acl}; sleep 300; done) >/dev/null 2>&1 &\n    echo $! > /var/run/forest-acl.pid ;;\n"
          "  stop) [ -f /var/run/forest-acl.pid ] && kill $(cat /var/run/forest-acl.pid) ;;\nesac\n")
    nas.put(script.encode(), "/tmp/forest_acl_fix.sh")
    nas.put(rc.encode(), "/tmp/forest_acl_rc.sh")
    nas.run(f"mv /tmp/forest_acl_fix.sh {acl} && chown root:root {acl} && chmod 700 {acl} && "
            "mv /tmp/forest_acl_rc.sh /usr/local/etc/rc.d/forest-acl.sh && chown root:root /usr/local/etc/rc.d/forest-acl.sh && "
            "chmod 755 /usr/local/etc/rc.d/forest-acl.sh && /usr/local/etc/rc.d/forest-acl.sh start")
    ok("권한 이어받기: 부팅 스크립트로 설치하고 시작함 (DSM 작업 스케줄러에는 안 보임)")


# ============================== 공유기 (UPnP) ==============================
def upnp_find(timeout=3) -> list[tuple[str, str]]:
    """(제어 URL, 서비스 종류) — 공유기 UPnP 가 켜져 있을 때"""
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
           "ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n\r\n").encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.settimeout(timeout)
    s.sendto(msg, ("239.255.255.250", 1900))
    locs = set()
    try:
        while True:
            data, _ = s.recvfrom(4096)
            m = re.search(rb"(?im)^location:\s*(\S+)", data)
            if m:
                locs.add(m.group(1).decode())
    except socket.timeout:
        pass
    out = []
    for loc in locs:
        try:
            xml = urllib.request.urlopen(loc, timeout=5).read()
        except OSError:
            continue
        out += upnp_services(xml, loc)
    return out


def upnp_services(xml: bytes, loc: str) -> list[tuple[str, str]]:
    root = ET.fromstring(xml)
    res = []
    for sv in root.iter():
        if not sv.tag.endswith("service"):
            continue
        st = next((c.text for c in sv if c.tag.endswith("serviceType")), "") or ""
        cu = next((c.text for c in sv if c.tag.endswith("controlURL")), "") or ""
        if "WANIPConnection" in st or "WANPPPConnection" in st:
            res.append((urllib.parse.urljoin(loc, cu), st))
    return res


def soap(url: str, st: str, action: str, args: dict) -> tuple[int, str]:
    body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{st}">' + "".join(f"<{k}>{v}</{k}>" for k, v in args.items()) +
            f"</u:{action}></s:Body></s:Envelope>").encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": 'text/xml; charset="utf-8"',
                                                          "SOAPAction": f'"{st}#{action}"'})
    try:
        r = urllib.request.urlopen(req, timeout=8)
        return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except OSError as e:
        return 0, str(e)


def mapping(url, st, port) -> dict | None:
    code, txt = soap(url, st, "GetSpecificPortMappingEntry", {"NewRemoteHost": "", "NewExternalPort": port, "NewProtocol": "TCP"})
    if code != 200:
        return None
    return {k: (re.search(rf"<{k}>([^<]*)</{k}>", txt) or [None, ""])[1] for k in ("NewInternalClient", "NewInternalPort", "NewEnabled")}


def gateway_hint() -> str:
    if os.name == "nt":
        try:
            import subprocess
            out = subprocess.run(["ipconfig"], capture_output=True, text=True, encoding="cp949", errors="replace").stdout
            m = re.findall(r"(?:Default Gateway|기본 게이트웨이)[ .]*:\s*([\d.]+)", out)
            if m:
                return "http://" + m[-1]
        except OSError:
            pass
    return "http://192.168.0.1 (ipTIME 기본값)"


def step_router(lan: str, dry: bool):
    svcs = upnp_find()
    if not svcs:
        warn("공유기 UPnP 를 찾지 못했습니다 → 공유기 관리 화면에서 직접 추가 필요")
        return say(f"    공유기 관리 주소: {gateway_hint()} — 포트포워드: 외부 {PORT_OUT}/TCP → {lan}:{PORT_OUT} "
                   f"(준공사진 {JK_OUT} 규칙과 같은 모양)")
    url, st = svcs[0]
    cur = mapping(url, st, PORT_OUT)
    jk = mapping(url, st, JK_OUT)
    if cur and cur["NewInternalClient"] == lan:
        return ok(f"공유기 {PORT_OUT} → {lan} 열려 있음 (UPnP)")
    if cur:
        raise Stop(f"공유기 {PORT_OUT} 포트가 다른 기기({cur['NewInternalClient']})로 가 있습니다. 직접 확인 필요")
    if dry:
        return warn(f"공유기 {PORT_OUT} 닫힘 → UPnP 로 열 예정" + ("" if jk else f" (준공사진 {JK_OUT} 은 UPnP 목록에 없음: 공유기에 고정 규칙으로 돼 있을 수 있음)"))
    code, txt = soap(url, st, "AddPortMapping", {
        "NewRemoteHost": "", "NewExternalPort": PORT_OUT, "NewProtocol": "TCP", "NewInternalPort": PORT_OUT,
        "NewInternalClient": lan, "NewEnabled": 1, "NewPortMappingDescription": "forest-server", "NewLeaseDuration": 0})
    if code == 200 and mapping(url, st, PORT_OUT):
        ok(f"공유기 {PORT_OUT} → {lan}:{PORT_OUT} 열었음 (UPnP)")
        if not jk:
            warn(f"준공사진 {JK_OUT} 은 공유기 고정 규칙이라, UPnP 규칙은 공유기를 껐다 켜면 사라질 수 있습니다. "
                 f"공유기 관리({gateway_hint()})에 같은 고정 규칙을 넣어 두는 것을 권장")
    else:
        warn(f"UPnP 로 열지 못함 ({code}) → 공유기 관리 화면({gateway_hint()})에서 외부 {PORT_OUT}/TCP → {lan}:{PORT_OUT}")


# ============================== 확인 · 통합 프로그램 연결 ==============================
def step_https(lan: str, domain: str):
    try:
        code, h = https_json(lan, PORT_OUT, domain, "GET", "/api/health")
        if code == 200 and isinstance(h, dict) and h.get("name") == NAME:
            ok(f"HTTPS 확인 (회사 안): https://{domain}:{PORT_OUT} → {h['name']} {h['version']}, 인증서 정상")
        else:
            warn(f"HTTPS 응답 이상: {code} {h}")
    except ssl.SSLCertVerificationError as e:
        warn(f"5444 인증서가 {domain} 와 맞지 않습니다: {e.verify_message}")
    except OSError as e:
        warn(f"회사 안에서 5444 에 연결 안 됨 ({e}) — DSM 방화벽에서 5443 처럼 5444 도 허용됐는지 확인")
    try:
        code, h = https_json(domain, PORT_OUT, domain, "GET", "/api/health")
        ok(f"바깥 주소로도 응답: https://{domain}:{PORT_OUT}") if code == 200 else warn(f"바깥 주소 응답 {code}")
    except OSError:
        say(f"    (회사 안에서는 바깥 주소 확인이 안 될 수 있음 → 휴대폰 와이파이 끄고 https://{domain}:{PORT_OUT}/api/health)")


def conf_dir() -> Path:
    new, old = Path.home() / ".산림사업 통합", Path.home() / ".boundary_mark"
    # 예전 프로그램만 설치돼 있으면 예전 폴더에 써야 새 프로그램이 처음 켤 때 키와 함께 옮김
    return old if (old.exists() and not new.exists()) else new


def step_connect(nas: Nas, lan: str, domain: str, docker: str, dry: bool):
    f = f"{docker}/forest/state/처음_관리자_비밀번호.txt"
    txt = nas.run(f"cat {shlex.quote(f)} 2>/dev/null || true")
    m = re.search(r"비밀번호:\s*(\S+)", txt)
    if not m:
        return ok("처음 관리자 비밀번호 파일 없음 (이미 바꿨음) — 통합 프로그램 '사업' 메뉴에서 각자 계정으로 연결")
    if dry:
        return warn("처음 관리자 비밀번호가 아직 그대로 → 새 비밀번호를 받아 바꾸고 이 PC 프로그램을 연결할 예정")
    first = m.group(1)
    for _ in range(3):
        v = ask_window("산림사업 서버 관리자 비밀번호 정하기",
                       [("새 비밀번호", True), ("한 번 더", True)],
                       "통합 프로그램 '사업'·'현장관리' 에서 쓰는 관리자(admin) 비밀번호입니다.\n8자 이상, 숫자와 문자를 섞어 주세요.")
        if v is None:
            return warn("비밀번호 정하기를 취소함 — 나중에 'install' 을 다시 실행하면 이 단계부터")
        if v[0] != v[1]:
            show_window("다시 입력", "두 비밀번호가 다릅니다.")
            continue
        code, r = https_json(lan, PORT_OUT, domain, "POST", "/api/login",
                             {"username": "admin", "password": first, "device": "PC " + socket.gethostname()[:40]})
        if code != 200:
            raise Stop(f"처음 비밀번호로 로그인 실패: {code} {r}")
        tok = r["token"]
        code, r2 = https_json(lan, PORT_OUT, domain, "POST", "/api/me/password", {"current": first, "new": v[0]}, tok)
        if code != 200:
            show_window("비밀번호", str((r2 or {}).get("detail") if isinstance(r2, dict) else r2))
            continue
        code, r = https_json(lan, PORT_OUT, domain, "POST", "/api/login",
                             {"username": "admin", "password": v[0], "device": "PC " + socket.gethostname()[:40]})
        _, h = https_json(lan, PORT_OUT, domain, "GET", "/api/health")
        cd = conf_dir()
        cd.mkdir(parents=True, exist_ok=True)
        cf = cd / "forest_server.json"
        cf.write_text(json.dumps({"url": f"https://{domain}:{PORT_OUT}", "token": r["token"], "user": r.get("user"),
                                  "server_version": h.get("version") if isinstance(h, dict) else None},
                                 ensure_ascii=False, indent=2), "utf-8")
        nas.run(f"rm -f {shlex.quote(f)}")
        ok(f"관리자 비밀번호 바꿈 · 이 PC 통합 프로그램 연결 저장 ({cf}) · 처음 비밀번호 파일 지움")
        return
    warn("비밀번호를 정하지 못함 — 다시 실행하세요")


# ============================== 실행 ==============================
def port_open(host: str, port: int) -> bool:
    try:
        socket.create_connection((host, port), 3).close()
        return True
    except OSError:
        return False


def guess_domain() -> str:
    for d in (Path.home() / ".산림사업 통합", Path.home() / ".boundary_mark"):
        f = d / "junkong.json"
        if f.exists():
            try:
                host = urllib.parse.urlparse(json.loads(f.read_text("utf-8")).get("url", "")).hostname
                if host:
                    return host
            except ValueError:
                pass
    return ""


def main(argv=None):
    ap = argparse.ArgumentParser(description="산림사업 서버 NAS 자동 설치")
    ap.add_argument("action", choices=["check", "install", "update"])
    ap.add_argument("--lan", required=True, help="NAS 의 회사 안 IP (예: 192.168.0.10)")
    ap.add_argument("--domain", default="", help="myds 주소 (준공사진 서버 주소에서 자동으로 찾음)")
    ap.add_argument("--dsm-port", type=int, default=5001)
    ap.add_argument("--skip-router", action="store_true")
    a = ap.parse_args(argv)
    domain = a.domain or guess_domain()
    if not domain:
        raise Stop("--domain 회사주소.myds.me 를 넣어 주세요 (준공사진 서버 주소의 호스트)")
    dry = a.action == "check"
    say(f"산림사업 서버 {local_version()} — {a.action} · NAS {a.lan} · {domain}")

    v = ask_window("시놀로지 NAS 로그인", [("DSM 아이디", False), ("비밀번호", True), ("OTP (2단계 인증 쓰면)", False)],
                   f"{a.lan} 의 DSM 관리자 계정. 비밀번호는 이 창에서만 쓰고 저장하지 않습니다.")
    if not v or not v[0] or not v[1]:
        raise Stop("로그인을 취소했습니다")
    user, pw, otp = v
    dsm = None
    ssh_was_on, ssh_port = True, 22
    if not port_open(a.lan, 22):
        # SSH 가 꺼져 있을 때만 DSM 웹 로그인으로 잠깐 켠다
        dsm = Dsm(a.lan, domain, a.dsm_port)
        try:
            r = dsm.login(user, pw, otp)
        except ssl.SSLCertVerificationError as e:
            raise Stop(f"DSM({a.lan}:{a.dsm_port}) 인증서가 {domain} 이름과 맞지 않아 멈춤 ({e.verify_message}).\n"
                       "DSM 제어판 → 터미널 및 SNMP → 'SSH 서비스 활성화' 를 한 번 켜고 다시 실행하세요.")
        except OSError as e:
            raise Stop(f"DSM({a.lan}:{a.dsm_port})에 연결 안 됨: {e}. --lan 주소와 --dsm-port 를 확인하세요")
        if not r.get("success"):
            code = (r.get("error") or {}).get("code")
            raise Stop({400: "아이디 또는 비밀번호가 틀립니다", 403: "2단계 인증(OTP) 번호가 필요합니다",
                        404: "OTP 번호가 틀립니다", 407: "이 PC 주소가 NAS 에서 차단돼 있습니다"}.get(code, f"DSM 로그인 실패 {r}"))
        ok("DSM 로그인")
        t = dsm.call("SYNO.Core.Terminal", "get", 3)
        if not t.get("success"):
            raise Stop(f"SSH 설정을 읽지 못했습니다: {t}")
        ssh_was_on, ssh_port = bool(t["data"].get("enable_ssh")), int(t["data"].get("ssh_port") or 22)
        if dsm and not ssh_was_on:
            r = dsm.call("SYNO.Core.Terminal", "set", 3, enable_ssh=True, ssh_port=ssh_port)
            if not r.get("success"):
                raise Stop(f"SSH 를 켜지 못했습니다: {r}")
            ok("SSH 잠깐 켬 (끝나면 다시 끔)")
            for _ in range(15):
                if port_open(a.lan, ssh_port):
                    break
                time.sleep(1)

    nas = None
    try:
        nas = Nas(a.lan, user, pw, ssh_port)
        if nas.run("id -u").strip() != "0":
            raise Stop("이 계정은 관리자 권한(sudo)이 없습니다")
        docker, share = find_volume_paths(nas)
        say(f"  · docker 폴더 {docker} · 사업 폴더 {share}")
        say("\n[1] 공유 폴더")
        step_share(nas, share, dry)
        say("[2] 서버 파일")
        rebuild = step_files(nas, docker, share, full=a.action == "install", dry=dry)
        say("[3] 컨테이너")
        step_container(nas, docker, dry, restart=True, rebuild=rebuild)
        if a.action != "update":
            say("[4] HTTPS 주소 (역방향 프록시 5444)")
            entry = step_proxy(nas, domain, dry)
            say("[5] 인증서")
            if entry:
                step_cert(nas, entry, dry)
            say("[6] 권한 이어받기")
            step_acl(nas, docker, share, dry)
            say("[7] 공유기")
            if a.skip_router:
                say("  (건너뜀)")
            else:
                step_router(a.lan, dry)
        say("[8] 확인")
        if not dry:
            time.sleep(2)
        step_https(a.lan, domain)
        if a.action != "update":
            say("[9] 통합 프로그램 연결")
            step_connect(nas, a.lan, domain, docker, dry)
    finally:
        if nas:
            nas.close()
        if dsm and not ssh_was_on:
            r = dsm.call("SYNO.Core.Terminal", "set", 3, enable_ssh=False, ssh_port=ssh_port)
            (ok if r.get("success") else warn)("SSH 다시 끔" if r.get("success") else f"SSH 를 다시 끄지 못함: {r}")
        if dsm:
            dsm.logout()
    say("\n끝.")


if __name__ == "__main__":
    try:
        main()
    except Stop as e:
        say("\n✗ " + str(e))
        sys.exit(2)
