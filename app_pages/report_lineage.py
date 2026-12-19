import io

import pandas as pd
import streamlit as st

from src import report_lineage as rl
from src import ui
from src.model_source import pick_model

ui.setup("Report lineage", ":material/device_hub:")
ui.hero("Report lineage", "Which measures each visual uses, page by page. Click a measure to see its DAX.", icon="lineage")

mi = pick_model("rl")
if mi is None:
    st.stop()
if not mi.report or mi.report.get("visuals") is None or mi.report["visuals"].empty:
    st.info("This model has no report pages to trace. Upload a PBIX that contains a report, or analyse a report on the "
            "Workspaces page.", icon=":material/info:")
    st.stop()

lin = rl.build(mi)
per_page = rl.page_summary(lin)
measures = rl.measure_summary(lin)
fields = rl.table(lin)
nodes = lin["nodes"].values()
used = {d for k in lin["visuals"] for d in rl.upstream(lin, k)}
unused = [m["name"] for m in mi.measures if f"m:{m['name']}" not in used]
unknown = sum(1 for n in nodes if n["kind"] == "unknown")

ui.stats([("Pages", len(lin["pages"]), False), ("Visuals with data", sum(not v.get("filters") for v in lin["visuals"].values()), False),
          ("Measures on visuals", int((measures["On visuals directly"] > 0).sum()) if not measures.empty else 0, True),
          ("Measures incl. nested", int((measures["Visuals incl. nested"] > 0).sum()) if not measures.empty else 0, False),
          ("Measures not on any visual", len(unused), False),
          ("Fields not in model", unknown, unknown > 0, "see the Fields tab")])

t_view, t_pages, t_measures, t_fields = st.tabs([":material/account_tree: Lineage", ":material/description: By page",
                                                 ":material/function: Measures", ":material/table_rows: Fields"])
with t_view:
    st.caption("Pick a page or a visual on the left. Click any box to trace it, or a measure to see its DAX. "
               "Search finds visuals by title, type or the measures they use.")
    rl.render(lin)
with t_pages:
    st.caption("What each page needs, for estimating a rebuild or test. Nested measures are the measures behind the ones on the visuals.")
    st.dataframe(per_page, hide_index=True, width="stretch")
with t_measures:
    q = st.text_input("Find a measure", key="rl_mq", placeholder="Measure name", icon=":material/search:", label_visibility="collapsed")
    view = measures[measures["Measure"].str.contains(q, case=False, regex=False)] if q else measures
    st.dataframe(view, hide_index=True, width="stretch",
                 column_config={"DAX": st.column_config.TextColumn(width="large")})
    if unused:
        with st.expander(f"{len(unused)} measures are not used by any visual", icon=":material/visibility_off:"):
            st.markdown("\n".join(f"- {n}" for n in sorted(unused)))
with t_fields:
    f1, f2 = st.columns([1, 2])
    page = f1.selectbox("Page", ["All pages"] + [p["name"] for p in lin["pages"]], key="rl_page")
    kinds = f2.segmented_control("Kind", ["Measure", "Column", "Unknown"], selection_mode="multi",
                                 default=["Measure", "Column", "Unknown"], key="rl_kinds")
    view = fields if page == "All pages" else fields[fields["Page"] == page]
    view = view[view["Kind"].isin(kinds or []) | (view["Kind"] == "")]
    st.dataframe(view, hide_index=True, width="stretch", column_config={"DAX": st.column_config.TextColumn(width="large")})
    if unknown:
        st.caption("**Unknown** fields are in the report but not found in the model: a live connection, a field parameter, "
                   "or a table that was renamed or deleted.")

buf = io.BytesIO()
with pd.ExcelWriter(buf, engine="openpyxl") as w:
    per_page.to_excel(w, index=False, sheet_name="By page")
    measures.to_excel(w, index=False, sheet_name="Measures")
    fields.to_excel(w, index=False, sheet_name="Visual fields")
    pd.DataFrame({"Measure": sorted(unused)}).to_excel(w, index=False, sheet_name="Unused measures")
st.download_button("Download report lineage (Excel)", buf.getvalue(), f"{mi.name}_report_lineage.xlsx", icon=":material/download:",
                   type="primary", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
