"""Thin, cached wrappers around pyfabricops for the Workspaces page.

pyfabricops logs API errors and returns None instead of raising, so every call
here captures its log messages and returns (DataFrame, error_message).
"""

import logging
import os
from pathlib import Path

import pandas as pd
import streamlit as st

try:
    import pyfabricops as pf
except ImportError:  # handled by the page
    pf = None

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SPN_VARS = ("FAB_TENANT_ID", "FAB_CLIENT_ID", "FAB_CLIENT_SECRET")


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def _call(fn, *args, **kwargs):
    """Run a pyfabricops call; return (DataFrame, error)."""
    logger = logging.getLogger("pyfabricops")
    cap = _Capture()
    logger.addHandler(cap)
    try:
        out = fn(*args, **kwargs)
    except Exception as e:  # auth errors and similar do raise
        return pd.DataFrame(), f"{type(e).__name__}: {e}"
    finally:
        logger.removeHandler(cap)
    if out is None:
        msg = cap.messages[-1] if cap.messages else None
        return pd.DataFrame(), msg
    if isinstance(out, list):
        out = pd.DataFrame(out)
    return out, None


# ---------- authentication ----------

def connect(method: str, tenant_id: str = "", client_id: str = "", client_secret: str = ""):
    """Configure pyfabricops auth and verify it by listing workspaces. Returns (ok, error)."""
    if method == "browser":
        pf.set_auth_provider("oauth")
    elif method == "spn":
        # Kept in this process's memory only; never written to disk.
        os.environ["FAB_TENANT_ID"] = tenant_id.strip()
        os.environ["FAB_CLIENT_ID"] = client_id.strip()
        os.environ["FAB_CLIENT_SECRET"] = client_secret.strip()
        pf.set_auth_provider("env", credential_type="spn")
    elif method == "dotenv":
        from dotenv import load_dotenv
        load_dotenv(PROJECT_ROOT / ".env", override=False)
        missing = [v for v in SPN_VARS if not os.getenv(v)]
        if missing:
            return False, f"Missing in .env or environment: {', '.join(missing)}"
        pf.set_auth_provider("env", credential_type="spn")
    df, err = _call(pf.list_workspaces)
    if err or df is None:
        return False, err or "Could not list workspaces with these credentials."
    return True, None


def disconnect(method: str, set_by_app: bool):
    if method == "spn" and set_by_app:
        for v in SPN_VARS:
            os.environ.pop(v, None)
    if method == "browser":
        try:
            pf.clear_token_cache()
        except Exception:
            pass
    st.cache_data.clear()


# ---------- cached reads (auth_key keeps different sign-ins apart) ----------

@st.cache_data(ttl=300, show_spinner=False)
def workspaces(auth_key: str):
    return _call(pf.list_workspaces)


@st.cache_data(ttl=300, show_spinner=False)
def capacities(auth_key: str):
    return _call(pf.list_capacities)


@st.cache_data(ttl=300, show_spinner=False)
def items(auth_key: str, workspace_id: str):
    return _call(pf.list_items, workspace_id)


@st.cache_data(ttl=300, show_spinner=False)
def role_assignments(auth_key: str, workspace_id: str):
    return _call(pf.list_workspace_role_assignments, workspace_id)


@st.cache_data(ttl=120, show_spinner=False)
def refreshes(auth_key: str, workspace_id: str, model_id: str, top: int = 15):
    return _call(pf.get_semantic_model_refreshes, workspace_id, model_id, top=top)


@st.cache_data(ttl=600, show_spinner=False)
def model_definition(auth_key: str, workspace_id: str, model_id: str):
    """Raw semantic model definition (TMSL or TMDL parts). Returns (dict|None, error)."""
    df, err = _call(lambda: _as_df(pf.get_semantic_model_definition(workspace_id, model_id)))
    return (df.attrs.get("raw") if not err else None), err


@st.cache_data(ttl=600, show_spinner=False)
def report_definition(auth_key: str, workspace_id: str, report_id: str):
    df, err = _call(lambda: _as_df(pf.get_report_definition(workspace_id, report_id)))
    return (df.attrs.get("raw") if not err else None), err


def _as_df(raw):
    """Wrap a dict result so _call's None/error handling applies; the dict rides along in attrs."""
    if raw is None:
        return None
    out = pd.DataFrame()
    out.attrs["raw"] = raw
    return out


@st.cache_data(ttl=300, show_spinner=False)
def gateways(auth_key: str):
    return _call(pf.list_gateways)


@st.cache_data(ttl=300, show_spinner=False)
def connections(auth_key: str):
    return _call(pf.list_connections)


@st.cache_data(ttl=300, show_spinner=False)
def powerbi(auth_key: str, endpoint: str):
    """GET a Power BI REST endpoint (relative to /v1.0/myorg). Returns (DataFrame, error)."""
    from pyfabricops.api.api import api_request

    def go():
        res = api_request(endpoint, audience="powerbi")
        if res is None:
            return None
        if isinstance(res, dict):
            res = res.get("value", [res])
        return pd.json_normalize(res, sep="_") if res else pd.DataFrame()
    return _call(go)
