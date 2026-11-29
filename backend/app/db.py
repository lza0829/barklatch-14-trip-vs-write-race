from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import get_db_path


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path(), check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def tx_immediate():
    """写事务：BEGIN IMMEDIATE 抢 RESERVED 锁，扳闩/试写全程持锁到提交。

    sqlite 同一时刻只允许一个写事务，配合 board_locks 板级锁行，
    保证扳闩推进与业务写不可能半截交错：要么整笔先于对方提交，要么等锁。
    """
    conn = connect()
    conn.isolation_level = None  # 切 autocommit，手动管事务
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    return column in cols


def migrate(conn: sqlite3.Connection) -> None:
    """增量迁移：老库补列补表，不丢数据。"""
    if not _has_column(conn, "latch_events", "stamped"):
        conn.execute("ALTER TABLE latch_events ADD COLUMN stamped INTEGER NOT NULL DEFAULT 1")
    if not _has_column(conn, "latch_events", "gap_count"):
        conn.execute("ALTER TABLE latch_events ADD COLUMN gap_count INTEGER NOT NULL DEFAULT 0")
    if not _has_column(conn, "write_attempts", "latch_event_id"):
        conn.execute("ALTER TABLE write_attempts ADD COLUMN latch_event_id INTEGER")
    if not _has_column(conn, "write_attempts", "contention_outcome"):
        conn.execute("ALTER TABLE write_attempts ADD COLUMN contention_outcome TEXT")
    if not _has_column(conn, "miss_ledgers", "kind"):
        conn.execute("ALTER TABLE miss_ledgers ADD COLUMN kind TEXT NOT NULL DEFAULT '漏喂'")
    if not _has_column(conn, "miss_ledgers", "latch_event_id"):
        conn.execute("ALTER TABLE miss_ledgers ADD COLUMN latch_event_id INTEGER")
    if not _has_column(conn, "miss_ledgers", "write_ids"):
        conn.execute("ALTER TABLE miss_ledgers ADD COLUMN write_ids TEXT")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS board_locks (
          board_id INTEGER PRIMARY KEY,
          updated_at TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS contention_log (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          latch_event_id INTEGER,
          write_attempt_id INTEGER,
          miss_id INTEGER,
          outcome TEXT NOT NULL,
          at TEXT NOT NULL,
          detail TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        """
    )
    # 存量板补锁行
    conn.execute(
        """
        INSERT INTO board_locks(board_id, updated_at)
        SELECT b.id, COALESCE(b.last_feed_at, '') FROM boards b
        WHERE b.id NOT IN (SELECT board_id FROM board_locks)
        """
    )


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS boards (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          timeout_sec INTEGER NOT NULL DEFAULT 8,
          latch_state TEXT NOT NULL DEFAULT '开闩',
          feed_generation INTEGER NOT NULL DEFAULT 1,
          last_feed_at TEXT,
          note TEXT
        );
        CREATE TABLE IF NOT EXISTS feed_ticks (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          generation INTEGER NOT NULL,
          at TEXT NOT NULL,
          source TEXT NOT NULL DEFAULT '人工',
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS latch_events (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          action TEXT NOT NULL,
          generation INTEGER NOT NULL,
          at TEXT NOT NULL,
          detail TEXT,
          stamped INTEGER NOT NULL DEFAULT 1,
          gap_count INTEGER NOT NULL DEFAULT 0,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS reset_windows (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          opened_at TEXT NOT NULL,
          closes_at TEXT,
          forbid_write INTEGER NOT NULL DEFAULT 1,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS write_attempts (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          payload TEXT NOT NULL,
          result TEXT NOT NULL,
          at TEXT NOT NULL,
          note TEXT,
          latch_event_id INTEGER,
          contention_outcome TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS miss_ledgers (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          opened_at TEXT NOT NULL,
          closed_at TEXT,
          detail TEXT NOT NULL,
          kind TEXT NOT NULL DEFAULT '漏喂',
          latch_event_id INTEGER,
          write_ids TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref TEXT,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS board_locks (
          board_id INTEGER PRIMARY KEY,
          updated_at TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS contention_log (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          latch_event_id INTEGER,
          write_attempt_id INTEGER,
          miss_id INTEGER,
          outcome TEXT NOT NULL,
          at TEXT NOT NULL,
          detail TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        """
    )
    migrate(conn)
