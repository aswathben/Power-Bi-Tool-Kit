"""Model documentation as HTML (printable to PDF), Markdown, or Excel."""

import datetime as dt
import html
import io

import pandas as pd

from src.model_info import ModelInfo


def _e(v) -> str:
    return html.escape(str(v if v is not None else ""))


def tables_df(mi: ModelInfo) -> pd.DataFrame:
    rows = []
    for t in mi.user_tables():
        info = mi.tables[t]
        rows.append({"Table": t, "Columns": len(info["columns"]), "Measures": sum(1 for m in mi.measures if m["table"] == t),
                     "Calculated": "Yes" if info.get("expression") else "", "Hidden": "Yes" if info.get("hidden") else ""})
    return pd.DataFrame(rows)


def columns_df(mi: ModelInfo) -> pd.DataFrame:
    return pd.DataFrame([{"Table": t, "Column": c["name"], "Type": c.get("type", ""), "Hidden": "Yes" if c.get("hidden") else "",
                          "Format": c.get("format") or "", "Expression": c.get("expression") or ""}
                         for t in mi.user_tables() for c in mi.tables[t]["columns"]])


def measures_df(mi: ModelInfo) -> pd.DataFrame:
    return pd.DataFrame([{"Table": m["table"], "Measure": m["name"], "Folder": m.get("folder") or "", "Format": m.get("format") or "",
                          "Description": m.get("description") or "", "DAX": m.get("expression") or ""} for m in mi.measures])


def relationships_df(mi: ModelInfo) -> pd.DataFrame:
    return pd.DataFrame([{"From": f"{r['from_table']}[{r['from_column']}]", "To": f"{r['to_table']}[{r['to_column']}]",
                          "Cardinality": r["cardinality"], "Cross filter": r["cross_filter"], "Active": "Yes" if r["active"] else "No"}
                         for r in mi.relationships if not (mi.is_auto_date(r["from_table"]) or mi.is_auto_date(r["to_table"]))])


def pages_df(mi: ModelInfo) -> pd.DataFrame:
    if not mi.report:
        return pd.DataFrame()
    v = mi.report["visuals"]
    rows = []
    for p in mi.report["pages"]:
        pv = v[v["Page Name"] == p] if not v.empty else v
        types = pv.drop_duplicates("Visual ID")["Visual Type"].value_counts() if not pv.empty else pd.Series(dtype=int)
        rows.append({"Page": p, "Visuals": int(pv["Visual ID"].nunique()) if not pv.empty else 0,
                     "Visual types": ", ".join(f"{k} ({n})" for k, n in types.items())})
    return pd.DataFrame(rows)


def build_html(mi: ModelInfo, sections: list[str], author: str = "") -> str:
    c = mi.counts()
    today = dt.date.today().strftime("%d %B %Y")
    parts = [f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{_e(mi.name)} – model documentation</title>
<style>
body {{ font-family: "Segoe UI", system-ui, -apple-system, sans-serif; color:#1E2024; max-width:980px; margin:0 auto; padding:32px; line-height:1.5; }}
.cover {{ background:linear-gradient(120deg,#D71920,#A8121A); color:#fff; border-radius:16px; padding:28px 32px; }}
.cover h1 {{ margin:0; font-size:30px; }} .cover p {{ margin:6px 0 0; color:#FFE3E4; }}
.stats {{ display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin:18px 0 8px; }}
.stat {{ border:1px solid #D5D8DC; border-left:4px solid #D71920; border-radius:10px; padding:8px 12px; }}
.stat b {{ display:block; font-size:22px; }} .stat span {{ font-size:11px; text-transform:uppercase; letter-spacing:.06em; color:#80858D; }}
h2 {{ margin-top:34px; padding-bottom:6px; border-bottom:2px solid #D71920; font-size:20px; }}
h3 {{ margin:22px 0 6px; font-size:16px; }}
table {{ width:100%; border-collapse:collapse; font-size:13px; margin:8px 0 14px; }}
th {{ text-align:left; background:#F2F3F5; color:#4A4E55; font-weight:600; padding:7px 9px; border-bottom:1px solid #D5D8DC; }}
td {{ padding:6px 9px; border-bottom:1px solid #E7E9EC; vertical-align:top; }}
pre {{ background:#F2F3F5; border-radius:8px; padding:10px 12px; font-size:12px; white-space:pre-wrap; margin:6px 0 0; }}
.m {{ border:1px solid #E7E9EC; border-radius:10px; padding:10px 14px; margin:10px 0; page-break-inside:avoid; }}
.m .h {{ display:flex; justify-content:space-between; gap:10px; }} .m .h span {{ color:#80858D; font-size:12px; }}
.toc a {{ color:#D71920; text-decoration:none; }} .muted {{ color:#80858D; font-size:13px; }}
@media print {{ body {{ padding:0; }} h2 {{ page-break-before:auto; }} }}
</style></head><body>
<div class="cover"><h1>{_e(mi.name)}</h1><p>Model documentation · {today}{(' · ' + _e(author)) if author else ''}</p></div>
<div class="stats"><div class="stat"><span>Tables</span><b>{c['tables']}</b></div><div class="stat"><span>Columns</span><b>{c['columns']}</b></div>
<div class="stat"><span>Measures</span><b>{c['measures']}</b></div><div class="stat"><span>Relationships</span><b>{c['relationships']}</b></div></div>
<p class="toc muted">Contents: {' · '.join(f'<a href="#{s.lower()}">{s}</a>' for s in sections)}</p>"""]

    def table(df: pd.DataFrame, code_cols=()):
        if df.empty:
            return '<p class="muted">None.</p>'
        head = "".join(f"<th>{_e(c)}</th>" for c in df.columns)
        body = "".join("<tr>" + "".join(
            f"<td><pre>{_e(v)}</pre></td>" if c in code_cols and v else f"<td>{_e(v)}</td>" for c, v in r.items()) + "</tr>"
            for r in df.to_dict("records"))
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    if "Tables" in sections:
        parts.append('<h2 id="tables">Tables</h2>' + table(tables_df(mi)))
    if "Columns" in sections:
        parts.append('<h2 id="columns">Columns</h2>')
        cols = columns_df(mi)
        for t in mi.user_tables():
            sub = cols[cols["Table"] == t].drop(columns="Table") if not cols.empty else cols
            if sub.empty:
                continue
            parts.append(f"<h3>{_e(t)}</h3>" + table(sub, code_cols=("Expression",)))
    if "Measures" in sections:
        parts.append('<h2 id="measures">Measures</h2>')
        for m in sorted(mi.measures, key=lambda m: (m["table"].lower(), m["name"].lower())):
            meta = " · ".join(x for x in (m["table"], m.get("folder") or "", f"Format: {m['format']}" if m.get("format") else "") if x)
            desc = f'<div class="muted">{_e(m["description"])}</div>' if m.get("description") else ""
            parts.append(f'<div class="m"><div class="h"><b>{_e(m["name"])}</b><span>{_e(meta)}</span></div>{desc}<pre>{_e(m.get("expression"))}</pre></div>')
        if not mi.measures:
            parts.append('<p class="muted">None.</p>')
    if "Relationships" in sections:
        parts.append('<h2 id="relationships">Relationships</h2>' + table(relationships_df(mi)))
    if "Security" in sections:
        parts.append('<h2 id="security">Row-level security</h2>' + table(pd.DataFrame(mi.rls).rename(
            columns={"role": "Role", "table": "Table", "filter": "Filter"}) if mi.rls else pd.DataFrame(), code_cols=("Filter",)))
    if "Report" in sections:
        parts.append('<h2 id="report">Report pages</h2>' + (table(pages_df(mi)) if mi.report else '<p class="muted">No report in this source.</p>'))
    parts.append(f'<p class="muted" style="margin-top:40px">Generated by the Power BI toolkit on {today}.</p></body></html>')
    return "".join(parts)


def build_markdown(mi: ModelInfo, sections: list[str]) -> str:
    c = mi.counts()
    out = [f"# {mi.name}", "", f"Model documentation · {dt.date.today():%d %B %Y}", "",
           f"**Tables:** {c['tables']} · **Columns:** {c['columns']} · **Measures:** {c['measures']} · **Relationships:** {c['relationships']}", ""]

    def md_table(df):
        if df.empty:
            return "_None._\n"
        cols = list(df.columns)
        lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        for r in df.to_dict("records"):
            lines.append("| " + " | ".join(str(r[c]).replace("|", "\\|").replace("\n", " ") for c in cols) + " |")
        return "\n".join(lines) + "\n"
    if "Tables" in sections:
        out += ["## Tables", "", md_table(tables_df(mi))]
    if "Columns" in sections:
        out += ["## Columns", "", md_table(columns_df(mi).drop(columns="Expression", errors="ignore"))]
    if "Measures" in sections:
        out += ["## Measures", ""]
        for m in mi.measures:
            out += [f"### {m['name']}", f"_{m['table']}{' · ' + m['format'] if m.get('format') else ''}_", "", "```dax", m.get("expression") or "", "```", ""]
    if "Relationships" in sections:
        out += ["## Relationships", "", md_table(relationships_df(mi))]
    if "Security" in sections and mi.rls:
        out += ["## Row-level security", "", md_table(pd.DataFrame(mi.rls))]
    if "Report" in sections and mi.report:
        out += ["## Report pages", "", md_table(pages_df(mi))]
    return "\n".join(out)


def build_excel(mi: ModelInfo) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for name, df in [("Tables", tables_df(mi)), ("Columns", columns_df(mi)), ("Measures", measures_df(mi)),
                         ("Relationships", relationships_df(mi)), ("Security", pd.DataFrame(mi.rls)), ("Pages", pages_df(mi))]:
            (df if not df.empty else pd.DataFrame({"Info": ["None"]})).to_excel(w, index=False, sheet_name=name)
    return buf.getvalue()
