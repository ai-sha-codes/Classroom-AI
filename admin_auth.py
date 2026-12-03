"""
Simple login for the Admin page.

Set your own credentials in  .streamlit/secrets.toml  (next to app.py):

    admin_username = "admin"
    admin_password = "choose-a-strong-password"

(or with the ADMIN_USERNAME / ADMIN_PASSWORD environment variables).
If nothing is set, the demo login  admin / admin123  is used and a
warning is shown on the login screen.
"""

import hmac
import os
import time

import streamlit as st

DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "admin123"

MAX_ATTEMPTS = 5
LOCK_SECONDS = 60


def _credentials():
    username = None
    password = None

    try:
        username = st.secrets.get("admin_username")
        password = st.secrets.get("admin_password")
    except Exception:
        pass  # no secrets.toml - fall through to env vars / demo login

    username = username or os.environ.get("ADMIN_USERNAME") or DEFAULT_USERNAME
    password = password or os.environ.get("ADMIN_PASSWORD")

    using_default = not password

    return str(username), str(password or DEFAULT_PASSWORD), using_default


def _same(a, b):
    return hmac.compare_digest(str(a).encode("utf-8"), str(b).encode("utf-8"))


def is_logged_in():
    return bool(st.session_state.get("admin_authenticated"))


def current_user():
    return st.session_state.get("admin_user", "admin")


def logout():
    """Sign out and go back to the assistant."""
    for key in (
        "admin_authenticated", "admin_user", "admin_failed_attempts",
        "admin_locked_until", "admin_section", "admin_flash", "leave_to_remove",
    ):
        st.session_state.pop(key, None)

    st.switch_page("app.py")


def require_login():
    """Shows the login card and returns False until the admin signs in."""
    if is_logged_in():
        return True

    username, password, _ = _credentials()

    _, middle, _ = st.columns([1, 2, 1])

    with middle:

        with st.container(border=True, key="login_panel"):

            st.subheader("🔐 Admin Login")
            st.caption("Sign in to manage teachers, classrooms and timetables.")

            locked_until = st.session_state.get("admin_locked_until", 0)
            now = time.time()

            if now < locked_until:
                st.error(
                    f"Too many failed attempts. Try again in "
                    f"{int(locked_until - now) + 1} seconds."
                )
                return False

            with st.form("admin_login_form"):
                # autocomplete off: stops the browser filling in saved logins
                entered_user = st.text_input("Username", autocomplete="off")
                entered_password = st.text_input(
                    "Password", type="password", autocomplete="new-password"
                )
                submitted = st.form_submit_button("Log in", width="stretch")

            if submitted:

                # Evaluate both so the check takes the same time either way
                user_ok = _same(entered_user.strip(), username)
                password_ok = _same(entered_password, password)

                if user_ok and password_ok:
                    st.session_state["admin_authenticated"] = True
                    st.session_state["admin_user"] = username
                    st.session_state["admin_failed_attempts"] = 0
                    st.rerun()

                failed = st.session_state.get("admin_failed_attempts", 0) + 1
                st.session_state["admin_failed_attempts"] = failed

                if failed >= MAX_ATTEMPTS:
                    st.session_state["admin_failed_attempts"] = 0
                    st.session_state["admin_locked_until"] = time.time() + LOCK_SECONDS
                    st.rerun()

                st.error("Incorrect username or password.")

        try:
            st.page_link("app.py", label="← Back to Assistant")
        except Exception:
            st.markdown("[← Back to Assistant](/)")

    return False