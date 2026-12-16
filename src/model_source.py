"""'Which model?' picker shared by the analysis pages: PBIX upload, live model, or demo."""

import streamlit as st

from src.model_info import ModelInfo, demo, from_pbix
from src.shared_files import MAIN, shared_upload


@st.cache_data(show_spinner=False, max_entries=6)
def _load_pbix(data: bytes, name: str) -> ModelInfo:
    return from_pbix(data, name)


@st.cache_data(show_spinner=False)
def _demo() -> ModelInfo:
    return demo()


def pick_model(key: str, label: str = "Model source", slot: str = MAIN) -> ModelInfo | None:
    live = st.session_state.get("live_model")
    options = ["upload"] + (["live"] if live else []) + ["demo"]
    names = {"upload": ":material/upload_file: Upload PBIX",
             "live": f":material/cloud: Live: {live.name}" if live else "",
             "demo": ":material/science: Demo model"}
    default = "live" if live and slot == MAIN and st.session_state.get("model_default", "live") == "live" else "upload"
    src = st.segmented_control(label, options, format_func=names.get, key=f"{key}_src",
                               default=default)
    if src == "live" and live:
        return live
    if src == "demo":
        return _demo()
    up = shared_upload(slot, label_visibility="collapsed")
    if up is None:
        st.caption("Upload a PBIX file, pick the demo model, or load a live model from the Workspaces page.")
        return None
    with st.spinner(f"Reading {up.name}…"):
        try:
            return _load_pbix(up.getvalue(), up.name.removesuffix(".pbix"))
        except Exception as e:
            st.error(f"Couldn't read this PBIX file: {e}", icon=":material/error:")
            return None
