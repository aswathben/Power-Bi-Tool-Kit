"""Modern view for the PBIX analyser page.

A red-and-grey dashboard layout that sits beside the classic view. It reuses the
classic page's summary builder (passed in by the caller) so both views show the
same numbers. With no file uploaded it shows clearly labelled demo data.
"""

import html
import io

import pandas as pd
import streamlit as st

from src.shared_files import shared_upload

RED = "#D71920"
RED_DARK = "#A8121A"
RED_SOFT = "#FDECEC"
INK = "#1E2024"
GREY_700 = "#4A4E55"
GREY_500 = "#80858D"
GREY_300 = "#D5D8DC"
GREY_100 = "#F2F3F5"

CSS = f"""
<style>
.mv * {{ box-sizing: border-box; }}
.mv {{ font-family: inherit; color: {INK}; }}
.mv-hero {{ background: linear-gradient(120deg, {INK} 0%, #2C2F35 70%, {RED_DARK} 140%);
  border-radius: 18px; padding: 26px 30px; color: #fff; position: relative; overflow: hidden; margin-bottom: 18px; }}
.mv-hero:after {{ content: ""; position: absolute; right: -60px; top: -60px; width: 220px; height: 220px;
  border-radius: 50%; background: {RED}; opacity: .18; }}
.mv-eyebrow {{ font-size: 12px; letter-spacing: .12em; text-transform: uppercase; color: #FF8A8F; font-weight: 600; }}
.mv-title {{ font-size: 28px; font-weight: 700; margin: 4px 0 6px; line-height: 1.2; }}
.mv-meta {{ font-size: 14px; color: #C3C6CB; display: flex; gap: 14px; flex-wrap: wrap; }}
.mv-meta span:before {{ content: "•"; margin-right: 8px; color: {RED}; }}
.mv-meta span:first-child:before {{ content: ""; margin: 0; }}
.mv-demo {{ display: inline-block; background: {RED}; color: #fff; font-size: 11px; font-weight: 700;
  padding: 3px 9px; border-radius: 999px; margin-left: 10px; vertical-align: middle; letter-spacing: .05em; }}
.mv-grid {{ display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }}
@media (max-width: 1100px) {{ .mv-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }} }}
.mv-kpi {{ background: #fff; border: 1px solid {GREY_300}; border-radius: 14px; padding: 14px 16px; position: relative; }}
.mv-kpi:before {{ content: ""; position: absolute; left: 0; top: 14px; bottom: 14px; width: 3px; border-radius: 3px; background: {GREY_300}; }}
.mv-kpi.hot:before {{ background: {RED}; }}
.mv-kpi-label {{ font-size: 12px; color: {GREY_500}; font-weight: 600; text-transform: uppercase; letter-spacing: .06em; }}
.mv-kpi-value {{ font-size: 30px; font-weight: 700; color: {INK}; line-height: 1.1; margin-top: 6px; }}
.mv-kpi-sub {{ font-size: 12px; color: {GREY_500}; margin-top: 2px; }}
.mv-ring {{ display: flex; align-items: center; gap: 12px; margin-top: 4px; }}
.mv-ring svg {{ flex: none; }}
.mv-tag {{ display: inline-block; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; }}
.mv-tag.red {{ background: {RED_SOFT}; color: {RED_DARK}; }}
.mv-tag.grey {{ background: {GREY_100}; color: {GREY_700}; }}
.mv-row {{ display: grid; grid-template-columns: 1.15fr 1fr 1.15fr; gap: 12px; margin-bottom: 16px; }}
@media (max-width: 1100px) {{ .mv-row {{ grid-template-columns: 1fr; }} }}
.mv-card {{ background: #fff; border: 1px solid {GREY_300}; border-radius: 14px; padding: 16px 18px; }}
.mv-card h4 {{ margin: 0 0 12px; font-size: 15px; font-weight: 700; color: {INK}; display: flex; align-items: center; justify-content: space-between; padding: 0; }}
.mv-card h4 a, .mv-card h4 [data-testid="stHeaderActionElements"] {{ display: none; }}
.mv-list {{ list-style: none; margin: 0; padding: 0; }}
.mv-list li {{ display: flex; justify-content: space-between; align-items: center; padding: 8px 0;
  border-top: 1px solid {GREY_100}; font-size: 14px; color: {GREY_700}; margin: 0; }}
.mv-list li:first-child {{ border-top: none; }}
.mv-list b {{ color: {INK}; font-weight: 600; }}
.mv-dot {{ width: 8px; height: 8px; border-radius: 50%; background: {RED}; display: inline-block; margin-right: 10px; }}
.mv-bar {{ display: grid; grid-template-columns: 92px 1fr 30px; align-items: center; gap: 10px; font-size: 13px; color: {GREY_700}; padding: 5px 0; }}
.mv-bar-track {{ height: 8px; background: {GREY_100}; border-radius: 999px; overflow: hidden; }}
.mv-bar-fill {{ height: 100%; background: {GREY_500}; border-radius: 999px; }}
.mv-bar-fill.top {{ background: {RED}; }}
.mv-bar-name {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.mv-bar-n {{ text-align: right; font-weight: 600; color: {INK}; }}
.mv-muted {{ font-size: 13px; color: {GREY_500}; }}
div[data-testid="stTabs"] button[aria-selected="true"] p {{ color: {RED}; font-weight: 700; }}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"] {{ background-color: {RED}; }}
</style>
"""

DEMO = {
    "report_name": "Sales performance dashboard",
    "file_name": "sales_performance.pbix",
    "size": "48 MB",
    "pages": 12, "visuals": 86, "slicers": 14, "hidden_slicers": 3,
    "tables": 23, "measures": 57, "relationships": 31, "bookmarks": 8,
    "rls": "Yes", "incremental": "No",
    "visual_summary": pd.DataFrame([
        ["Overview", "Revenue", "Card", "EH revenue", "Yes", "Yes"],
        ["Overview", "Trend", "Line chart", "Order date", "No", "No"],
        ["Overview", "Revenue by BU", "Clustered bar", "BU split", "Yes", "Yes"],
        ["Regional", "Regional matrix", "Matrix", "BU split", "Yes", "Yes"],
        ["Regional", "Map", "Filled map", "Country", "No", "No"],
        ["Finance", "Year", "Slicer", "Fiscal year", "No", "No"],
        ["Finance", "Cost breakdown", "Table", "Functional cost", "Yes", "Yes"],
        ["Products", "Top products", "Bar chart", "Product name", "No", "No"],
    ], columns=["Page", "Title", "Visual Type", "Field", "Measure?", "Suspect for change?"]),
    "page_summary": pd.DataFrame({
        "Page Name": ["Overview", "Regional", "Finance", "Products", "Customers", "Forecast"],
        "Visual Count(no slicers)": [14, 11, 9, 8, 7, 6],
    }),
}


def _esc(value) -> str:
    return html.escape(str(value))


def _complexity(d: dict) -> tuple[int, str]:
    score = (d["pages"] * 8 + d["visuals"] * 4 + d["slicers"] * 2 + d["tables"] * 6
             + d["measures"] * 3 + d["relationships"] * 3 + d["bookmarks"] * 2)
    label = "Low" if score < 250 else "Medium" if score < 600 else "High"
    return score, label


def _ring(score: int, label: str) -> str:
    pct = min(score / 1000, 1.0)
    r, c = 20, 2 * 3.14159 * 20
    color = RED if label == "High" else GREY_700 if label == "Medium" else GREY_500
    return (f'<svg width="52" height="52" viewBox="0 0 52 52">'
            f'<circle cx="26" cy="26" r="{r}" fill="none" stroke="{GREY_100}" stroke-width="6"/>'
            f'<circle cx="26" cy="26" r="{r}" fill="none" stroke="{color}" stroke-width="6" stroke-linecap="round" '
            f'stroke-dasharray="{c * pct:.1f} {c:.1f}" transform="rotate(-90 26 26)"/></svg>')


def _from_real(uploaded_file, summaries: dict, model) -> dict:
    rs = summaries["report_summary"].iloc[0] if not summaries["report_summary"].empty else {}
    rel = getattr(model, "relationships", pd.DataFrame()) if model is not None else pd.DataFrame()
    direct = int(rs.get("Direct Slicers", 0))
    hidden = int(rs.get("Indirect Slicers", 0))
    size = getattr(uploaded_file, "size", 0) or 0
    return {
        "report_name": rs.get("Report Name", uploaded_file.name.replace(".pbix", "")),
        "file_name": uploaded_file.name,
        "size": f"{size / 1024 / 1024:.1f} MB",
        "pages": int(rs.get("Pages", 0)), "visuals": int(rs.get("Visuals", 0)),
        "slicers": direct + hidden, "hidden_slicers": hidden,
        "tables": int(rs.get("Tables", 0)), "measures": int(rs.get("DAX Measures", 0)),
        "relationships": len(rel) if rel is not None else 0,
        "bookmarks": int(rs.get("Bookmarks", 0)),
        "rls": rs.get("Row Level Security", "No"), "incremental": rs.get("Incremental Refresh?", "No"),
        "visual_summary": summaries["visual_summary"],
        "page_summary": summaries["page_summary"],
    }


def _hero(d: dict, demo: bool) -> str:
    badge = '<span class="mv-demo">DEMO DATA</span>' if demo else ""
    return (f'<div class="mv-hero"><div class="mv-eyebrow">PBIX analyser · Overview</div>'
            f'<div class="mv-title">{_esc(d["report_name"])}{badge}</div>'
            f'<div class="mv-meta"><span>{_esc(d["file_name"])}</span><span>{_esc(d["size"])}</span>'
            f'<span>{d["pages"]} pages</span><span>{d["measures"]} measures</span></div></div>')


def _kpis(d: dict) -> str:
    score, label = _complexity(d)
    tag = "red" if label == "High" else "grey"

    def card(lbl, val, sub="", hot=False):
        sub_html = f'<div class="mv-kpi-sub">{sub}</div>' if sub else ""
        return (f'<div class="mv-kpi{" hot" if hot else ""}"><div class="mv-kpi-label">{lbl}</div>'
                f'<div class="mv-kpi-value">{val}</div>{sub_html}</div>')

    hidden = f'{d["hidden_slicers"]} hidden' if d["hidden_slicers"] else "none hidden"
    cx = (f'<div class="mv-kpi hot"><div class="mv-kpi-label">Complexity</div><div class="mv-ring">'
          f'{_ring(score, label)}<div><div class="mv-kpi-value" style="margin:0">{score}</div>'
          f'<span class="mv-tag {tag}">{label}</span></div></div></div>')
    return ('<div class="mv-grid">' + card("Pages", d["pages"]) + card("Visuals", d["visuals"])
            + card("Slicers", d["slicers"], hidden, hot=d["hidden_slicers"] > 0)
            + card("Tables", d["tables"]) + card("DAX measures", d["measures"]) + cx + "</div>")


def _insights(d: dict) -> str:
    vs = d["visual_summary"]
    suspect_html, n_fields = '<div class="mv-muted">Nothing flagged. Nice.</div>', 0
    if not vs.empty and "Suspect for change?" in vs.columns:
        flagged = vs[vs["Suspect for change?"] == "Yes"]
        pairs = flagged[["Field", "Page"]].dropna().drop_duplicates() if {"Field", "Page"} <= set(flagged.columns) else pd.DataFrame()
        n_fields = flagged["Field"].nunique() if "Field" in flagged.columns else 0
        if not pairs.empty:
            items = "".join(f'<li><span><span class="mv-dot"></span><b>{_esc(r.Field)}</b></span>'
                            f'<span>{_esc(r.Page)}</span></li>' for r in pairs.head(6).itertuples())
            more = len(pairs) - 6
            if more > 0:
                items += f'<li><span class="mv-muted">+{more} more in the Visuals tab</span><span></span></li>'
            suspect_html = f'<ul class="mv-list">{items}</ul>'
    suspect = (f'<div class="mv-card"><h4><span><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#D71920" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-3px;margin-right:6px"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><path d="M12 9v4"/><path d="M12 17h.01"/></svg>Suspect for change</span> <span class="mv-tag red">{n_fields} fields</span></h4>'
               f'{suspect_html}</div>')

    def pill(v):
        if isinstance(v, int):
            return f'<span class="mv-tag grey">{v}</span>'
        return f'<span class="mv-tag {"red" if v == "Yes" else "grey"}">{_esc(v)}</span>'

    checks = (f'<div class="mv-card"><h4>Model checks</h4><ul class="mv-list">'
              f'<li><span>Row-level security</span>{pill(d["rls"])}</li>'
              f'<li><span>Incremental refresh</span>{pill(d["incremental"])}</li>'
              f'<li><span>Bookmarks</span>{pill(d["bookmarks"])}</li>'
              f'<li><span>Relationships</span>{pill(d["relationships"])}</li>'
              f'<li><span>Hidden slicers</span>{pill(d["hidden_slicers"])}</li></ul></div>')

    ps = d["page_summary"]
    bars = '<div class="mv-muted">No page data.</div>'
    if not ps.empty and {"Page Name", "Visual Count(no slicers)"} <= set(ps.columns):
        top = ps.sort_values("Visual Count(no slicers)", ascending=False).head(6)
        peak = max(int(top["Visual Count(no slicers)"].max()), 1)
        rows = []
        for i, (name, n) in enumerate(zip(top["Page Name"], top["Visual Count(no slicers)"].astype(int))):
            rows.append(f'<div class="mv-bar"><span class="mv-bar-name">{_esc(name)}</span>'
                        f'<div class="mv-bar-track"><div class="mv-bar-fill{" top" if i == 0 else ""}" '
                        f'style="width:{n / peak * 100:.0f}%"></div></div><span class="mv-bar-n">{n}</span></div>')
        bars = "".join(rows)
    busiest = f'<div class="mv-card"><h4>Busiest pages <span class="mv-muted">visuals</span></h4>{bars}</div>'
    return f'<div class="mv-row">{suspect}{checks}{busiest}</div>'


def _style_suspect(df: pd.DataFrame):
    def suspect(v):
        if v == "Yes":
            return f"background-color: {RED_SOFT}; color: {RED_DARK}; font-weight: 600"
        return f"color: {GREY_500}" if v == "No" else ""

    def neutral(v):
        return f"color: {INK}; font-weight: 600" if v == "Yes" else f"color: {GREY_500}" if v == "No" else ""

    styler = df.style
    if "Suspect for change?" in df.columns:
        styler = styler.map(suspect, subset=["Suspect for change?"])
    if "Measure?" in df.columns:
        styler = styler.map(neutral, subset=["Measure?"])
    return styler


def _table(df: pd.DataFrame, key: str, query: str):
    if df is None or df.empty:
        st.caption("Nothing to show for this file.")
        return
    shown = df
    if query:
        mask = df.astype(str).apply(lambda col: col.str.contains(query, case=False, na=False)).any(axis=1)
        shown = df[mask]
        st.caption(f"{len(shown)} of {len(df)} rows match “{query}”")
    st.dataframe(_style_suspect(shown), hide_index=True, width="stretch", key=key)


def _export(d: dict, model) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        if not d["page_summary"].empty:
            d["page_summary"].to_excel(w, index=False, sheet_name="Page Summary")
        if not d["visual_summary"].empty:
            d["visual_summary"].to_excel(w, index=False, sheet_name="Visual Summary")
        if model is not None:
            for attr, sheet in [("power_query", "Table Analysis"), ("relationships", "Relationships"),
                                ("dax_measures", "DAX Measures"), ("rls", "Row-Level Security")]:
                df = getattr(model, attr, pd.DataFrame())
                if df is not None and not df.empty:
                    df.to_excel(w, index=False, sheet_name=sheet)
        if not w.sheets:
            pd.DataFrame({"Info": ["No data"]}).to_excel(w, index=False, sheet_name="Summary")
    return buf.getvalue()


def render_modern_view(build_report_summaries, pbixray_cls):
    st.markdown(CSS, unsafe_allow_html=True)

    up_col, act_col = st.columns([3, 1], vertical_alignment="bottom")
    with up_col:
        uploaded = shared_upload(label="Upload a PBIX file")

    model, demo = None, uploaded is None
    if demo:
        d = DEMO
    else:
        with st.spinner("Analysing report…"):
            if pbixray_cls is not None:
                from src.shared_files import pbix_model
                model, err = pbix_model(uploaded)
                if err:
                    st.warning(f"Data model could not be read: {err}")
            try:
                uploaded.seek(0)
            except Exception:
                pass
            summaries = build_report_summaries(uploaded, model)
        if not summaries:
            st.error("Could not extract report metadata from this PBIX file.")
            return
        d = _from_real(uploaded, summaries, model)

    with act_col:
        st.download_button("Export Excel", icon=":material/download:", data=_export(d, model), type="primary", width="stretch",
                           file_name=f'{d["file_name"].replace(".pbix", "")}_modern_analysis.xlsx',
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           disabled=demo, help="Upload a PBIX file to export" if demo else None)

    st.markdown(f'<div class="mv">{_hero(d, demo)}{_kpis(d)}{_insights(d)}</div>', unsafe_allow_html=True)

    query = st.text_input("Search all tables", placeholder="Search fields, pages, measures…",
                          key="mv_search", label_visibility="collapsed", icon=":material/search:")

    def m(attr):
        return getattr(model, attr, pd.DataFrame()) if model is not None else pd.DataFrame()

    vs = d["visual_summary"]
    t_vis, t_pages, t_dax, t_tables, t_rel, t_sec = st.tabs(
        ["Visuals", "Pages", "DAX", "Tables", "Relationships", "Security"])
    with t_vis:
        only = st.toggle("Only suspect rows", key="mv_only_suspect")
        if only and "Suspect for change?" in vs.columns:
            vs = vs[vs["Suspect for change?"] == "Yes"]
        _table(vs, "mv_vis", query)
    with t_pages:
        _table(d["page_summary"], "mv_pages", query)
    with t_dax:
        _table(m("dax_measures"), "mv_dax", query)
    with t_tables:
        _table(m("power_query"), "mv_tables", query)
    with t_rel:
        _table(m("relationships"), "mv_rel", query)
    with t_sec:
        _table(m("rls"), "mv_rls", query)

    if demo:
        st.caption("Showing demo data. Upload a PBIX file above to analyse your own report. "
                   "Multi-file analysis is in the classic view.")
