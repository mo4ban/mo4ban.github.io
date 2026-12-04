"""앱 안 업데이트: 릴리스 목록에서 새 버전 고르기, 받아서 설치기 실행."""
import json
import time

from boundary_mark import __version__
from boundary_mark import updater as U


def rels(tmp_path):
    exe = tmp_path / "ForestSuite-Setup-9.9.9.exe"
    exe.write_bytes(b"MZ" + b"x" * 5000)
    data = [
        {"tag_name": "forest-suite-v1.0.0", "assets": [{"name": "a.exe", "browser_download_url": "file:///nope", "size": 1}]},
        {"tag_name": "forest-suite-v9.9.9", "published_at": "2026-12-04T00:00:00Z", "body": "새 기능",
         "assets": [{"name": "ForestSuite-Setup-9.9.9.exe", "browser_download_url": exe.as_uri(), "size": 5002}]},
        {"tag_name": "forest-suite-v10.0.0", "prerelease": True, "assets": [{"name": "b.exe", "browser_download_url": "x", "size": 1}]},
        {"tag_name": "other-v99", "assets": [{"name": "c.exe", "browser_download_url": "x", "size": 1}]},
        {"tag_name": "forest-suite-v9.10.0", "assets": []},  # 설치 파일 없음 → 건너뜀
    ]
    return lambda url: json.dumps(data).encode()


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


def test_install_downloads_and_launches(tmp_path):
    got = []
    U.start_install(fetch=rels(tmp_path), launch=got.append)
    for _ in range(100):
        if not U.STATE["busy"]:
            break
        time.sleep(0.02)
    assert not U.STATE["error"], U.STATE["error"]
    args = got[0]
    assert args[1:] == ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1"]
    from pathlib import Path
    assert Path(args[0]).read_bytes()[:2] == b"MZ" and Path(args[0]).stat().st_size == 5002
