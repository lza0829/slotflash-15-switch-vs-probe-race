from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


@contextmanager
def db(immediate: bool = False):
    """一次收口一笔落定。

    immediate=True 时先拿写锁再读（BEGIN IMMEDIATE），切槽与打红争用必须走这条，
    否则两路连接都先读后写，读侧看到的是各自旧快照，半截角色/灯色就会落库。
    """
    conn = connect()
    try:
        if immediate:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS firmwares (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          version TEXT NOT NULL,
          digest TEXT NOT NULL,
          verify_state TEXT NOT NULL,
          size_kb INTEGER NOT NULL DEFAULT 0,
          ready_at TEXT
        );
        CREATE TABLE IF NOT EXISTS boards (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          active_slot TEXT NOT NULL,
          watchdog_sec INTEGER NOT NULL DEFAULT 30
        );
        CREATE TABLE IF NOT EXISTS slots (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          slot_key TEXT NOT NULL,
          role TEXT NOT NULL,
          firmware_id INTEGER,
          write_state TEXT NOT NULL,
          boot_color TEXT NOT NULL DEFAULT '灰',
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(firmware_id) REFERENCES firmwares(id),
          UNIQUE(board_id, slot_key)
        );
        CREATE TABLE IF NOT EXISTS flash_orders (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          target_slot TEXT NOT NULL,
          firmware_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          note TEXT,
          created_at TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(firmware_id) REFERENCES firmwares(id)
        );
        CREATE TABLE IF NOT EXISTS boot_chain (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL UNIQUE,
          pending_slot TEXT,
          color TEXT NOT NULL,
          fail_streak INTEGER NOT NULL DEFAULT 0,
          epoch INTEGER NOT NULL DEFAULT 0,
          last_actor TEXT NOT NULL DEFAULT '种子',
          updated_at TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS rollback_policy (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          mode TEXT NOT NULL,
          hold_sec INTEGER NOT NULL DEFAULT 20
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

        -- 切红碰撞桶：每对撞只记一条，胜方恒为「切槽」。
        -- 双成被 CHECK 钉死为 0：打红吃切与切槽吃红不得混站，也不得两边都记成功。
        CREATE TABLE IF NOT EXISTS clash_bucket (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          winner TEXT NOT NULL CHECK (winner = '切槽'),
          loser TEXT NOT NULL CHECK (loser = '打红'),
          first_seen TEXT NOT NULL CHECK (first_seen IN ('切槽','打红')),
          cut_receipt_id INTEGER,
          red_receipt_id INTEGER,
          double_success INTEGER NOT NULL DEFAULT 0 CHECK (double_success = 0),
          detail TEXT NOT NULL,
          at TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );

        -- 收口回执：切槽/打红各一笔，带落定后的完整状态，读侧据此重放。
        CREATE TABLE IF NOT EXISTS settle_receipts (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          kind TEXT NOT NULL CHECK (kind IN ('切槽','打红','探针')),
          result TEXT NOT NULL CHECK (result IN ('落成','失败','挂缺口')),
          initial_result TEXT NOT NULL CHECK (initial_result IN ('落成','失败','挂缺口')),
          target_slot TEXT,
          role_after TEXT,
          boot_color_after TEXT,
          fail_streak_after INTEGER,
          active_slot_after TEXT,
          clash_id INTEGER,
          detail TEXT NOT NULL,
          at TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(clash_id) REFERENCES clash_bucket(id)
        );

        -- 切成未红缺口：切槽落成、打红被压时挂出；关闭后不再计连败。
        CREATE TABLE IF NOT EXISTS cut_red_gaps (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          clash_id INTEGER NOT NULL,
          kind TEXT NOT NULL DEFAULT '切成未红' CHECK (kind = '切成未红'),
          status TEXT NOT NULL DEFAULT '未关' CHECK (status IN ('未关','已关')),
          un_degraded_count INTEGER NOT NULL DEFAULT 1,
          fail_streak_at_open INTEGER NOT NULL DEFAULT 0,
          opened_at TEXT NOT NULL,
          closed_at TEXT,
          note TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(clash_id) REFERENCES clash_bucket(id)
        );

        CREATE INDEX IF NOT EXISTS idx_receipts_board ON settle_receipts(board_id, id);
        CREATE INDEX IF NOT EXISTS idx_clash_board ON clash_bucket(board_id, id);
        CREATE INDEX IF NOT EXISTS idx_gap_board ON cut_red_gaps(board_id, status);
        """
    )
    _migrate_boot_chain(conn)


def _migrate_boot_chain(conn: sqlite3.Connection) -> None:
    """老库没有 epoch/last_actor，就地补列，避免删库重来。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(boot_chain)")}
    if "epoch" not in cols:
        conn.execute("ALTER TABLE boot_chain ADD COLUMN epoch INTEGER NOT NULL DEFAULT 0")
    if "last_actor" not in cols:
        conn.execute("ALTER TABLE boot_chain ADD COLUMN last_actor TEXT NOT NULL DEFAULT '种子'")
