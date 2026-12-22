# Online version of the website: asks for APP_PASSWORD, then opens app.py.
# On your own PC keep using frontend/app.py (no password).
import hmac
import os
import runpy
import time
from pathlib import Path

import streamlit as st

PASSWORD = os.getenv("APP_PASSWORD", "").strip()

if not st.session_state.get("logged_in"):
    st.title("ProductPilot")
    st.caption("Autonomous AI Product Manager")
    if not PASSWORD:
        st.error("APP_PASSWORD is not set on the server.")
        st.stop()
    with st.form("login"):
        typed = st.text_input("Password", type="password").strip()
        clicked = st.form_submit_button("Log in", type="primary")
    if clicked and hmac.compare_digest(typed.encode(), PASSWORD.encode()):
        st.session_state["logged_in"] = True
        st.rerun()
    elif clicked:
        time.sleep(1)  # slows down password guessing
        st.error("Wrong password.")
    st.stop()

runpy.run_path(str(Path(__file__).with_name("app.py")), run_name="__main__")
