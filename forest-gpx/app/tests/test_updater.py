"""앱 안 업데이트: 릴리스 목록에서 새 버전 고르기, 받아서 설치기 실행."""
import json
import time

from boundary_mark import __version__
from boundary_mark import sigcheck as S
from boundary_mark import updater as U

TEST_SK = bytes(range(32))  # 시험용 키 (진짜 키 아님)


def rels(tmp_path, sig="good"):
    exe = tmp_path / "ForestSuite-Setup-9.9.9.exe"
    exe.write_bytes(b"MZ" + b"x" * 5000)
    sig_text = S.sign_file(exe, TEST_SK.hex()) if sig == "good" else "00" * 64
    sig_asset = [] if sig == "none" else [{"name": "ForestSuite-Setup-9.9.9.exe.sig", "browser_download_url": "sig://x", "size": 129}]
    data = [
        {"tag_name": "forest-suite-v1.0.0", "assets": [{"name": "a.exe", "browser_download_url": "file:///nope", "size": 1}]},
        {"tag_name": "forest-suite-v9.9.9", "published_at": "2026-12-04T00:00:00Z", "body": "새 기능",
         "assets": [{"name": "ForestSuite-Setup-9.9.9.exe", "browser_download_url": exe.as_uri(), "size": 5002}] + sig_asset},
        {"tag_name": "forest-suite-v10.0.0", "prerelease": True, "assets": [{"name": "b.exe", "browser_download_url": "x", "size": 1}]},
        {"tag_name": "other-v99", "assets": [{"name": "c.exe", "browser_download_url": "x", "size": 1}]},
        {"tag_name": "forest-suite-v9.10.0", "assets": []},  # 설치 파일 없음 → 건너뜀
    ]
    return lambda url: sig_text.encode() if url.startswith("sig://") else json.dumps(data).encode()


def test_latest_and_check(tmp_path):
    f = rels(tmp_path)
    r = U.latest(f)
    assert r["version"] == "9.9.9" and r["published"] == "2026-12-04"
    c = U.check(f)
    assert c["ok"] and c["newer"] and c["latest"] == "9.9.9" and c["current"] == __version__
    assert U._ver("1.10.0") > U._ver("1.9.9")


def test_check_offline():
    def boom(url):
        raise OSError("인터넷 없음")
    c = U.check(boom)
    assert c["ok"] is False and "확인하지 못했습니다" in c["error"]


def _wait():
    for _ in range(200):
        if not U.STATE["busy"]:
            break
        time.sleep(0.02)


def test_install_downloads_and_launches(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PUBLIC_KEY", S.public_key(TEST_SK).hex())
    got = []
    U.start_install(fetch=rels(tmp_path), launch=got.append)
    _wait()
    assert not U.STATE["error"], U.STATE["error"]
    args = got[0]
    assert args[1:] == ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1"]
    from pathlib import Path
    assert Path(args[0]).read_bytes()[:2] == b"MZ" and Path(args[0]).stat().st_size == 5002
    assert Path(args[0]).parent != Path(tmp_path)  # 매번 새 폴더에 받음


def test_install_refuses_bad_or_missing_signature(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "PUBLIC_KEY", S.public_key(TEST_SK).hex())
    for kind, word in (("bad", "서명이 맞지 않아"), ("none", "서명 파일이 없어")):
        got = []
        U.start_install(fetch=rels(tmp_path, kind), launch=got.append)
        _wait()
        assert not got and word in U.STATE["error"]


def test_real_public_key_rejects_test_signature(tmp_path):
    f = tmp_path / "a.exe"
    f.write_bytes(b"MZ")
    assert not S.verify_file(f, S.sign_file(f, TEST_SK.hex()))
    assert len(S.PUBLIC_KEY) == 64


def test_ed25519_rfc8032_vector():
    # RFC 8032 7.1 TEST 1 (빈 메시지)
    sk = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    pk = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    sig = bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    assert S.public_key(sk) == pk and S.sign(sk, b"") == sig
    assert S.verify(pk, b"", sig) and not S.verify(pk, b"x", sig)
