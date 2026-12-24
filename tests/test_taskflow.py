"""Comprehensive automated tests for TASKFLOW upgrade."""

from __future__ import annotations

import csv
import io
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

import login  # noqa: E402
import taskflow_db as db  # noqa: E402
import taskflow_services as svc  # noqa: E402


class TaskFlowCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp_db = Path(self.tmpdir.name) / "test_users.db"
        # Copy real backup DB so migration is tested against the exact legacy schema and rows.
        shutil.copy2(PROJECT_ROOT / "users.db", self.tmp_db)
        self.today = date(2026, 12, 24)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def _create_test_user(self, username: str = "tester", email: str = "tester@example.com") -> int:
        old_db = login.DB_NAME
        login.DB_NAME = str(self.tmp_db)
        try:
            login.create_users_table()
            ok = login.register_user(username, email, "StrongPass123")
            self.assertTrue(ok)
        finally:
            login.DB_NAME = old_db
        uid = db.get_user_id(username, db_path=self.tmp_db)
        self.assertIsNotNone(uid)
        return int(uid)

    def test_01_existing_db_migration_preserves_users_and_tasks(self) -> None:
        # Capture existing rows before migration
        conn = sqlite3.connect(self.tmp_db)
        before_users = conn.execute("SELECT id, username FROM users ORDER BY id").fetchall()
        before_tasks = conn.execute(
            "SELECT id, user_id, title, due_date, completed, category, priority FROM taskflow_tasks ORDER BY id"
        ).fetchall()
        conn.close()

        summary = db.create_tables(db_path=self.tmp_db)
        self.assertTrue(summary["notifications_table_ready"])

        # Re-running migration must be idempotent
        summary2 = db.create_tables(db_path=self.tmp_db)
        self.assertEqual(summary2["added_columns"], [])
        self.assertEqual(summary2["migrated_rows"], 0)

        conn = sqlite3.connect(self.tmp_db)
        after_users = conn.execute("SELECT id, username FROM users ORDER BY id").fetchall()
        after_tasks = conn.execute(
            "SELECT id, user_id, title, due_date, completed, category, priority FROM taskflow_tasks ORDER BY id"
        ).fetchall()
        cols = {row[1] for row in conn.execute("PRAGMA table_info(taskflow_tasks)").fetchall()}
        conn.close()

        self.assertEqual(before_users, after_users)
        self.assertEqual(before_tasks, after_tasks)
        self.assertIn("status", cols)
        self.assertIn("updated_at", cols)

        # Verify legacy tasks got mapped to valid statuses
        uid = before_users[0][0]
        tasks = db.get_tasks(uid, db_path=self.tmp_db)
        self.assertEqual(len(tasks), len(before_tasks))
        for t in tasks:
            self.assertEqual(t["status"], "Completed" if t["completed"] == 1 else "Pending")

    def test_02_create_task_and_status_sync(self) -> None:
        db.create_tables(db_path=self.tmp_db)
        uid = self._create_test_user()

        t_pend = db.add_task(
            uid, "Draft spec", "Write v2 spec", "Work", "High",
            self.today.isoformat(), status="Pending", db_path=self.tmp_db,
        )
        t_prog = db.add_task(
            uid, "Build API", "REST endpoints", "Project", "Medium",
            (self.today + timedelta(days=2)).isoformat(), status="In Progress", db_path=self.tmp_db,
        )
        t_done = db.add_task(
            uid, "Ship hotfix", "Patch auth", "Work", "Low",
            self.today.isoformat(), status="Completed", db_path=self.tmp_db,
        )

        rec_pend = db.get_task_by_id(t_pend, uid, db_path=self.tmp_db)
        rec_prog = db.get_task_by_id(t_prog, uid, db_path=self.tmp_db)
        rec_done = db.get_task_by_id(t_done, uid, db_path=self.tmp_db)

        self.assertEqual((rec_pend["status"], rec_pend["completed"], rec_pend["completed_at"]), ("Pending", 0, None))
        self.assertEqual((rec_prog["status"], rec_prog["completed"], rec_prog["completed_at"]), ("In Progress", 0, None))
        self.assertEqual((rec_done["status"], rec_done["completed"]), ("Completed", 1))
        self.assertIsNotNone(rec_done["completed_at"])

    def test_03_status_transitions_pending_to_in_progress_to_completed(self) -> None:
        db.create_tables(db_path=self.tmp_db)
        uid = self._create_test_user()
        tid = db.add_task(
            uid, "Migrate schema", "", "Project", "High",
            self.today.isoformat(), status="Pending", db_path=self.tmp_db,
        )

        ok, prev = db.update_task_status(tid, uid, "In Progress", db_path=self.tmp_db)
        self.assertTrue(ok)
        self.assertEqual(prev, "Pending")
        row = db.get_task_by_id(tid, uid, db_path=self.tmp_db)
        self.assertEqual((row["status"], row["completed"], row["completed_at"]), ("In Progress", 0, None))

        ok, prev = db.update_task_status(tid, uid, "Completed", db_path=self.tmp_db)
        self.assertTrue(ok)
        self.assertEqual(prev, "In Progress")
        row = db.get_task_by_id(tid, uid, db_path=self.tmp_db)
        self.assertEqual((row["status"], row["completed"]), ("Completed", 1))
        self.assertIsNotNone(row["completed_at"])

        created = svc.create_completion_notification(
            uid, tid, row["title"], completed_at=row["completed_at"], db_path=self.tmp_db
        )
        self.assertTrue(created)
        # Re-inserting same completion timestamp must not duplicate
        dup = svc.create_completion_notification(
            uid, tid, row["title"], completed_at=row["completed_at"], db_path=self.tmp_db
        )
        self.assertFalse(dup)

        # Reopening resets completed & completed_at
        ok, prev = db.update_task_status(tid, uid, "Pending", db_path=self.tmp_db)
        self.assertTrue(ok)
        self.assertEqual(prev, "Completed")
        row = db.get_task_by_id(tid, uid, db_path=self.tmp_db)
        self.assertEqual((row["status"], row["completed"], row["completed_at"]), ("Pending", 0, None))

    def test_04_edit_and_delete_task(self) -> None:
        db.create_tables(db_path=self.tmp_db)
        uid = self._create_test_user()
        tid = db.add_task(
            uid, "Old title", "Old desc", "General", "Low",
            self.today.isoformat(), status="Pending", db_path=self.tmp_db,
        )

        new_due = (self.today + timedelta(days=5)).isoformat()
        ok, prev = db.update_task(
            tid, uid, "New title", "Updated desc", "Study", "High",
            new_due, status="In Progress", db_path=self.tmp_db,
        )
        self.assertTrue(ok)
        self.assertEqual(prev, "Pending")

        row = db.get_task_by_id(tid, uid, db_path=self.tmp_db)
        self.assertEqual(row["title"], "New title")
        self.assertEqual(row["description"], "Updated desc")
        self.assertEqual(row["category"], "Study")
        self.assertEqual(row["priority"], "High")
        self.assertEqual(row["due_date"], new_due)
        self.assertEqual(row["status"], "In Progress")
        self.assertEqual(row["completed"], 0)

        self.assertTrue(db.delete_task(tid, uid, db_path=self.tmp_db))
        self.assertIsNone(db.get_task_by_id(tid, uid, db_path=self.tmp_db))
        self.assertFalse(db.delete_task(tid, uid, db_path=self.tmp_db))

    def test_05_advanced_filtering_and_calendar(self) -> None:
        db.create_tables(db_path=self.tmp_db)
        uid = self._create_test_user()

        db.add_task(uid, "Pay rent", "", "Personal", "High",
                    (self.today - timedelta(days=2)).isoformat(), status="Pending", db_path=self.tmp_db)
        db.add_task(uid, "Sprint review", "", "Work", "High",
                    self.today.isoformat(), status="In Progress", db_path=self.tmp_db)
        db.add_task(uid, "Study Python", "", "Study", "Medium",
                    (self.today + timedelta(days=2)).isoformat(), status="Pending", db_path=self.tmp_db)
        db.add_task(uid, "Gym workout", "", "Personal", "Low",
                    (self.today + timedelta(days=10)).isoformat(), status="Completed", db_path=self.tmp_db)

        tasks = db.get_tasks(uid, db_path=self.tmp_db)

        self.assertEqual(len(svc.filter_tasks(tasks, search="sprint", today=self.today)), 1)
        self.assertEqual(len(svc.filter_tasks(tasks, status_filter="Overdue", today=self.today)), 1)
        self.assertEqual(len(svc.filter_tasks(tasks, status_filter="In Progress", today=self.today)), 1)
        self.assertEqual(len(svc.filter_tasks(tasks, status_filter="Completed", today=self.today)), 1)
        self.assertEqual(len(svc.filter_tasks(tasks, priority_filter="High", category_filter="Work", today=self.today)), 1)
        self.assertEqual(len(svc.filter_tasks(tasks, due_filter="Due today", today=self.today)), 1)
        self.assertEqual(len(svc.filter_tasks(tasks, due_filter="Next 7 days", today=self.today)), 2)
        self.assertEqual(
            len(svc.filter_tasks(tasks, due_filter="Custom date", exact_date=self.today + timedelta(days=2), today=self.today)),
            1,
        )

        # Calendar helpers
        self.assertEqual(len(svc.tasks_for_day(tasks, self.today)), 1)
        self.assertGreaterEqual(len(svc.tasks_for_week(tasks, self.today)), 2)
        self.assertGreaterEqual(len(svc.tasks_for_month(tasks, self.today.year, self.today.month)), 3)
        grid = svc.build_month_grid(self.today.year, self.today.month)
        self.assertTrue(all(len(week) == 7 for week in grid))

    def test_06_automation_notifications_dedupe_and_read_state(self) -> None:
        db.create_tables(db_path=self.tmp_db)
        uid = self._create_test_user()

        t_over = db.add_task(uid, "Overdue item", "", "Work", "High",
                             (self.today - timedelta(days=3)).isoformat(), status="Pending", db_path=self.tmp_db)
        db.add_task(uid, "Today item", "", "Study", "Medium",
                    self.today.isoformat(), status="In Progress", db_path=self.tmp_db)
        db.add_task(uid, "Soon item", "", "General", "Low",
                    (self.today + timedelta(days=2)).isoformat(), status="Pending", db_path=self.tmp_db)

        tasks = db.get_tasks(uid, db_path=self.tmp_db)
        run1 = svc.sync_automated_notifications(uid, tasks, today=self.today, db_path=self.tmp_db)
        # Expected: 1 overdue + 1 due_today + 1 upcoming + 1 high_priority = 4 notifications
        self.assertEqual(run1["newly_created_notifications"], 4)
        self.assertEqual(db.get_unread_count(uid, db_path=self.tmp_db), 4)

        # Automation MUST NOT alter actual task status
        overdue_row = db.get_task_by_id(t_over, uid, db_path=self.tmp_db)
        self.assertEqual(overdue_row["status"], "Pending")

        # Second sync must create ZERO duplicates
        run2 = svc.sync_automated_notifications(uid, tasks, today=self.today, db_path=self.tmp_db)
        self.assertEqual(run2["newly_created_notifications"], 0)
        self.assertEqual(db.get_unread_count(uid, db_path=self.tmp_db), 4)

        # Mark one as read
        all_notifs = db.get_notifications(uid, db_path=self.tmp_db)
        first_id = all_notifs[0]["id"]
        self.assertTrue(db.mark_notification_read(first_id, uid, db_path=self.tmp_db))
        self.assertEqual(db.get_unread_count(uid, db_path=self.tmp_db), 3)

        # Mark all remaining as read; history must remain preserved
        marked = db.mark_all_notifications_read(uid, db_path=self.tmp_db)
        self.assertEqual(marked, 3)
        self.assertEqual(db.get_unread_count(uid, db_path=self.tmp_db), 0)
        self.assertEqual(len(db.get_notifications(uid, read_filter="Read", db_path=self.tmp_db)), 4)

    def test_07_analytics_insights_and_csv_export(self) -> None:
        db.create_tables(db_path=self.tmp_db)
        uid = self._create_test_user()

        db.add_task(uid, "Done task", "Finished", "Work", "High",
                    self.today.isoformat(), status="Completed", db_path=self.tmp_db)
        db.add_task(uid, "Late task", "Needs action", "Work", "High",
                    (self.today - timedelta(days=4)).isoformat(), status="Pending", db_path=self.tmp_db)
        db.add_task(uid, "Active task", "Working on it", "Study", "Medium",
                    (self.today + timedelta(days=1)).isoformat(), status="In Progress", db_path=self.tmp_db)

        tasks = db.get_tasks(uid, db_path=self.tmp_db)
        analytics = svc.compute_analytics(tasks, today=self.today)
        self.assertEqual(analytics["total"], 3)
        self.assertEqual(analytics["completed"], 1)
        self.assertEqual(analytics["pending"], 1)
        self.assertEqual(analytics["in_progress"], 1)
        self.assertEqual(analytics["overdue"], 1)
        self.assertAlmostEqual(analytics["completion_pct"], 33.3, places=1)

        insights = svc.generate_insights(tasks, analytics, today=self.today)
        self.assertTrue(insights["most_productive_days"]["has_data"])
        self.assertTrue(insights["overdue_pattern"]["has_overdue"])
        self.assertEqual(insights["overdue_pattern"]["top_category"], "Work")
        self.assertEqual(len(insights["high_priority_open"]), 1)
        self.assertGreater(len(insights["suggestions"]), 0)

        csv_text = svc.tasks_to_csv(tasks, today=self.today)
        rows = list(csv.reader(io.StringIO(csv_text)))
        self.assertEqual(
            rows[0],
            [
                "ID", "Title", "Description", "Category", "Priority",
                "Status", "Completed", "Overdue", "Due Date",
                "Created At", "Completed At", "Updated At",
            ],
        )
        self.assertEqual(len(rows), 4)

    def test_08_login_auth_compatibility(self) -> None:
        old_db = login.DB_NAME
        login.DB_NAME = str(self.tmp_db)
        try:
            login.create_users_table()
            self.assertTrue(login.valid_email("user@taskflow.app"))
            self.assertFalse(login.valid_email("not-an-email"))
            self.assertTrue(login.register_user("alice", "alice@taskflow.app", "Secret1234"))
            self.assertFalse(login.register_user("alice", "other@taskflow.app", "Secret1234"))
            self.assertTrue(login.check_login("alice", "Secret1234"))
            self.assertFalse(login.check_login("alice", "WrongPass"))
        finally:
            login.DB_NAME = old_db


if __name__ == "__main__":
    unittest.main(verbosity=2)
