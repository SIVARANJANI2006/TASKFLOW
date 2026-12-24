import sqlite3
import hashlib
import secrets
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "tasks.db"


def get_connection():
    return sqlite3.connect(DB_PATH)


def create_table():
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_name TEXT NOT NULL,
            status TEXT DEFAULT 'Pending',
            priority TEXT DEFAULT 'Medium',
            due_date TEXT,
            is_deleted INTEGER DEFAULT 0,
            user_id INTEGER
        )
    """)

    cur.execute("PRAGMA table_info(tasks)")
    columns = [row[1] for row in cur.fetchall()]

    if "is_deleted" not in columns:
        cur.execute(
            "ALTER TABLE tasks ADD COLUMN is_deleted INTEGER DEFAULT 0"
        )

    if "user_id" not in columns:
        cur.execute(
            "ALTER TABLE tasks ADD COLUMN user_id INTEGER"
        )

    conn.commit()
    conn.close()


# PASSWORD HASHING

def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)

    hashed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        salt.encode(),
        200000
    ).hex()

    return salt + "$" + hashed


def verify_password(password, stored_password):
    try:
        salt, old_hash = stored_password.split("$")
        new_hash = hash_password(password, salt).split("$")[1]

        return secrets.compare_digest(new_hash, old_hash)

    except (ValueError, AttributeError):
        return False


# REGISTER

def register_user(username, password):
    username = username.strip()

    if not username or not password:
        return False, "Please enter username and password."

    conn = get_connection()
    cur = conn.cursor()

    try:
        cur.execute("SELECT COUNT(*) FROM users")
        first_user = cur.fetchone()[0] == 0

        cur.execute(
            "INSERT INTO users (username, password) VALUES (?, ?)",
            (username, hash_password(password))
        )

        user_id = cur.lastrowid

        if first_user:
            cur.execute(
                "UPDATE tasks SET user_id=? WHERE user_id IS NULL",
                (user_id,)
            )

        conn.commit()
        return True, "Registration successful!"

    except sqlite3.IntegrityError:
        return False, "Username already exists."

    finally:
        conn.close()


# LOGIN

def authenticate_user(username, password):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute(
        "SELECT id, password FROM users WHERE username=?",
        (username.strip(),)
    )

    user = cur.fetchone()
    conn.close()

    if user and verify_password(password, user[1]):
        return user[0]

    return None


# ADD TASK

def add_task(name, priority, due_date, user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO tasks
        (task_name, status, priority, due_date, is_deleted, user_id)
        VALUES (?, 'Pending', ?, ?, 0, ?)
    """, (name, priority, due_date, user_id))

    conn.commit()
    conn.close()


# GET ACTIVE TASKS

def get_tasks(user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, task_name, status, priority, due_date
        FROM tasks
        WHERE is_deleted=0 AND user_id=?
        ORDER BY id
    """, (user_id,))

    tasks = cur.fetchall()
    conn.close()
    return tasks


# GET DELETED TASKS

def get_deleted_tasks(user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, task_name, status, priority, due_date
        FROM tasks
        WHERE is_deleted=1 AND user_id=?
        ORDER BY id
    """, (user_id,))

    tasks = cur.fetchall()
    conn.close()
    return tasks


# DELETE TASK

def delete_task(task_id, user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE tasks SET is_deleted=1
        WHERE id=? AND user_id=? AND is_deleted=0
    """, (task_id, user_id))

    conn.commit()
    conn.close()


# RESTORE SINGLE TASK

def restore_task(task_id, user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE tasks SET is_deleted=0
        WHERE id=? AND user_id=? AND is_deleted=1
    """, (task_id, user_id))

    conn.commit()
    conn.close()


# RESTORE ALL TASKS

def restore_all_tasks(user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE tasks SET is_deleted=0
        WHERE is_deleted=1 AND user_id=?
    """, (user_id,))

    count = cur.rowcount

    conn.commit()
    conn.close()

    return count


# PERMANENT DELETE

def permanently_delete_task(task_id, user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        DELETE FROM tasks
        WHERE id=? AND user_id=? AND is_deleted=1
    """, (task_id, user_id))

    conn.commit()
    conn.close()


# UPDATE STATUS

def update_task_status(task_id, status, user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE tasks SET status=?
        WHERE id=? AND user_id=? AND is_deleted=0
    """, (status, task_id, user_id))

    conn.commit()
    conn.close()


# UPDATE PRIORITY

def update_task_priority(task_id, priority, user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE tasks SET priority=?
        WHERE id=? AND user_id=? AND is_deleted=0
    """, (priority, task_id, user_id))

    conn.commit()
    conn.close()


# UPDATE DEADLINE

def update_task_deadline(task_id, due_date, user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE tasks SET due_date=?
        WHERE id=? AND user_id=? AND is_deleted=0
    """, (due_date, task_id, user_id))

    conn.commit()
    conn.close()


# COMPLETE ALL

def complete_all_tasks(user_id):
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("""
        UPDATE tasks SET status='Completed'
        WHERE user_id=? AND is_deleted=0
    """, (user_id,))

    conn.commit()
    conn.close()