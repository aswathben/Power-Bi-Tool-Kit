"""Shared Streamlit view for migration results (Assess, Convert and Validate tabs)."""
import pandas as pd
import streamlit as st
from .package import excel_report, findings_frame, to_zip
from .validate import FAIL, PASS

COLORS = {"Automated": "green", "Review": "orange", "Manual": "red"}


@st.cache_data(max_entries=10)
def downloads(_results, signature):
    plans = [m.plan for m in _results.values()]
    report = excel_report(plans, {n: m.checks for n, m in _results.items()})
    return to_zip({n: m.files for n, m in _results.items()}, {"Migration report.xlsx": report}), report


def show_results(results, overrides, editable, source, prefix):
    """results: {name: Migration}; overrides: session dict {name: {key: dax}}; source: 'Tableau' or 'Qlik'."""
    if len(results) > 1:
        st.subheader("All files")
        st.dataframe(pd.DataFrame([{
            "Name": n, **{s: sum(f.status == s for f in m.plan.findings) for s in COLORS},
            "Validation": "Failed" if any(c.result == FAIL for c in m.checks) else "Passed",
        } for n, m in results.items()]), hide_index=True)
        current = st.selectbox("Show details for", list(results), key=f"{prefix}_current")
    else:
        current = next(iter(results))

    migration = results[current]
    plan, checks = migration.plan, migration.checks
    items = findings_frame(plan).drop(columns="Workbook")
    source_col = f"{plan.source_tool} source"
    counts = items["Status"].value_counts()

    with st.container(horizontal=True):
        st.metric("Automated", int(counts.get("Automated", 0)), border=True, help="Converted; no known differences.")
        st.metric("Review", int(counts.get("Review", 0)), border=True, help="Converted, but a person should check it.")
        st.metric("Manual", int(counts.get("Manual", 0)), border=True, help="Not converted, or left out. Needs work in Power BI.")
        st.metric("Checks passed", f"{sum(c.result == PASS for c in checks)} of {len(checks)}", border=True)

    signature = tuple((n, hash(tuple(sorted(m.files.items())))) for n, m in results.items())
    project_zip, report = downloads(results, signature)
    broken = [n for n, m in results.items() if any(c.result == FAIL for c in m.checks)]
    if broken:
        st.warning(f"Validation failed for {', '.join(broken)}. See the Validate tab before using the download.",
                   icon=":material/warning:")
    with st.container(horizontal=True):
        st.download_button("Download PBIP project", project_zip,
                           file_name=f"{current if len(results) == 1 else 'Migration'} PBIP.zip",
                           mime="application/zip", icon=":material/download:", type="primary", on_click="ignore",
                           key=f"{prefix}_zip")
        st.download_button("Download migration report", report, file_name="Migration report.xlsx", icon=":material/table:",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", on_click="ignore",
                           key=f"{prefix}_xlsx")

    assess, build, check = st.tabs([":material/fact_check: 1. Assess", ":material/build: 2. Convert",
                                    ":material/verified: 3. Validate"])

    with assess:
        by_area = items.groupby(["Area", "Status"]).size().unstack(fill_value=0).reindex(columns=list(COLORS), fill_value=0)
        st.dataframe(by_area.reset_index(), hide_index=True, width="content")
        chosen = st.pills("Show", list(COLORS), selection_mode="multi", default=list(COLORS), key=f"{prefix}_status")
        styled = items[items["Status"].isin(chosen)].style.map(lambda s: f"color: {COLORS.get(s, 'inherit')}", subset=["Status"])
        st.dataframe(styled, hide_index=True, column_config={
            "Power BI result": st.column_config.TextColumn(width="medium"),
            "What to do": st.column_config.TextColumn(width="large"),
            source_col: st.column_config.TextColumn(width="medium")})

    with build:
        formulas = [f for f in plan.findings if f.area in editable and f.key]
        if formulas:
            st.subheader("Formulas")
            st.caption("Type in the Your DAX column to replace a formula, then apply. Clear it to go back to the generated one.")
            saved = overrides.get(current, {})
            table = pd.DataFrame([{"key": f.key, "Name": f.item, "Status": f.status, f"{source} formula": f.source,
                                   "Generated DAX": f.result, "Your DAX": saved.get(f.key, ""), "Why": f.note}
                                  for f in formulas])
            with st.form(f"{prefix}_formulas"):
                edited = st.data_editor(table, hide_index=True, key=f"{prefix}_editor_{current}",
                                        disabled=[c for c in table if c != "Your DAX"],
                                        column_config={"key": None,
                                                       f"{source} formula": st.column_config.TextColumn(width="medium"),
                                                       "Generated DAX": st.column_config.TextColumn(width="medium"),
                                                       "Your DAX": st.column_config.TextColumn("Your DAX (editable)", width="medium")})
                if st.form_submit_button("Apply and validate", icon=":material/refresh:"):
                    overrides[current] = {k: (v or "").strip() for k, v in zip(edited["key"], edited["Your DAX"])
                                          if (v or "").strip()}
                    st.rerun()
        st.subheader("Project files")
        shown = [p for p, v in migration.files.items() if "/StaticResources/" not in p and isinstance(v, str)]
        path = st.selectbox("Preview a file", shown, index=next((i for i, p in enumerate(shown) if "/tables/" in p), 0),
                            key=f"{prefix}_file_{current}")
        st.code(migration.files[path], language=None if path.endswith(".tmdl") else "json", height=420)

    with check:
        for c in checks:
            icon, color = {PASS: ("check_circle", "green"), FAIL: ("cancel", "red")}.get(c.result, ("warning", "orange"))
            with st.container(border=True):
                st.markdown(f":{color}[:material/{icon}:] **{c.name}** · {c.detail}")
                if c.problems:
                    st.code("\n".join(c.problems[:50]), language=None, wrap_lines=True)
        st.info(f"""
**These checks cannot open Power BI.** Before you share the report, use Power BI Desktop on Windows to:

1. Unzip the download and open the `.pbip` file.
2. Set `DataFolder` or sign in to the database, then select Refresh.
3. Compare the main totals with {source}. Empty (null) values and upper/lower case text can behave differently in DAX.
4. Work through the items marked Review and Manual.
""", icon=":material/desktop_windows:")
