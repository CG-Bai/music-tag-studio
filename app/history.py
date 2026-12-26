from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config


def _db_path() -> Path:
    config.ensure_directories()
    return config.DATA_DIR / "history.db"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS operation_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                track_path TEXT NOT NULL,
                track_title TEXT NOT NULL DEFAULT '',
                track_artist TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT '',
                detail TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_created_at ON operation_history(created_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_action ON operation_history(action)"
        )
        conn.commit()


def record_event(
    *,
    action: str,
    status: str,
    track_path: str,
    track_title: str = "",
    track_artist: str = "",
    source: str = "",
    detail: str = "",
) -> None:
    try:
        init_db()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with _connect() as conn:
            conn.execute(
                """
                INSERT INTO operation_history
                    (created_at, action, status, track_path, track_title, track_artist, source, detail)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_str,
                    action,
                    status,
                    track_path,
                    track_title,
                    track_artist,
                    source,
                    detail,
                ),
            )
            conn.commit()
    except Exception:
        # Never block user tagging operations if history write fails
        pass


def query_history(
    *,
    action: str = "",
    status: str = "",
    keyword: str = "",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    init_db()
    limit = max(1, min(limit, 500))
    offset = max(0, offset)

    clauses: list[str] = []
    params: list[Any] = []
    if action:
        clauses.append("action = ?")
        params.append(action)
    if status:
        clauses.append("status = ?")
        params.append(status)
    if keyword.strip():
        like = f"%{keyword.strip()}%"
        clauses.append("(track_path LIKE ? OR track_title LIKE ? OR track_artist LIKE ? OR detail LIKE ? OR source LIKE ?)")
        params.extend([like, like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    with _connect() as conn:
        total_row = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM operation_history {where_sql}",
            params,
        ).fetchone()
        rows = conn.execute(
            f"""
            SELECT id, created_at, action, status, track_path, track_title, track_artist, source, detail
            FROM operation_history
            {where_sql}
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()

        stats_rows = conn.execute(
            """
            SELECT action, status, COUNT(*) AS cnt
            FROM operation_history
            GROUP BY action, status
            """
        ).fetchall()

    stats = {
        "total": 0,
        "saved": 0,
        "scrape_ok": 0,
        "scrape_fail": 0,
        "uploaded": 0,
    }
    for row in stats_rows:
        act = row["action"]
        st = row["status"]
        cnt = int(row["cnt"])
        stats["total"] += cnt
        if act == "save" and st == "success":
            stats["saved"] += cnt
        elif act == "auto_scrape" and st == "success":
            stats["scrape_ok"] += cnt
        elif act == "auto_scrape" and st != "success":
            stats["scrape_fail"] += cnt
        elif act == "upload" and st == "success":
            stats["uploaded"] += cnt

    return {
        "total": int(total_row["cnt"]) if total_row else 0,
        "items": [dict(r) for r in rows],
        "stats": stats,
    }


def clear_history() -> int:
    init_db()
    with _connect() as conn:
        cur = conn.execute("DELETE FROM operation_history")
        conn.commit()
        return cur.rowcount or 0
