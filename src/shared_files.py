"""PBIX uploads shared by every page.

Streamlit forgets a file_uploader's file when you leave its page, so uploads are copied into
session state under plain (non-widget) keys. They stay there until the user clears them.
"""

import hashlib
import io

import streamlit as st

MAIN, COMPARE, BATCH = "pbix_main", "pbix_compare", "pbix_batch"
_SLOTS = (MAIN, COMPARE, BATCH)
# Results, edits and filters that pages derive from a file.
_DERIVED = ("pv_", "hc_", "dd_", "doc_", "mdl_", "dxf_", "cmp", "mv_", "multi_", "fix_", "rl_")
_KEEP = ("pv_custom", "pv_reset")  # files the user pasted, and the editor's version counter


class SharedFile(io.BytesIO):
    """Behaves like Streamlit's UploadedFile."""

    def __init__(self, name: str, data: bytes):
        super().__init__(data)
        self.name, self.size = name, len(data)


def _files(slot: str) -> list[SharedFile]:
    return [SharedFile(n, d) for n, d in st.session_state.get(slot, [])]


def _new_uploader(slot: str) -> None:
    st.session_state[f"{slot}_n"] = st.session_state.get(f"{slot}_n", 0) + 1


def _remove(slot: str, index: int) -> None:
    st.session_state[slot] = [f for i, f in enumerate(st.session_state.get(slot, [])) if i != index]


def file_key(f) -> str:
    """A cheap key that changes when the file does. A PBIX is a zip: its tail lists a checksum of every part."""
    data = f.getvalue()
    h = hashlib.blake2b(data[:1 << 20], digest_size=16)
    h.update(data[-(1 << 20):])
    return f"{getattr(f, 'name', '')}|{len(data)}|{h.hexdigest()}"


@st.cache_resource(max_entries=3, show_spinner=False)
def _pbix_model(key: str, _data: bytes):
    try:
        from pbixray.core import PBIXRay
    except ImportError:
        return None, "pbixray is not installed"
    try:
        return PBIXRay(io.BytesIO(_data)), None
    except Exception as e:  # e.g. a report with no embedded model: remember that too
        return None, str(e)


def pbix_model(f):
    """(PBIXRay model or None, error or None), read once per file instead of on every click."""
    return _pbix_model(file_key(f), f.getvalue())


@st.cache_data(max_entries=8, show_spinner=False)
def _report_metadata(key: str, _data: bytes):
    from src.report import extract_report_metadata
    return extract_report_metadata(io.BytesIO(_data))


def report_metadata(f) -> dict:
    """extract_report_metadata, read once per file."""
    return _report_metadata(file_key(f), f.getvalue())


def clear_all() -> None:
    """Forget every uploaded PBIX and what was worked out from it. Sign-in and live models stay."""
    from src.model_source import _load_pbix

    ss = st.session_state
    for key in list(ss.keys()):
        if key in _SLOTS or (str(key).startswith(_DERIVED) and key not in _KEEP):
            del ss[key]
    ss.pop("model_default", None)
    ss["pv_reset"] = ss.get("pv_reset", 0) + 1
    for slot in _SLOTS:
        _new_uploader(slot)
    _load_pbix.clear()
    _pbix_model.clear()
    _report_metadata.clear()


def _clear_button(slot: str) -> None:
    st.button("Clear all", icon=":material/delete_sweep:", key=f"{slot}_clear", on_click=clear_all,
              help="Remove the uploaded PBIX files, results and unsaved edits from every page, so you can start with another file.")


def shared_upload(slot: str = MAIN, label: str = "PBIX file", label_visibility: str = "visible") -> SharedFile | None:
    """One PBIX, kept across pages: an uploader until there is a file, then its name and a clear button."""
    ss = st.session_state
    files = _files(slot)
    if files:
        with st.container(horizontal=True, vertical_alignment="center", border=True):
            size = files[0].size / 1024
            size = f"{size / 1024:,.1f} MB" if size >= 1024 else f"{size:,.0f} KB"
            st.markdown(f":material/description: **{files[0].name.replace('*', '')}** · {size}")
            if slot == MAIN:
                _clear_button(slot)
            else:
                st.button("Remove", icon=":material/close:", key=f"{slot}_remove", on_click=_remove, args=(slot, 0))
        return files[0]
    up = st.file_uploader(label, type="pbix", key=f"{slot}_up_{ss.get(f'{slot}_n', 0)}", label_visibility=label_visibility)
    if up is None:
        return None
    ss[slot] = [(up.name, up.getvalue())]
    if slot == MAIN:
        ss["model_default"] = "upload"  # the newest source wins over a live model
    _new_uploader(slot)
    st.rerun()


def shared_uploads(label: str, help: str | None = None) -> list[SharedFile]:
    """Several PBIX files for the multi-file pages. New uploads are added to the list."""
    ss = st.session_state
    ups = st.file_uploader(label, type="pbix", accept_multiple_files=True, help=help, key=f"{BATCH}_up_{ss.get(f'{BATCH}_n', 0)}")
    if ups:
        have = list(ss.get(BATCH, []))
        for up in ups:
            item = (up.name, up.getvalue())
            if item not in have:
                have.append(item)
        ss[BATCH] = have
        _new_uploader(BATCH)
        st.rerun()
    files = _files(BATCH)
    if files:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(f"**{len(files)} file(s) selected**")
            _clear_button(BATCH)
        with st.expander("View selected files"):
            for i, f in enumerate(files):
                with st.container(horizontal=True, vertical_alignment="center"):
                    st.markdown(f"{i + 1}. {f.name}")
                    st.button("Remove", icon=":material/close:", key=f"{BATCH}_remove_{i}", on_click=_remove, args=(BATCH, i))
    return files
