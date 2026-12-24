import streamlit as st
import sqlite3
import hashlib
import secrets
import hmac
import re

DB_NAME = "users.db"


# DATABASE
def get_connection():
    return sqlite3.connect(DB_NAME)


def create_users_table():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL
        )
    """)

    conn.commit()
    conn.close()


# PASSWORD HASHING
def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)

    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        bytes.fromhex(salt),
        310000
    ).hex()

    return password_hash, salt


# REGISTER USER
def register_user(username, email, password):
    conn = get_connection()
    cursor = conn.cursor()

    password_hash, salt = hash_password(password)

    try:
        cursor.execute("""
            INSERT INTO users
            (username, email, password_hash, salt)
            VALUES (?, ?, ?, ?)
        """, (username, email, password_hash, salt))

        conn.commit()
        return True

    except sqlite3.IntegrityError:
        return False

    finally:
        conn.close()


# CHECK LOGIN
def check_login(username, password):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT password_hash, salt
        FROM users WHERE username = ?
    """, (username,))

    user = cursor.fetchone()
    conn.close()

    if user is None:
        return False

    stored_hash, salt = user
    entered_hash, _ = hash_password(password, salt)

    return hmac.compare_digest(stored_hash, entered_hash)


# EMAIL VALIDATION
def valid_email(email):
    return re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        email
    ) is not None


# PROFESSIONAL CSS
def load_design():
    st.markdown("""
    <style>
    .stApp {
        background: linear-gradient(135deg, #0f172a, #172554);
    }

    .block-container {
        max-width: 950px;
        padding-top: 3rem;
    }

    .brand-title {
        text-align: center;
        font-size: 38px;
        font-weight: 800;
        color: #60a5fa;
        margin-bottom: 5px;
    }

    .brand-subtitle {
        text-align: center;
        color: #cbd5e1;
        margin-bottom: 30px;
    }

    .login-card {
        background: rgba(255,255,255,0.07);
        padding: 25px;
        border-radius: 18px;
        border: 1px solid rgba(255,255,255,0.15);
    }

    div.stButton > button {
        width: 100%;
        border-radius: 10px;
        background: #2563eb;
        color: white;
        border: none;
        font-weight: 600;
        padding: 10px;
    }

    div.stButton > button:hover {
        background: #1d4ed8;
        color: white;
    }
    </style>
    """, unsafe_allow_html=True)


# LOGIN PAGE
def login_page():

    create_users_table()
    load_design()

    st.markdown(
        '<div class="brand-title">✦ TASKFLOW</div>',
        unsafe_allow_html=True
    )

    st.markdown(
        '<div class="brand-subtitle">'
        'Intelligent Task Management System'
        '</div>',
        unsafe_allow_html=True
    )

    left, center, right = st.columns([1, 2, 1])

    with center:

        option = st.radio(
            "Choose Account",
            ["Login", "Register"],
            horizontal=True
        )

        st.markdown('<div class="login-card">', unsafe_allow_html=True)

        if option == "Login":

            st.subheader("Welcome Back!")
            st.caption("Sign in to continue to your dashboard.")

            username = st.text_input(
                "Username",
                key="login_username"
            )

            show_password = st.checkbox(
                "Show password",
                key="show_login_password"
            )

            password = st.text_input(
                "Password",
                type="default" if show_password else "password",
                key="login_password"
            )

            if st.button("Sign In"):

                if check_login(username.strip(), password):

                    st.session_state["logged_in"] = True
                    st.session_state["username"] = username.strip()

                    st.success("Login successful!")
                    st.rerun()

                else:
                    st.error("Invalid username or password.")

            st.caption(
                "New user? Select Register to create an account."
            )

        else:

            st.subheader("Create Your Account")
            st.caption("Join TaskFlow and organize your work.")

            username = st.text_input(
                "Choose Username",
                key="register_username"
            )

            email = st.text_input(
                "Email Address",
                key="register_email"
            )

            show_register_password = st.checkbox(
                "Show password",
                key="show_register_password"
            )

            password = st.text_input(
                "Create Password",
                type="default" if show_register_password else "password",
                key="register_password"
            )

            confirm_password = st.text_input(
                "Confirm Password",
                type="default" if show_register_password else "password",
                key="confirm_password"
            )

            st.caption(
                "Password must contain at least 8 characters."
            )

            if st.button("Create Account"):

                if not username.strip() or not email.strip():
                    st.error("Please fill in all fields.")

                elif not valid_email(email.strip()):
                    st.error("Enter a valid email address.")

                elif len(password) < 8:
                    st.error("Password must be at least 8 characters.")

                elif password != confirm_password:
                    st.error("Passwords do not match.")

                else:
                    success = register_user(
                        username.strip(),
                        email.strip().lower(),
                        password
                    )

                    if success:
                        st.success(
                            "Account created! Please select Login."
                        )
                    else:
                        st.error(
                            "Username or email already exists."
                        )

        st.markdown('</div>', unsafe_allow_html=True)


# LOGOUT
def logout_button():

    if st.button("Logout", key="logout_button"):

        st.session_state["logged_in"] = False
        st.session_state.pop("username", None)
        st.rerun()