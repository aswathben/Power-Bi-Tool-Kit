import html
import pandas as pd
import streamlit as st

from src.model_diagram import render_model_diagram
from src.model_info import to_diagram_data
from src.model_source import pick_model

st.set_page_config(page_title="Modelling", page_icon=":material/schema:", layout="wide")

st.markdown("""
<style>
.mdl-hero { background: linear-gradient(120deg, #D71920 0%, #A8121A 100%); color:#fff; border-radius:18px;
  padding:22px 28px; margin-bottom:16px; position:relative; overflow:hidden; }
.mdl-hero:after { content:""; position:absolute; right:-70px; top:-70px; width:240px; height:240px; border-radius:50%;
  background:#fff; opacity:.08; }
.mdl-hero .t { font-weight:800; font-size:clamp(1.4rem, 3.5vw, 2.4rem); line-height:1.2; display:flex; align-items:center; }
.mdl-hero .s { margin-top:6px; font-size:15px; color:#FFE3E4; }
.mdl-tile { display:inline-flex; align-items:center; justify-content:center; width:1.5em; height:1.5em; border-radius:.35em;
  background:rgba(255,255,255,.18); border:1px solid rgba(255,255,255,.35); margin-right:.45em; flex:none; }
.mdl-stats { display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:12px; margin:4px 0 14px; }
.mdl-stat { background:#fff; border:1px solid #D5D8DC; border-radius:12px; padding:10px 14px; position:relative; }
.mdl-stat:before { content:""; position:absolute; left:0; top:10px; bottom:10px; width:3px; border-radius:3px; background:#D5D8DC; }
.mdl-stat.hot:before { background:#D71920; }
.mdl-stat .l { font-size:11px; font-weight:700; letter-spacing:.06em; text-transform:uppercase; color:#80858D; }
.mdl-stat .v { font-size:24px; font-weight:700; color:#1E2024; line-height:1.2; }
.mdl-demo { display:inline-block; background:#fff; color:#D71920; font-size:11px; font-weight:800; padding:3px 9px;
  border-radius:999px; margin-left:12px; letter-spacing:.05em; vertical-align:middle; }
div[data-testid="stFileUploaderDropzone"] { border-radius:14px; }
</style>
""", unsafe_allow_html=True)

ICON = ('<svg width="0.9em" height="0.9em" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" '
        'stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="8" height="7" rx="1.5"/>'
        '<rect x="14" y="3" width="8" height="7" rx="1.5"/><rect x="8" y="14" width="8" height="7" rx="1.5"/>'
        '<path d="M6 10v2h12v-2M12 12v2"/></svg>')

hero = st.empty()  # banner goes above the controls, filled once we know the model name
controls = st.columns([3, 1, 1], vertical_alignment="bottom")
with controls[0]:
    mi = pick_model("mdl")
with controls[1]:
    show_auto = st.toggle("Date tables", value=False, help="Show Power BI's hidden LocalDateTable tables")
with controls[2]:
    height = st.select_slider("Canvas height", options=[560, 680, 760, 880, 1000], value=760)

if mi is None:
    hero.markdown(
        f'<div class="mdl-hero"><div class="t"><span class="mdl-tile">{ICON}</span>Modelling</div>'
        '<div class="s">Upload a PBIX file, pick the demo, or load a live model from Workspaces</div></div>',
        unsafe_allow_html=True)
    st.stop()
demo = mi.source == "demo"
data = to_diagram_data(mi, include_auto_dates=show_auto)
title = html.escape(mi.name) + (" · live" if mi.source == "live" else "")

badge = '<span class="mdl-demo">DEMO DATA</span>' if demo else ""
hero.markdown(
    f'<div class="mdl-hero"><div class="t"><span class="mdl-tile">{ICON}</span>Modelling{badge}</div>'
    f'<div class="s">{title} · drag tables to arrange, click a line to see the relationship</div></div>',
    unsafe_allow_html=True,
)

n_tables = len(data["tables"])
n_cols = sum(1 for t in data["tables"] for c in t["columns"] if c["kind"] == "column")
n_rels = len(data["relationships"])
n_inactive = sum(1 for r in data["relationships"] if not r["active"])
st.markdown(
    '<div class="mdl-stats">'
    f'<div class="mdl-stat"><div class="l">Tables</div><div class="v">{n_tables}</div></div>'
    f'<div class="mdl-stat"><div class="l">Columns</div><div class="v">{n_cols}</div></div>'
    f'<div class="mdl-stat hot"><div class="l">Relationships</div><div class="v">{n_rels}</div></div>'
    f'<div class="mdl-stat{" hot" if n_inactive else ""}"><div class="l">Inactive</div><div class="v">{n_inactive}</div></div>'
    '</div>',
    unsafe_allow_html=True,
)

render_model_diagram(data, height=height)

with st.expander("Relationships as a table", icon=":material/table_rows:"):
    if data["relationships"]:
        df = pd.DataFrame(data["relationships"]).rename(columns={
            "from_table": "From table", "from_column": "From column", "to_table": "To table", "to_column": "To column",
            "cardinality": "Cardinality", "cross_filter": "Cross filter", "active": "Active"})
        st.dataframe(df[["From table", "From column", "To table", "To column", "Cardinality", "Cross filter", "Active"]],
                     hide_index=True, width="stretch")
    else:
        st.caption("No relationships in this model.")


