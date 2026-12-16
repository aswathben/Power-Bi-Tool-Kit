import io

import pandas as pd
import streamlit as st

from src import compare, ui
from src.model_source import _demo, pick_model
from src.shared_files import COMPARE

ui.setup("Compare files", ":material/compare_arrows:")
ui.hero("Compare files", "What changed between two versions of a report, such as dev and prod.", icon="diff")

use_demo = st.toggle("Use the demo pair", value=False, help="Compares the demo model with a changed copy, to show how this page works.")
if use_demo:
    a = _demo()
    b = compare.demo_changed(a)
else:
    ca, cb = st.columns(2, gap="large")
    with ca:
        st.markdown("**Before** (for example prod)")
        a = pick_model("cmpA", label="Before")
    with cb:
        st.markdown("**After** (for example dev)")
        b = pick_model("cmpB", label="After", slot=COMPARE)
    if a is None or b is None:
        st.stop()

diffs = compare.compare(a, b)
summ = compare.summary(diffs)
tot = summ[["Added", "Removed", "Changed"]].sum()
st.markdown(f"<div class='ux-muted' style='margin:4px 0 8px'><b>{ui.esc(a.name)}</b> → <b>{ui.esc(b.name)}</b></div>",
            unsafe_allow_html=True)
ui.stats([("Added", int(tot["Added"]), False), ("Removed", int(tot["Removed"]), tot["Removed"] > 0),
          ("Changed", int(tot["Changed"]), tot["Changed"] > 0)]
         + [(r["Area"], r["Added"] + r["Removed"] + r["Changed"], False, f"+{r['Added']} −{r['Removed']} ~{r['Changed']}")
            for _, r in summ.iterrows()])

if tot.sum() == 0:
    st.success("No differences found in tables, columns, measures, relationships or pages.", icon=":material/check_circle:")
    st.stop()

only = st.segmented_control("Show", ["Added", "Removed", "Changed"], selection_mode="multi",
                            default=["Added", "Removed", "Changed"], key="cmp_show")
tabs = st.tabs([f"{k} · {len(v)}" for k, v in diffs.items()])
for tab, (area, df) in zip(tabs, diffs.items()):
    with tab:
        view = df[df["Change"].isin(only or [])]
        if view.empty:
            st.caption("No differences here.")
            continue
        if area == "Measures":
            st.dataframe(ui.tint_status(view[["Change", "Object"]], "Change", bad=("Removed",), warn=("Changed",)),
                         hide_index=True, width="stretch")
            for _, r in view.iterrows():
                icon = {"Added": ":material/add_circle:", "Removed": ":material/remove_circle:", "Changed": ":material/edit:"}[r["Change"]]
                with st.expander(f"{r['Object']}", icon=icon):
                    if r["Change"] == "Changed":
                        st.code(compare.unified(r["Before"], r["After"]) or "(formatting or format string changed)", language="diff")
                    else:
                        st.code(r["After"] or r["Before"], language="sql")
        else:
            st.dataframe(ui.tint_status(view, "Change", bad=("Removed",), warn=("Changed",)), hide_index=True, width="stretch")

buf = io.BytesIO()
with pd.ExcelWriter(buf, engine="openpyxl") as w:
    summ.to_excel(w, index=False, sheet_name="Summary")
    for k, v in diffs.items():
        v.to_excel(w, index=False, sheet_name=k)
st.download_button("Download comparison (Excel)", buf.getvalue(), "comparison.xlsx", icon=":material/download:", type="primary",
                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
