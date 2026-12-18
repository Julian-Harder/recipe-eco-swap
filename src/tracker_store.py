"""Keep the tracker history in the user's browser (localStorage), through a tiny Streamlit component.

The history lives in st.session_state["tracker_history"] while the app runs. On the first run the stored copy
is read and merged in (receipts added before it arrived are kept); after that, every change is written back.
Nothing is written until the stored copy has been read, so a slow browser cannot erase a saved history.
"""
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import streamlit as st
from streamlit.components.v1 import declare_component

from tracker import empty_history, export_history, merge, validate_history

STORAGE_KEY = "ecoswap-tracker-v1"
_store = declare_component("local_store", path=str(Path(__file__).with_name("components") / "local_store"))


def history() -> dict:
    return st.session_state.setdefault("tracker_history", empty_history())


def sync() -> str:
    """Load once, then save on change. Returns "loading", "saved" or "unavailable" for a status line."""
    state = st.session_state
    current = history()
    if not state.get("tracker_loaded"):
        nonce = state.setdefault("tracker_load_nonce", uuid4().hex)
        reply = _store(mode="load", storage_key=STORAGE_KEY, nonce=nonce, default=None, key="tracker_store_load")
        if not isinstance(reply, dict) or reply.get("nonce") != nonce:
            return "loading"
        if reply.get("error"):
            state["tracker_loaded"] = "unavailable"
            return "unavailable"
        stored = None
        if isinstance(reply.get("value"), str):
            try:
                stored = validate_history(json.loads(reply["value"]))
            except (ValueError, json.JSONDecodeError):
                state["tracker_store_warning"] = "The saved tracker in this browser could not be read, so it was replaced."
        state["tracker_history"] = current = merge(stored, current) if stored else current
        state["tracker_loaded"] = True
    if state.get("tracker_loaded") == "unavailable":
        return "unavailable"
    payload = export_history(current).decode("utf-8")
    digest = hashlib.sha256(payload.encode()).hexdigest()
    _store(mode="save", storage_key=STORAGE_KEY, value=payload, nonce=digest, default=None, key="tracker_store_save")
    return "saved"
