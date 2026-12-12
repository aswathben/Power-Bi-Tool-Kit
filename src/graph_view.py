"""Render the reusable layered graph (src/graph.html)."""

import json
from pathlib import Path

import streamlit as st

_TEMPLATE = Path(__file__).with_name("graph.html")


def render_graph(data: dict, height: int = 680):
    # Labels and props are escaped in the template; "</" is escaped so the JSON can't close the script tag.
    payload = json.dumps(data, default=str).replace("</", "<\\/")
    st.iframe(_TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", payload), height=height)
