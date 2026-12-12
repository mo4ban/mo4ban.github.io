"""SQLite 데이터베이스 (한 파일, WAL)"""
import faulthandler
import logging
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  display_name TEXT NOT NULL,
  pw_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'staff',      -- admin | staff
  active INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
  hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  device TEXT,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  last_used REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS login_fails (
  username TEXT NOT NULL COLLATE NOCASE,
  ip TEXT NOT NULL DEFAULT '',
  at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,                     -- UUID (PC·폰·서버가 같은 번호로 가리킴)
  name TEXT NOT NULL,
  norm TEXT NOT NULL,                      -- 비교용 이름 (띄어쓰기·괄호·기호 정리)
  year INTEGER NOT NULL,
  region TEXT NOT NULL DEFAULT '',
  client TEXT NOT NULL DEFAULT '',         -- 발주처
  start_date TEXT NOT NULL DEFAULT '',
  end_date TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '진행 중',
  memo TEXT NOT NULL DEFAULT '',
  links TEXT NOT NULL DEFAULT '{}',        -- 입찰 공고번호·준공사진 현장 id 등 (JSON)
  folder TEXT NOT NULL,                    -- <연도>/<사업명> (만들 때 정하고 바꾸지 않음)
  created_by INTEGER REFERENCES users(id),
  created_at REAL NOT NULL,
  updated_by INTEGER REFERENCES users(id),
  updated_at REAL NOT NULL,
  rev INTEGER NOT NULL,                    -- 변경 번호 (다른 PC 와 동시에 고칠 때 확인)
  deleted INTEGER NOT NULL DEFAULT 0,
  UNIQUE(folder)
);
CREATE INDEX IF NOT EXISTS projects_rev ON projects(rev);
CREATE INDEX IF NOT EXISTS projects_norm ON projects(norm);
CREATE TABLE IF NOT EXISTS project_files (
  id INTEGER PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  kind TEXT NOT NULL,
  name TEXT NOT NULL,                      -- 사업 폴더 안 <종류>/<이름>
  size INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT '',         -- 만든 기능 (경계추출·사업분석 등)
  uploaded_by INTEGER REFERENCES users(id),
  device TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL,
  deleted INTEGER NOT NULL DEFAULT 0,
  UNIQUE(project_id, kind, name)
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY,
  at REAL NOT NULL,
  user_id INTEGER,
  action TEXT NOT NULL,
  target TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT ''
);
-- ---- 근로자 GPS ----
CREATE TABLE IF NOT EXISTS workers (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  phone TEXT NOT NULL UNIQUE,              -- 숫자만 (01012345678)
  memo TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS enroll_codes (
  worker_id INTEGER PRIMARY KEY REFERENCES workers(id),  -- 근로자마다 살아 있는 코드는 하나
  code_hash TEXT NOT NULL,
  expires_at REAL NOT NULL,
  created_by INTEGER REFERENCES users(id),
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
  id INTEGER PRIMARY KEY,
  worker_id INTEGER NOT NULL REFERENCES workers(id),
  token_hash TEXT NOT NULL UNIQUE,
  model TEXT NOT NULL DEFAULT '',
  app_version TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL,
  last_seen REAL NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS assignments (
  id INTEGER PRIMARY KEY,
  worker_id INTEGER NOT NULL REFERENCES workers(id),
  project_id TEXT NOT NULL REFERENCES projects(id),
  start_date TEXT NOT NULL DEFAULT '',     -- 비면 기간 제한 없음
  end_date TEXT NOT NULL DEFAULT '',
  created_by INTEGER REFERENCES users(id),
  created_at REAL NOT NULL,
  zones TEXT NOT NULL DEFAULT '',          -- 개인 작업구역: 고른 경계 트랙 key JSON 목록 (비면 조 구역 → 없으면 전체)
  group_id INTEGER,                        -- 작업조 (없으면 NULL)
  UNIQUE(worker_id, project_id)
);
CREATE TABLE IF NOT EXISTS work_groups (    -- 작업조: 사업마다 근로자를 묶어 같은 작업구역
  id INTEGER PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  name TEXT NOT NULL,
  zones TEXT NOT NULL DEFAULT '',          -- 고른 경계 트랙 key JSON 목록 (비면 전체)
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS zone_notes (     -- 구역 메모: 관리자가 경계 트랙(구역)에 적는 글, 근로자 폰 지도에 보임 (show=1 일 때만)
  project_id TEXT NOT NULL REFERENCES projects(id),
  track_key TEXT NOT NULL,
  text TEXT NOT NULL DEFAULT '',
  show INTEGER NOT NULL DEFAULT 1,
  color TEXT NOT NULL DEFAULT '',          -- 구역 색 (#RRGGBB, 비면 노랑)
  updated_at REAL NOT NULL,
  PRIMARY KEY(project_id, track_key)
);
CREATE TABLE IF NOT EXISTS gps_sessions (
  uuid TEXT PRIMARY KEY,                   -- 폰이 만든 번호 (같은 세션을 여러 번 보내도 하나)
  worker_id INTEGER NOT NULL REFERENCES workers(id),
  device_id INTEGER REFERENCES devices(id),
  project_id TEXT REFERENCES projects(id),
  started_at INTEGER NOT NULL,             -- UTC 밀리초
  ended_at INTEGER,
  end_reason TEXT NOT NULL DEFAULT '',     -- 사용자 종료 · 10시간 자동 종료 · 앱 강제 종료 …
  app_version TEXT NOT NULL DEFAULT '',
  points INTEGER NOT NULL DEFAULT 0,
  first_t INTEGER, last_t INTEGER,         -- 받은 좌표의 처음·마지막 기록 시각
  max_seq INTEGER NOT NULL DEFAULT -1,
  received_at REAL                         -- 마지막으로 받은 때
);
CREATE INDEX IF NOT EXISTS gps_sessions_worker ON gps_sessions(worker_id, started_at);
CREATE INDEX IF NOT EXISTS gps_sessions_project ON gps_sessions(project_id, started_at);
CREATE TABLE IF NOT EXISTS gps_points (
  session_uuid TEXT NOT NULL,
  seq INTEGER NOT NULL,
  t INTEGER NOT NULL,                      -- UTC 밀리초 (폰 GPS 시각)
  lat REAL NOT NULL, lon REAL NOT NULL,
  acc REAL,                                -- 수평 정확도 m (hdop 아님)
  alt REAL, spd REAL, brg REAL,
  prov TEXT,
  PRIMARY KEY(session_uuid, seq)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS gps_batches (
  batch_uuid TEXT PRIMARY KEY,
  session_uuid TEXT NOT NULL,
  first_seq INTEGER, last_seq INTEGER,
  count INTEGER NOT NULL,
  received_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS drawings (       -- 폰 도면 (근로자 앱 도면 겹쳐 보기)
  id INTEGER PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  name TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'tiles',      -- tiles(그림 조각) | vector(선·글자)
  version INTEGER NOT NULL DEFAULT 0,      -- 0 = 아직 결과물 없음
  layers TEXT NOT NULL DEFAULT '[]',       -- [{key,name,color,width,on}]
  bounds TEXT NOT NULL DEFAULT '[]',       -- [서,남,동,북]
  source TEXT NOT NULL DEFAULT '{}',       -- 사업 자료 원본 {fid, sha256}
  file TEXT NOT NULL DEFAULT '',
  size INTEGER NOT NULL DEFAULT 0,
  created_by INTEGER REFERENCES users(id),
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS drawing_access (  -- 폰 도면을 볼 수 있는 근로자 (배정도 돼 있어야 받음)
  drawing_id INTEGER NOT NULL REFERENCES drawings(id),
  worker_id INTEGER NOT NULL REFERENCES workers(id),
  PRIMARY KEY(drawing_id, worker_id)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class Database:
    def __init__(self, path):
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=10000")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self._upgrade()
        self.lock = threading.RLock()

    def _upgrade(self):
        """예전 버전 데이터베이스에 새 칸 추가"""
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(assignments)")}
        if "zones" not in cols:  # 0.4.0 작업구역 (고른 경계 트랙 key 목록 JSON, 비면 전체)
            self.conn.execute("ALTER TABLE assignments ADD COLUMN zones TEXT NOT NULL DEFAULT ''")
        if "group_id" not in cols:  # 0.4.1 작업조
            self.conn.execute("ALTER TABLE assignments ADD COLUMN group_id INTEGER")
        if "color" not in {r[1] for r in self.conn.execute("PRAGMA table_info(zone_notes)")}:  # 0.4.3 구역 색
            self.conn.execute("ALTER TABLE zone_notes ADD COLUMN color TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def _locked(self):
        """잠금을 30초 안에 못 얻으면 멈춰 있지 않고 오류로 (원인을 로그에 남김)"""
        if not self.lock.acquire(timeout=30):
            logging.getLogger("forest.db").error(
                "데이터베이스 잠금을 30초 동안 얻지 못함. 모든 작업 위치:")
            faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
            raise RuntimeError("서버가 바쁩니다 (데이터베이스 잠금)")
        try:
            yield
        finally:
            self.lock.release()

    def q(self, sql, args=()):
        with self._locked():
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql, args=()):
        with self._locked():
            cur = self.conn.execute(sql, args)
            return cur.lastrowid

    def tx(self):
        """여러 문장을 한 번에 (with db.tx(): ...)"""
        return _Tx(self)

    def next_rev(self):
        """변경 번호 (PC·앱은 마지막으로 본 번호 이후만 받아 감)"""
        with self._locked():
            row = self.conn.execute("SELECT value FROM meta WHERE key='rev'").fetchone()
            rev = (int(row[0]) if row else 0) + 1
            self.conn.execute(
                "INSERT INTO meta(key,value) VALUES('rev',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(rev),),
            )
            return rev

    def current_rev(self):
        row = self.one("SELECT value FROM meta WHERE key='rev'")
        return int(row["value"]) if row else 0


class _Tx:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self._cm = self.db._locked()
        self._cm.__enter__()
        try:
            if self.db.conn.in_transaction:
                # 앞의 작업이 끝나지 않은 채 남아 있으면 정리 (잠금이 영원히 안 풀리는 일 방지)
                self.db.conn.execute("ROLLBACK")
            self.db.conn.execute("BEGIN IMMEDIATE")
        except BaseException:
            self._cm.__exit__(None, None, None)  # 시작에 실패하면 잠금을 바로 풀어 줌
            raise
        return self.db

    def __exit__(self, exc_type, *_):
        try:
            self.db.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        except Exception:
            if self.db.conn.in_transaction:
                self.db.conn.execute("ROLLBACK")
            raise
        finally:
            self._cm.__exit__(None, None, None)


def now():
    return time.time()
