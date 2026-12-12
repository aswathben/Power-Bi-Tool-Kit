"""Shared red/grey look for the newer pages: banner, stat tiles, bars, cards."""

import html

import pandas as pd
import streamlit as st

RED, RED_DARK, RED_SOFT = "#D71920", "#A8121A", "#FDECEC"
INK, G7, G5, G3, G1 = "#1E2024", "#4A4E55", "#80858D", "#D5D8DC", "#F2F3F5"

_ICONS = {
    "heart": '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/><path d="M3.2 12h4.3l1.5-3 3 6 1.5-3h7.3"/>',
    "tree": '<circle cx="5" cy="6" r="2.5"/><circle cx="5" cy="18" r="2.5"/><circle cx="19" cy="12" r="2.5"/><path d="M7.5 6h4a3 3 0 0 1 3 3v0a3 3 0 0 0 2 2.8M7.5 18h4a3 3 0 0 0 3-3v0a3 3 0 0 1 2-2.8"/>',
    "diff": '<path d="M12 3v14"/><path d="M5 10h14"/><path d="M5 21h14"/>',
    "doc": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h6"/>',
    "refresh": '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
    "lineage": '<rect x="2" y="9" width="6" height="6" rx="1.5"/><rect x="16" y="3" width="6" height="6" rx="1.5"/><rect x="16" y="15" width="6" height="6" rx="1.5"/><path d="M8 12h4m0 0V6h4m-4 6v6h4"/>',
    "gateway": '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
}

CSS = f"""
<style>
.ux-hero {{ background: linear-gradient(120deg, {RED} 0%, {RED_DARK} 100%); color:#fff; border-radius:18px;
  padding:22px 28px; margin-bottom:16px; position:relative; overflow:hidden; }}
.ux-hero:after {{ content:""; position:absolute; right:-70px; top:-70px; width:240px; height:240px; border-radius:50%; background:#fff; opacity:.08; }}
.ux-hero .t {{ font-weight:800; font-size:clamp(1.4rem, 3.5vw, 2.4rem); line-height:1.2; display:flex; align-items:center; flex-wrap:wrap; gap:0; }}
.ux-hero .s {{ margin-top:6px; font-size:15px; color:#FFE3E4; }}
.ux-tile {{ display:inline-flex; align-items:center; justify-content:center; width:1.5em; height:1.5em; border-radius:.35em;
  background:rgba(255,255,255,.18); border:1px solid rgba(255,255,255,.35); margin-right:.45em; flex:none; }}
.ux-badge {{ display:inline-block; background:#fff; color:{RED}; font-size:11px; font-weight:800; padding:3px 9px;
  border-radius:999px; margin-left:12px; letter-spacing:.05em; }}
.ux-grid {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(150px, 1fr)); gap:12px; margin:6px 0 14px; }}
.ux-stat {{ background:#fff; border:1px solid {G3}; border-radius:12px; padding:12px 14px; position:relative; }}
.ux-stat:before {{ content:""; position:absolute; left:0; top:12px; bottom:12px; width:3px; border-radius:3px; background:{G3}; }}
.ux-stat.hot:before {{ background:{RED}; }}
.ux-stat .l {{ font-size:11px; font-weight:700; letter-spacing:.06em; text-transform:uppercase; color:{G5}; }}
.ux-stat .v {{ font-size:26px; font-weight:700; color:{INK}; line-height:1.2; margin-top:4px; }}
.ux-stat .d {{ font-size:12px; color:{G5}; }}
.ux-card {{ background:#fff; border:1px solid {G3}; border-radius:14px; padding:16px 18px; margin-bottom:12px; }}
.ux-card h4 {{ margin:0 0 10px; padding:0; font-size:15px; font-weight:700; color:{INK}; }}
.ux-bar {{ display:grid; grid-template-columns:minmax(90px, 170px) 1fr 44px; align-items:center; gap:10px; font-size:13px; color:{G7}; padding:5px 0; }}
.ux-bar span:first-child {{ white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.ux-track {{ height:8px; background:{G1}; border-radius:999px; overflow:hidden; }}
.ux-fill {{ height:100%; background:{G5}; border-radius:999px; }}
.ux-fill.top {{ background:{RED}; }}
.ux-n {{ text-align:right; font-weight:600; color:{INK}; }}
.ux-muted {{ font-size:13px; color:{G5}; line-height:1.5; }}
.ux-tag {{ display:inline-block; font-size:11px; font-weight:700; padding:2px 8px; border-radius:999px; }}
.ux-tag.red {{ background:{RED_SOFT}; color:{RED_DARK}; }}
.ux-tag.grey {{ background:{G1}; color:{G7}; }}
.ux-tag.dark {{ background:{INK}; color:#fff; }}
div[data-testid="stTabs"] button[aria-selected="true"] p {{ color:{RED}; font-weight:700; }}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"] {{ background-color:{RED}; }}
</style>
"""


def esc(v) -> str:
    return html.escape(str(v))


def setup(title: str, icon: str):
    st.set_page_config(page_title=title, page_icon=icon, layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)


def hero(title: str, sub: str, icon: str = "doc", badge: str | None = None, extra_html: str = ""):
    svg = (f'<svg width="0.9em" height="0.9em" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" '
           f'stroke-linecap="round" stroke-linejoin="round">{_ICONS.get(icon, _ICONS["doc"])}</svg>')
    b = f'<span class="ux-badge">{esc(badge)}</span>' if badge else ""
    st.markdown(f'<div class="ux-hero"><div class="t"><span class="ux-tile">{svg}</span>{esc(title)}{b}</div>'
                f'<div class="s">{esc(sub)}</div>{extra_html}</div>', unsafe_allow_html=True)


def stats(cells):
    """cells: iterable of (label, value, hot[, detail])."""
    out = []
    for c in cells:
        label, value, hot = c[0], c[1], c[2]
        detail = f'<div class="d">{esc(c[3])}</div>' if len(c) > 3 and c[3] else ""
        out.append(f'<div class="ux-stat{" hot" if hot else ""}"><div class="l">{esc(label)}</div>'
                   f'<div class="v">{esc(value)}</div>{detail}</div>')
    st.markdown(f'<div class="ux-grid">{"".join(out)}</div>', unsafe_allow_html=True)


def bars(counts: pd.Series, title: str, label=lambda k: k, limit: int = 12):
    if counts is None or counts.empty:
        return
    counts = counts.sort_values(ascending=False).head(limit)
    peak = max(float(counts.max()), 1)
    rows = "".join(
        f'<div class="ux-bar"><span title="{esc(label(k))}">{esc(label(k))}</span><div class="ux-track">'
        f'<div class="ux-fill{" top" if i == 0 else ""}" style="width:{float(n) / peak * 100:.0f}%"></div></div>'
        f'<span class="ux-n">{n:g}</span></div>' for i, (k, n) in enumerate(counts.items()))
    st.markdown(f'<div class="ux-card"><h4>{esc(title)}</h4>{rows}</div>', unsafe_allow_html=True)


def card(title: str, body_html: str):
    st.markdown(f'<div class="ux-card"><h4>{esc(title)}</h4>{body_html}</div>', unsafe_allow_html=True)


def tint_status(df: pd.DataFrame, column: str, bad=("Failed", "High", "Removed"), warn=("Medium", "Changed"), good=()):
    def f(v):
        if v in bad:
            return f"background-color:{RED_SOFT};color:{RED_DARK};font-weight:600"
        if v in warn:
            return f"color:{INK};font-weight:600"
        if v in good:
            return f"color:{G5}"
        return ""
    if column not in df.columns:
        return df
    return df.style.map(f, subset=[column])


def need_connection():
    """Stop the page with a friendly message when not signed in to Fabric."""
    if not st.session_state.get("fab_connected"):
        st.info("Sign in on the Workspaces page first. This page uses the same connection.", icon=":material/link_off:")
        page_link("app_pages/workspaces.py", label="Go to Workspaces", icon=":material/cloud:")
        st.stop()
    return st.session_state["fab_auth_key"]


def page_link(page: str, label: str, icon: str | None = None):
    """st.page_link that degrades to plain text when the page isn't registered (e.g. a page run on its own)."""
    try:
        st.page_link(page, label=label, icon=icon)
    except Exception:
        st.caption(f"Open **{label}** from the sidebar.")


def md_inline(text: str) -> str:
    """Escape text, then turn **bold** and `code` into HTML (for short explanation lines)."""
    import re
    s = esc(text)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"`(.+?)`", rf'<code style="background:{G1};padding:1px 5px;border-radius:5px;font-size:12.5px">\1</code>', s)
    return s
