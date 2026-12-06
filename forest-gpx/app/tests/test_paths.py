"""프로그램 폴더: 예전 이름(~/경계목, ~/.boundary_mark) → 새 이름(~/산림사업 통합, ~/.산림사업 통합)"""
from boundary_mark import paths


def _clear(monkeypatch):
    for k in ("FOREST_HOME", "BOUNDARY_MARK_HOME", "FOREST_CONF"):
        monkeypatch.delenv(k, raising=False)


def test_new_install_uses_program_name(tmp_path, monkeypatch):
    _clear(monkeypatch)
    data, conf = paths.resolve(tmp_path)
    assert data == tmp_path / "산림사업 통합"
    assert conf == tmp_path / ".산림사업 통합"


def test_old_folders_are_moved(tmp_path, monkeypatch):
    _clear(monkeypatch)
    (tmp_path / "경계목" / "작업").mkdir(parents=True)
    (tmp_path / ".boundary_mark").mkdir()
    (tmp_path / ".boundary_mark" / "vworld.key").write_text("k")
    data, conf = paths.resolve(tmp_path)
    assert data == tmp_path / "산림사업 통합" and (data / "작업").is_dir()
    assert (conf / "vworld.key").read_text() == "k"
    assert not (tmp_path / "경계목").exists() and not (tmp_path / ".boundary_mark").exists()


def test_no_migrate_keeps_old(tmp_path, monkeypatch):
    _clear(monkeypatch)
    (tmp_path / "경계목").mkdir()
    data, _ = paths.resolve(tmp_path, migrate=False)
    assert data == tmp_path / "경계목"


def test_both_exist_prefers_new(tmp_path, monkeypatch):
    _clear(monkeypatch)
    (tmp_path / "경계목").mkdir()
    (tmp_path / "산림사업 통합").mkdir()
    data, _ = paths.resolve(tmp_path)
    assert data == tmp_path / "산림사업 통합" and (tmp_path / "경계목").exists()


def test_move_failure_falls_back(tmp_path, monkeypatch):
    _clear(monkeypatch)
    (tmp_path / "경계목").mkdir()

    def boom(self, target):
        raise PermissionError("사용 중")
    monkeypatch.setattr(paths.Path, "rename", boom)
    data, _ = paths.resolve(tmp_path)
    assert data == tmp_path / "경계목"
