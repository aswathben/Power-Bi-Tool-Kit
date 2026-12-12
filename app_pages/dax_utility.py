import io

import pandas as pd
import streamlit as st

from src import ui
from src.dax_tools import Style, explain_dax, format_dax
from src.model_source import pick_model

ui.setup("DAX", ":material/function:")
ui.hero("DAX", "Format DAX and understand what it does. Everything runs inside this app; nothing is sent anywhere.", icon="doc")

SAMPLES = {
    "Year-over-year %": "Sales YoY % = var prev = calculate([Total Sales], sameperiodlastyear('Date'[Date])) return divide([Total Sales]-prev, prev)",
    "Running total": "Running Total = CALCULATE([Total Sales], FILTER(ALLSELECTED('Date'[Date]), 'Date'[Date] <= MAX('Date'[Date])))",
    "Row-by-row margin": "Margin = SUMX(FILTER(Sales, Sales[Qty] > 0 && RELATED(Product[Category]) = \"Bikes\"), Sales[Qty] * (Sales[Price] - RELATED(Product[Cost])))",
    "Ranking with SWITCH": "Tier = VAR r = RANKX(ALL(Customer[Name]), [Total Sales]) RETURN SWITCH(TRUE(), r <= 10, \"Top 10\", r <= 50, \"Top 50\", \"Other\")",
    "Shipped sales (inactive relationship)": "Shipped Sales = CALCULATE([Total Sales], USERELATIONSHIP(Sales[ShipDate], 'Date'[Date]), REMOVEFILTERS(Product[Colour]))",
}


def load_sample():
    if st.session_state.dax_sample:
        st.session_state.dax_in = SAMPLES[st.session_state.dax_sample]


ss = st.session_state
ss.setdefault("dax_in", SAMPLES["Year-over-year %"])
c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
with c2:
    st.selectbox("Try a sample", [""] + list(SAMPLES), key="dax_sample", on_change=load_sample,
                 format_func=lambda s: s or "Pick a sample…")
with c1:
    st.markdown("**Your DAX**")
src = st.text_area("Your DAX", key="dax_in", height=200, label_visibility="collapsed",
                   placeholder="Paste a measure, calculated column or expression, e.g.  Total Sales = SUM(Sales[Amount])")

t_fmt, t_exp, t_model = st.tabs([":material/format_align_left: Formatter", ":material/lightbulb: Understand",
                                 ":material/dataset: Format a whole model"])

# ---------------------------------------------------------------- formatter
with t_fmt:
    o1, o2, o3, o4 = st.columns(4)
    width = o1.selectbox("Line width", [60, 80, 100, 120], index=1, key="dax_w")
    style = o2.selectbox("Style", ["Spaces in brackets  SUM ( x )", "Compact  SUM(x)"], key="dax_style")
    indent = o3.selectbox("Indent", ["4 spaces", "2 spaces", "Tab"], key="dax_ind")
    upper = o4.toggle("Upper-case functions", value=True, key="dax_up")
    st_ = Style(width=width, indent={"4 spaces": "    ", "2 spaces": "  ", "Tab": "\t"}[indent],
                space_paren=style.startswith("Spaces"), upper=upper)
    if src.strip():
        try:
            out = format_dax(src, st_)
            st.code(out, language="sql", line_numbers=True)
            a, b, _ = st.columns([1, 1, 3])
            a.download_button("Download .dax", out, "formatted.dax", "text/plain", icon=":material/download:", width="stretch")
            b.caption(f"{len(out.splitlines())} lines · use the copy icon on the code box")
        except Exception as e:
            st.error(f"Couldn't format this DAX: {e}", icon=":material/error:")
    else:
        st.caption("Paste some DAX above.")

# ---------------------------------------------------------------- understand
with t_exp:
    if not src.strip():
        st.caption("Paste some DAX above.")
    else:
        try:
            e = explain_dax(src)
        except Exception as ex:
            st.error(f"Couldn't read this DAX: {ex}", icon=":material/error:")
            st.stop()
        ui.card("In plain English", f'<div style="font-size:15px;line-height:1.6">{ui.md_inline(e["summary"])}</div>')
        ui.stats([(k, v, k == "Nesting depth" and v >= 4) for k, v in e["metrics"].items()])
        left, right = st.columns([3, 2], gap="large")
        with left:
            st.markdown("#### Step by step")
            if e["outline"]:
                st.markdown("\n".join(f"{'    ' * lvl}- {txt}" for lvl, txt in e["outline"]))
            else:
                st.caption("No functions to explain.")
            if e["functions"]:
                st.markdown("#### Functions used")
                st.dataframe(pd.DataFrame(e["functions"]), hide_index=True, width="stretch",
                             column_config={"What it does": st.column_config.TextColumn(width="large")})
        with right:
            st.markdown("#### Things to check")
            if e["warnings"]:
                for w in e["warnings"]:
                    st.warning(w, icon=":material/warning:")
            else:
                st.success("Nothing to flag.", icon=":material/check_circle:")
            st.markdown("#### What it uses")
            if e["measures"]:
                st.markdown("**Measures**: " + ", ".join(f"`[{m}]`" for m in e["measures"]))
            if e["columns"]:
                st.markdown("**Columns**: " + ", ".join(f"`{t}[{c}]`" for t, c in e["columns"]))
            if e["tables"]:
                st.markdown("**Tables**: " + ", ".join(f"`{t}`" for t in e["tables"]))
            if e["variables"]:
                st.markdown("**Variables**: " + ", ".join(f"`{v}`" for v in e["variables"]))
            st.caption("References in square brackets with no table name are treated as measures.")

# ---------------------------------------------------------------- whole model
with t_model:
    st.caption("Format every measure in a model at once: upload a PBIX, use the demo, or a live model from Workspaces.")
    mi = pick_model("dxf")
    if mi is not None:
        st_m = Style(width=ss.get("dax_w", 80), indent={"4 spaces": "    ", "2 spaces": "  ", "Tab": "\t"}[ss.get("dax_ind", "4 spaces")],
                     space_paren=str(ss.get("dax_style", "Spaces")).startswith("Spaces"), upper=ss.get("dax_up", True))
        rows = []
        for m in mi.measures:
            before = m.get("expression") or ""
            try:
                after = format_dax(before, st_m)
            except Exception:
                after = before
            ex = explain_dax(before) if before.strip() else {"warnings": [], "metrics": {"Nesting depth": 0}}
            rows.append({"Table": m["table"], "Measure": m["name"], "Changed": "Yes" if after.strip() != before.strip() else "",
                         "Warnings": len(ex["warnings"]), "Depth": ex["metrics"]["Nesting depth"], "Formatted DAX": after, "Original DAX": before})
        df = pd.DataFrame(rows)
        if df.empty:
            st.info("This model has no measures.", icon=":material/info:")
        else:
            ui.stats([("Measures", len(df), False), ("Reformatted", int((df["Changed"] == "Yes").sum()), True),
                      ("With warnings", int((df["Warnings"] > 0).sum()), (df["Warnings"] > 0).any()), ("Deepest nesting", int(df["Depth"].max()), False)])
            st.dataframe(df.drop(columns=["Original DAX"]), hide_index=True, width="stretch",
                         column_config={"Formatted DAX": st.column_config.TextColumn(width="large")})
            script = "DEFINE\n" + "\n\n".join(
                f"    MEASURE '{r['Table'].replace(chr(39), chr(39) * 2)}'[{r['Measure'].replace(']', ']]')}] =\n" +
                "\n".join("        " + ln for ln in r["Formatted DAX"].splitlines()) for r in rows)
            buf = io.BytesIO()
            df.to_excel(buf, index=False, engine="openpyxl")
            a, b, _ = st.columns([1, 1, 3])
            a.download_button("Excel", buf.getvalue(), f"{mi.name}_measures.xlsx", icon=":material/download:", type="primary", width="stretch",
                              mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            b.download_button("DAX script", script, f"{mi.name}_measures.dax", "text/plain", icon=":material/download:", width="stretch",
                              help="A DEFINE MEASURE script you can paste into DAX query view or Tabular Editor.")
