"""Headless end-to-end UI tests using Streamlit AppTest against a temp DB copy."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
if str(FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(FRONTEND_DIR))

from streamlit.testing.v1 import AppTest  # noqa: E402

import login  # noqa: E402
import taskflow_db as db  # noqa: E402


class TaskFlowUITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp_db = Path(self.tmpdir.name) / "ui_users.db"
        shutil.copy2(PROJECT_ROOT / "users.db", self.tmp_db)
        self.orig_db_name = db.DB_NAME
        self.orig_login_db = login.DB_NAME
        db.DB_NAME = str(self.tmp_db)
        login.DB_NAME = str(self.tmp_db)

    def tearDown(self) -> None:
        db.DB_NAME = self.orig_db_name
        login.DB_NAME = self.orig_login_db
        self.tmpdir.cleanup()

    def _assert_no_errors(self, at: AppTest, context: str) -> None:
        self.assertEqual(
            list(at.exception),
            [],
            f"Unexpected exception in {context}: {[e.value for e in at.exception]}",
        )

    def _logged_in_app(self) -> AppTest:
        at = AppTest.from_file(str(FRONTEND_DIR / "dashboard.py"), default_timeout=15)
        at.session_state["logged_in"] = True
        at.session_state["username"] = "Sivaranjani"
        at.run()
        self._assert_no_errors(at, "initial Overview load")
        return at

    def test_unauthenticated_login_page(self) -> None:
        at = AppTest.from_file(str(FRONTEND_DIR / "dashboard.py"), default_timeout=15)
        at.run()
        self._assert_no_errors(at, "login page")
        self.assertTrue(len(at.button) >= 1)

    def test_full_navigation_and_workflows(self) -> None:
        at = self._logged_in_app()

        # Verify all pages render cleanly
        for page in ("My Tasks", "Add Task", "Edit Task", "Calendar", "Analytics & Insights", "Notifications", "Overview"):
            at.sidebar.radio[0].set_value(page).run()
            self._assert_no_errors(at, f"page {page}")

        # Add a new task
        at.sidebar.radio[0].set_value("Add Task").run()
        at.text_input[0].set_value("AppTest Automation Task")
        at.text_area[0].set_value("Created via Streamlit AppTest")
        create_btn = [b for b in at.button if b.label == "Create task"][0]
        create_btn.click().run()
        self._assert_no_errors(at, "create task")

        uid = db.get_user_id("Sivaranjani", db_path=self.tmp_db)
        tasks = db.get_tasks(uid, db_path=self.tmp_db)
        created = [t for t in tasks if t["title"] == "AppTest Automation Task"]
        self.assertEqual(len(created), 1)
        cid = created[0]["id"]
        self.assertEqual(created[0]["status"], "Pending")

        # Navigate to My Tasks, filter, transition Pending -> In Progress -> Completed
        at.sidebar.radio[0].set_value("My Tasks").run()
        self._assert_no_errors(at, "My Tasks list")

        at.text_input(key="filter_search").set_value("AppTest Automation").run()
        self._assert_no_errors(at, "search filter")

        at.button(key=f"list_prog_{cid}").click().run()
        self._assert_no_errors(at, "Pending -> In Progress")
        self.assertEqual(db.get_task_by_id(cid, uid, db_path=self.tmp_db)["status"], "In Progress")

        at.button(key=f"list_done_{cid}").click().run()
        self._assert_no_errors(at, "In Progress -> Completed")
        done_task = db.get_task_by_id(cid, uid, db_path=self.tmp_db)
        self.assertEqual(done_task["status"], "Completed")
        self.assertEqual(done_task["completed"], 1)

        # Reset filters & test delete
        at.button(key="reset_task_filters").click().run()
        self._assert_no_errors(at, "reset filters")

        at.button(key=f"list_del_{cid}").click().run()
        self._assert_no_errors(at, "delete task")
        self.assertIsNone(db.get_task_by_id(cid, uid, db_path=self.tmp_db))

        # Test Edit Task page save
        at.sidebar.radio[0].set_value("Edit Task").run()
        self._assert_no_errors(at, "Edit Task page")
        at.text_input[0].set_value("cooking updated")
        save_btn = [b for b in at.button if b.label == "Save changes"][0]
        save_btn.click().run()
        self._assert_no_errors(at, "Edit Task save")
        self.assertTrue(any(t["title"] == "cooking updated" for t in db.get_tasks(uid, db_path=self.tmp_db)))

        # Calendar views: Monthly, Weekly, Daily
        at.sidebar.radio[0].set_value("Calendar").run()
        self._assert_no_errors(at, "Calendar Monthly")
        at.segmented_control(key="cal_view_control").set_value("Weekly").run()
        self._assert_no_errors(at, "Calendar Weekly")
        at.segmented_control(key="cal_view_control").set_value("Daily").run()
        self._assert_no_errors(at, "Calendar Daily")

        # Notifications: mark one read, then mark all read
        at.sidebar.radio[0].set_value("Notifications").run()
        self._assert_no_errors(at, "Notifications view")
        unread_before = db.get_unread_count(uid, db_path=self.tmp_db)
        self.assertGreater(unread_before, 0)
        mark_btns = [b for b in at.button if b.key and b.key.startswith("mark_read_")]
        self.assertTrue(len(mark_btns) > 0)
        mark_btns[0].click().run()
        self._assert_no_errors(at, "mark single notification read")
        self.assertEqual(db.get_unread_count(uid, db_path=self.tmp_db), unread_before - 1)

        if db.get_unread_count(uid, db_path=self.tmp_db) > 0:
            at.button(key="notif_mark_all_btn").click().run()
            self._assert_no_errors(at, "mark all notifications read")
            self.assertEqual(db.get_unread_count(uid, db_path=self.tmp_db), 0)

        # Logout
        at.button(key="sidebar_logout").click().run()
        self._assert_no_errors(at, "logout")
        self.assertFalse(at.session_state.get("logged_in", False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
