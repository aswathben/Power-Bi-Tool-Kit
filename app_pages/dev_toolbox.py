import io

import pandas as pd
import streamlit as st

from src import dev_tools as dt
from src import ui
from src.model_source import pick_model

ui.setup("Developer toolbox", ":material/construction:")
ui.hero("Developer toolbox", "Where a field is used, what a rename touches, what's missing before handover, "
        "and a ready-made DAX query for any measure.", icon="tree")

mi = pick_model("dev")
if mi is None:
    st.stop()


@st.cache_data(show_spinner=False, max_entries=4, hash_funcs={type(mi): lambda m: (m.name, m.source, id(m))})
def _usage(model):
    return dt.usage(model)


uses = _usage(mi)
keys = dt.objects(mi)
counts = dt.usage_counts(mi, uses)


def pick(label: str, key: str, measures_only: bool = False):
    options = [k for k in keys if k[0] == "m"] if measures_only else keys
    if not options:
        st.info("This model has no measures." if measures_only else "This model has no measures or columns.",
                icon=":material/info:")
        return None
    total = dict(zip(counts["Object"], counts["Total"]))
    start = max(range(len(options)), key=lambda i: total.get(dt.label(options[i]), 0))  # open on the most used one
    return st.selectbox(label, options, key=key, format_func=lambda k: f"{dt.label(k)}  ·  "
                        f"{'measure' if k[0] == 'm' else 'column'}", placeholder="Type to search", index=start)


t_where, t_rename, t_handover, t_query = st.tabs([":material/travel_explore: Where is this used?",
                                                   ":material/drive_file_rename_outline: Rename impact",
                                                   ":material/assignment_turned_in: Handover gaps",
                                                   ":material/terminal: DAX query"])

with t_where:
    key = pick("Measure or column", "dev_where")
    if key:
        mine = uses[uses["Key"] == key].drop(columns=["Key", "Object"])
        c = counts[counts["Object"] == dt.label(key)].iloc[0]
        ui.stats([("In DAX", int(c["In DAX"]), False), ("On visuals", int(c["On visuals"]), False),
                  ("In filters", int(c["In filters"]), False), ("In relationships", int(c["In relationships"]), False)])
        if mine.empty:
            st.info(f"{dt.label(key)} isn't used anywhere in this model or its report.", icon=":material/info:")
        else:
            st.dataframe(mine.loc[:, (mine != "").any()], hide_index=True, width="stretch")  # drop Detail when empty
        if not mi.report:
            st.caption("This model has no report, so visuals and filters aren't counted.")
    with st.expander("Usage of every measure and column", icon=":material/leaderboard:"):
        st.caption("Sort by Total to find the most reused fields, or the ones nothing uses. Sort-by columns and "
                   "other reports on the same dataset aren't counted.")
        st.dataframe(counts, hide_index=True, width="stretch")

with t_rename:
    key = pick("Measure or column to rename", "dev_rename")
    if key:
        old = key[1] if key[0] == "m" else key[2]
        new = st.text_input("New name", key=f"dev_new_{dt.label(key)}", placeholder=old)
        problem = dt.name_clash(mi, key, new) if new else None
        if problem and new:
            st.warning(problem, icon=":material/warning:")
        preview = dt.rename_preview(mi, key, new or old)
        visuals = uses[(uses["Key"] == key) & ~uses["Used in"].isin(dt.DAX_USES)].drop(columns=["Key", "Object"])
        ui.stats([("DAX expressions", len(preview), False), ("References", int(preview["References"].sum()), False),
                  ("Visuals, filters and relationships", len(visuals), False)])
        st.caption("Power BI Desktop updates DAX in the open file when you rename. This list matters for reports "
                   "connected to this dataset, Excel files, and edits to TMDL or PBIP files by hand, which aren't updated.")
        if not preview.empty:
            st.dataframe(preview if new and not problem else preview.drop(columns="After"), hide_index=True, width="stretch",
                         column_config={"Used in": st.column_config.TextColumn(width="small"),
                                        "References": st.column_config.NumberColumn(width="small"),
                                        "Before": st.column_config.TextColumn(width="medium"),
                                        "After": st.column_config.TextColumn(width="medium")})
            if new and not problem:
                which = st.selectbox("See the full change", range(len(preview)), key="dev_rename_row",
                                     format_func=lambda i: f"{preview.iloc[i]['Used in']} · {preview.iloc[i]['Where']}")
                b, a = st.columns(2)
                b.caption("Before")
                b.code(preview.iloc[which]["Before"], language=None, wrap_lines=True)
                a.caption("After")
                a.code(preview.iloc[which]["After"], language=None, wrap_lines=True)
        if not visuals.empty:
            st.markdown("**Visuals, filters and relationships that use it**")
            st.dataframe(visuals.loc[:, (visuals != "").any()], hide_index=True, width="stretch")
        if preview.empty and visuals.empty:
            st.info(f"Nothing refers to {dt.label(key)}, so renaming it here affects nothing else.", icon=":material/info:")

with t_handover:
    gaps = dt.handover(mi)
    if gaps.empty:
        st.info("This model has no measures.", icon=":material/info:")
    else:
        n = lambda what: int(gaps["Missing"].str.contains(what).sum())
        ui.stats([("Measures", len(gaps), False), ("No description", n("Description"), n("Description") > 0),
                  ("No display folder", n("Display folder"), False), ("No format string", n("Format string"), False)])
        only = st.toggle("Only measures with something missing", value=True, key="dev_gaps_only")
        view = gaps[gaps["Missing"] != ""] if only else gaps
        st.dataframe(view, hide_index=True, width="stretch", column_config={"Description": st.column_config.TextColumn(width="large")})
        sheet = gaps.assign(**{"New description": "", "New display folder": "", "New format string": ""})
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as w:
            sheet.to_excel(w, index=False, sheet_name="Measures")
        st.download_button("Download as a sheet to fill in (Excel)", buf.getvalue(), f"{mi.name}_measure_handover.xlsx",
                           icon=":material/download:", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

with t_query:
    key = pick("Measure", "dev_query", measures_only=True)
    if key:
        cols = [(t, c["name"]) for t in sorted(mi.user_tables(), key=str.lower) for c in mi.tables[t]["columns"]
                if not c.get("hidden") and not c["name"].startswith("RowNumber-")]
        by = st.multiselect("Group by (optional)", cols, key="dev_query_by", format_func=lambda tc: dt.label(("c", *tc)),
                            placeholder="Pick columns to split the result by")
        st.caption("Paste into DAX Studio or Power BI Desktop's DAX query view. The measure is defined in the query, "
                   "so you can change its DAX there and test it without touching the model. Use the copy button on the right.")
        st.code(dt.dax_query(mi, key[1], by), language=None)
