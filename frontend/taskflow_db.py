"""SQLite persistence and safe schema migration layer for TASKFLOW.

Preserves compatibility with the existing ``users.db`` database managed by
``login.py`` (same ``users`` table and ``taskflow_tasks`` table name).
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_NAME = str(PROJECT_ROOT / "users.db")

VALID_STATUSES = ("Pending", "In Progress", "Completed")
VALID_PRIORITIES = ("High", "Medium", "Low")
DEFAULT_CATEGORIES = ("General", "Work", "Study", "Personal", "Project", "Other")


def _resolve_db_path(db_path: str | Path | None = None) -> str:
    return str(db_path) if db_path is not None else DB_NAME


@contextmanager
def get_connection(db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row access and automatic cleanup."""
    conn = sqlite3.connect(_resolve_db_path(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _normalize_status(status: str | None, completed: int = 0) -> str:
    if status in VALID_STATUSES:
        return str(status)
    return "Completed" if int(completed or 0) == 1 else "Pending"


def _normalize_priority(priority: str | None) -> str:
    return str(priority) if priority in VALID_PRIORITIES else "Medium"


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def create_tables(db_path: str | Path | None = None) -> dict[str, Any]:
    """Create tables if missing and run idempotent migrations safely.

    Returns a summary dict describing columns added and rows migrated.
    """
    summary: dict[str, Any] = {
        "added_columns": [],
        "migrated_rows": 0,
        "notifications_table_ready": False,
    }

    with get_connection(db_path) as conn:
        cur = conn.cursor()

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS taskflow_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                due_date TEXT NOT NULL,
                completed INTEGER DEFAULT 0,
                created_at TEXT,
                description TEXT DEFAULT '',
                category TEXT DEFAULT 'General',
                priority TEXT DEFAULT 'Medium',
                completed_at TEXT,
                status TEXT DEFAULT 'Pending',
                updated_at TEXT
            )
            """
        )

        cur.execute("PRAGMA table_info(taskflow_tasks)")
        existing_columns = {row["name"] for row in cur.fetchall()}

        migrations = {
            "description": "TEXT DEFAULT ''",
            "category": "TEXT DEFAULT 'General'",
            "priority": "TEXT DEFAULT 'Medium'",
            "completed_at": "TEXT",
            "status": "TEXT DEFAULT 'Pending'",
            "updated_at": "TEXT",
        }

        for column, definition in migrations.items():
            if column not in existing_columns:
                cur.execute(
                    f"ALTER TABLE taskflow_tasks ADD COLUMN {column} {definition}"
                )
                summary["added_columns"].append(column)

        # Synchronize legacy rows so status and completed never drift.
        cur.execute(
            """
            UPDATE taskflow_tasks
            SET status = 'Completed'
            WHERE completed = 1 AND (status IS NULL OR TRIM(status) = '' OR status != 'Completed')
            """
        )
        summary["migrated_rows"] += cur.rowcount

        cur.execute(
            """
            UPDATE taskflow_tasks
            SET status = 'Pending'
            WHERE (completed = 0 OR completed IS NULL)
              AND (status IS NULL OR TRIM(status) = '' OR status NOT IN ('Pending', 'In Progress', 'Completed'))
            """
        )
        summary["migrated_rows"] += cur.rowcount

        cur.execute(
            """
            UPDATE taskflow_tasks
            SET completed = CASE WHEN status = 'Completed' THEN 1 ELSE 0 END
            WHERE completed != CASE WHEN status = 'Completed' THEN 1 ELSE 0 END
            """
        )
        summary["migrated_rows"] += cur.rowcount

        cur.execute(
            """
            UPDATE taskflow_tasks
            SET updated_at = COALESCE(created_at, ?)
            WHERE updated_at IS NULL OR TRIM(updated_at) = ''
            """,
            (_now_iso(),),
        )

        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_taskflow_tasks_user_due
            ON taskflow_tasks (user_id, due_date)
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_taskflow_tasks_user_status
            ON taskflow_tasks (user_id, status)
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS taskflow_notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                task_id INTEGER,
                notif_type TEXT NOT NULL,
                dedupe_key TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                severity TEXT DEFAULT 'info',
                is_read INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                read_at TEXT,
                UNIQUE(user_id, dedupe_key)
            )
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_taskflow_notif_user_read
            ON taskflow_notifications (user_id, is_read, created_at DESC)
            """
        )
        summary["notifications_table_ready"] = True

    return summary


def get_user_id(username: str | None, db_path: str | Path | None = None) -> int | None:
    """Return user id for the given username, or None if unavailable."""
    if not username:
        return None

    try:
        with get_connection(db_path) as conn:
            cur = conn.cursor()
            cur.execute("SELECT id FROM users WHERE username = ?", (username,))
            result = cur.fetchone()
            return int(result["id"]) if result else None
    except sqlite3.Error as exc:
        logger.exception("Failed to look up user id for %r: %s", username, exc)
        return None


def _row_to_task(row: sqlite3.Row) -> dict[str, Any]:
    completed = int(row["completed"] or 0)
    status = _normalize_status(row["status"], completed)
    completed = 1 if status == "Completed" else 0
    return {
        "id": int(row["id"]),
        "user_id": int(row["user_id"]),
        "title": row["title"] or "",
        "description": row["description"] or "",
        "category": row["category"] or "General",
        "priority": _normalize_priority(row["priority"]),
        "due_date": row["due_date"] or "",
        "status": status,
        "completed": completed,
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "updated_at": row["updated_at"],
    }


def add_task(
    user_id: int,
    title: str,
    description: str,
    category: str,
    priority: str,
    due_date: str,
    status: str = "Pending",
    db_path: str | Path | None = None,
) -> int:
    """Insert a new task with synchronized status and completed fields."""
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Task title cannot be empty.")

    clean_status = _normalize_status(status, 0)
    clean_priority = _normalize_priority(priority)
    clean_category = (category or "General").strip() or "General"
    completed = 1 if clean_status == "Completed" else 0
    now = _now_iso()
    completed_at = now if completed == 1 else None

    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO taskflow_tasks (
                user_id, title, due_date, completed, created_at,
                description, category, priority, completed_at, status, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(user_id),
                clean_title,
                str(due_date),
                completed,
                now,
                (description or "").strip(),
                clean_category,
                clean_priority,
                completed_at,
                clean_status,
                now,
            ),
        )
        return int(cur.lastrowid)


def get_tasks(user_id: int, db_path: str | Path | None = None) -> list[dict[str, Any]]:
    """Fetch all tasks for a user ordered by due date then id."""
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, user_id, title, description, category, priority,
                   due_date, status, completed, created_at, completed_at, updated_at
            FROM taskflow_tasks
            WHERE user_id = ?
            ORDER BY due_date ASC, id DESC
            """,
            (int(user_id),),
        )
        return [_row_to_task(row) for row in cur.fetchall()]


def get_task_by_id(
    task_id: int,
    user_id: int,
    db_path: str | Path | None = None,
) -> dict[str, Any] | None:
    """Fetch a single task scoped to user_id."""
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, user_id, title, description, category, priority,
                   due_date, status, completed, created_at, completed_at, updated_at
            FROM taskflow_tasks
            WHERE id = ? AND user_id = ?
            """,
            (int(task_id), int(user_id)),
        )
        row = cur.fetchone()
        return _row_to_task(row) if row else None


def update_task_status(
    task_id: int,
    user_id: int,
    new_status: str | int,
    db_path: str | Path | None = None,
) -> tuple[bool, str | None]:
    """Update a task's status and synchronize ``completed`` / ``completed_at``.

    Accepts ``'Pending'``, ``'In Progress'``, ``'Completed'`` (or legacy 0/1).
    Returns ``(updated, previous_status)``.
    """
    if isinstance(new_status, int):
        target_status = "Completed" if new_status == 1 else "Pending"
    elif new_status in VALID_STATUSES:
        target_status = str(new_status)
    else:
        raise ValueError(f"Invalid task status: {new_status!r}")

    now = _now_iso()
    completed = 1 if target_status == "Completed" else 0

    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT status, completed, completed_at FROM taskflow_tasks WHERE id = ? AND user_id = ?",
            (int(task_id), int(user_id)),
        )
        row = cur.fetchone()
        if row is None:
            return False, None

        prev_status = _normalize_status(row["status"], row["completed"])
        if target_status == "Completed":
            completed_at = row["completed_at"] or now
        else:
            completed_at = None

        cur.execute(
            """
            UPDATE taskflow_tasks
            SET status = ?, completed = ?, completed_at = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (target_status, completed, completed_at, now, int(task_id), int(user_id)),
        )
        return cur.rowcount > 0, prev_status


def update_task(
    task_id: int,
    user_id: int,
    title: str,
    description: str,
    category: str,
    priority: str,
    due_date: str,
    status: str | None = None,
    db_path: str | Path | None = None,
) -> tuple[bool, str | None]:
    """Edit task fields while keeping status and completed synchronized."""
    clean_title = title.strip()
    if not clean_title:
        raise ValueError("Task title cannot be empty.")

    clean_priority = _normalize_priority(priority)
    clean_category = (category or "General").strip() or "General"
    now = _now_iso()

    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT status, completed, completed_at FROM taskflow_tasks WHERE id = ? AND user_id = ?",
            (int(task_id), int(user_id)),
        )
        row = cur.fetchone()
        if row is None:
            return False, None

        prev_status = _normalize_status(row["status"], row["completed"])
        target_status = (
            _normalize_status(status, row["completed"])
            if status is not None
            else prev_status
        )
        completed = 1 if target_status == "Completed" else 0
        if target_status == "Completed":
            completed_at = row["completed_at"] or now
        else:
            completed_at = None

        cur.execute(
            """
            UPDATE taskflow_tasks
            SET title = ?, description = ?, category = ?, priority = ?,
                due_date = ?, status = ?, completed = ?, completed_at = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                clean_title,
                (description or "").strip(),
                clean_category,
                clean_priority,
                str(due_date),
                target_status,
                completed,
                completed_at,
                now,
                int(task_id),
                int(user_id),
            ),
        )
        return cur.rowcount > 0, prev_status


def delete_task(
    task_id: int,
    user_id: int,
    db_path: str | Path | None = None,
) -> bool:
    """Delete a task scoped to user_id. Returns True if a row was deleted."""
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            "DELETE FROM taskflow_tasks WHERE id = ? AND user_id = ?",
            (int(task_id), int(user_id)),
        )
        return cur.rowcount > 0


# =============== NOTIFICATIONS ===============


def create_notification(
    user_id: int,
    notif_type: str,
    dedupe_key: str,
    title: str,
    message: str,
    severity: str = "info",
    task_id: int | None = None,
    created_at: str | None = None,
    db_path: str | Path | None = None,
) -> bool:
    """Insert a notification unless ``(user_id, dedupe_key)`` already exists."""
    timestamp = created_at or _now_iso()
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT OR IGNORE INTO taskflow_notifications (
                user_id, task_id, notif_type, dedupe_key, title,
                message, severity, is_read, created_at, read_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, NULL)
            """,
            (
                int(user_id),
                int(task_id) if task_id is not None else None,
                str(notif_type),
                str(dedupe_key),
                str(title),
                str(message),
                str(severity),
                timestamp,
            ),
        )
        return cur.rowcount > 0


def get_notifications(
    user_id: int,
    read_filter: str = "All",
    notif_type: str = "All",
    limit: int = 200,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Fetch notification history for a user with optional filters."""
    clauses = ["user_id = ?"]
    params: list[Any] = [int(user_id)]

    if read_filter == "Unread":
        clauses.append("is_read = 0")
    elif read_filter == "Read":
        clauses.append("is_read = 1")

    if notif_type != "All":
        clauses.append("notif_type = ?")
        params.append(notif_type)

    params.append(int(limit))
    where_sql = " AND ".join(clauses)

    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT id, user_id, task_id, notif_type, dedupe_key, title,
                   message, severity, is_read, created_at, read_at
            FROM taskflow_notifications
            WHERE {where_sql}
            ORDER BY is_read ASC, created_at DESC, id DESC
            LIMIT ?
            """,
            tuple(params),
        )
        return [dict(row) for row in cur.fetchall()]


def get_unread_count(user_id: int, db_path: str | Path | None = None) -> int:
    """Return unread notification count for a user."""
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT COUNT(*) AS cnt FROM taskflow_notifications WHERE user_id = ? AND is_read = 0",
            (int(user_id),),
        )
        row = cur.fetchone()
        return int(row["cnt"]) if row else 0


def mark_notification_read(
    notification_id: int,
    user_id: int,
    db_path: str | Path | None = None,
) -> bool:
    """Mark a single notification as read."""
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE taskflow_notifications
            SET is_read = 1, read_at = ?
            WHERE id = ? AND user_id = ? AND is_read = 0
            """,
            (_now_iso(), int(notification_id), int(user_id)),
        )
        return cur.rowcount > 0


def mark_all_notifications_read(
    user_id: int,
    db_path: str | Path | None = None,
) -> int:
    """Mark all unread notifications as read. Returns count updated."""
    with get_connection(db_path) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE taskflow_notifications
            SET is_read = 1, read_at = ?
            WHERE user_id = ? AND is_read = 0
            """,
            (_now_iso(), int(user_id)),
        )
        return int(cur.rowcount)
