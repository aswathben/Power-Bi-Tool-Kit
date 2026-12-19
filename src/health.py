"""Model health check: best-practice rules over a ModelInfo."""

import re

import pandas as pd

from src import dax
from src.model_info import ModelInfo

WEIGHT = {"High": 8, "Medium": 3, "Low": 1}
RULE_CAP = 15  # one noisy rule can't sink the whole score
SUSPECT_KEYWORDS = ("eh", "essential home", "essential homes", "bu", "functional")


def _strip_agg(q: str) -> str:
    q = q.strip()
    while True:
        m = re.match(r"^[A-Za-z]+\((.*)\)$", q)
        if not m:
            return q
        q = m.group(1).strip()


def report_usage(mi: ModelInfo) -> set[tuple[str, str]]:
    """(table, field) pairs used by visuals."""
    used = set()
    if not mi.report or mi.report["visuals"].empty or "Field Query Name" not in mi.report["visuals"]:
        return used
    tables = sorted(mi.tables, key=len, reverse=True)
    for q in mi.report["visuals"]["Field Query Name"].dropna().astype(str):
        q = _strip_agg(q)
        for t in tables:
            if q.startswith(t + "."):
                used.add((t, q[len(t) + 1:]))
                break
    return used


def dax_usage(mi: ModelInfo):
    """Columns and measures referenced from any DAX expression."""
    measure_names = {m["name"] for m in mi.measures}
    cols, meas = set(), set()
    for kind, owner, expr in mi.all_expressions():
        q, bare = dax.references(expr)
        owner_table = owner.split("[")[0] if "[" in owner else owner.split(" · ")[-1]
        for t, n in q:
            if n in measure_names and not any(c["name"] == n for c in mi.tables.get(t, {}).get("columns", [])):
                meas.add(n)
            else:
                cols.add((t, n))
        for n in bare:
            if n in measure_names:
                meas.add(n)
            else:
                cols.add((owner_table, n))
    return cols, meas


def _suspect(text: str) -> bool:
    t = text.lower()
    return any(re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", t) for k in SUSPECT_KEYWORDS)


def run(mi: ModelInfo) -> pd.DataFrame:
    """Findings table; skipped-check notes are in df.attrs["notes"]."""
    checked = set()
    F, notes = [], []

    def add(sev, cat, rule, obj, detail, fix):
        F.append({"Severity": sev, "Category": cat, "Rule": rule, "Object": obj, "Detail": detail, "How to fix": fix})

    user_tables = set(mi.user_tables())
    rels = [r for r in mi.relationships if r["from_table"] in user_tables and r["to_table"] in user_tables]
    col_type = {(t, c["name"]): str(c.get("type", "")).lower() for t, i in mi.tables.items() for c in i["columns"]}
    exprs = mi.all_expressions()

    # ---------------- relationships
    if rels:
        checked.update(["Two-way filter", "Many-to-many relationship", "One-to-one relationship", "Decimal key column"])
    for r in rels:
        name = f"{r['from_table']}[{r['from_column']}] → {r['to_table']}[{r['to_column']}]"
        if str(r["cross_filter"]).lower() == "both":
            add("Medium", "Relationships", "Two-way filter", name,
                "Filters flow both ways, which can give ambiguous results and slow queries.",
                "Set the cross-filter direction to Single. Where a measure needs two-way filtering, use CROSSFILTER() inside that measure.")
        if r["cardinality"] == "M:M":
            add("High", "Relationships", "Many-to-many relationship", name,
                "Many-to-many links are slow and often return unexpected totals.",
                "Add a bridge table with unique keys, or fix the key so one side is unique.")
        if r["cardinality"] == "1:1":
            add("Low", "Relationships", "One-to-one relationship", name,
                "Two tables joined one-to-one usually belong in a single table.",
                "Consider merging the tables in Power Query.")
        for side in ("from", "to"):
            t = col_type.get((r[f"{side}_table"], r[f"{side}_column"]), "")
            if t in ("double", "float64", "decimal"):
                add("Medium", "Relationships", "Decimal key column", name,
                    f"{r[f'{side}_table']}[{r[f'{side}_column']}] is a decimal number used as a key.",
                    "Use whole-number or text keys; decimals can fail to match because of rounding.")
                break
    used_inactive = set()
    for _, _, e in exprs:
        for a, b in dax.userelationship_pairs(e):
            used_inactive.add(frozenset([a, b]))
    for r in rels:
        if not r["active"]:
            checked.add("Unused inactive relationship")
            pair = frozenset([(r["from_table"], r["from_column"]), (r["to_table"], r["to_column"])])
            if pair not in used_inactive:
                add("Low", "Relationships", "Unused inactive relationship",
                    f"{r['from_table']}[{r['from_column']}] → {r['to_table']}[{r['to_column']}]",
                    "No measure activates this relationship with USERELATIONSHIP().",
                    "Delete it, or use it in a measure with USERELATIONSHIP().")

    if user_tables:
        checked.update(["Disconnected table", "Auto date/time tables", "Many calculated columns"])
    connected = {r["from_table"] for r in rels} | {r["to_table"] for r in rels}
    for t in sorted(user_tables - connected):
        info = mi.tables[t]
        if info.get("expression") or not info["columns"]:
            continue  # calculated / measure-only tables are fine on their own
        add("Low", "Relationships", "Disconnected table", t,
            "This table has no relationships, so it can't filter or be filtered.",
            "Link it to the model, or delete it if it isn't needed. Parameter and measure tables can stay.")

    # ---------------- clutter
    auto = [t for t in mi.tables if mi.is_auto_date(t)]
    if auto:
        add("Medium", "Clutter", "Auto date/time tables", f"{len(auto)} hidden date tables",
            "Power BI created a hidden date table for every date column, which bloats the model.",
            "Turn off File › Options › Data load › Auto date/time, and use one shared Date table.")
    calc_cols = [(t, c["name"]) for t in user_tables for c in mi.tables[t]["columns"] if c.get("expression")]
    if len(calc_cols) >= 5:
        add("Low", "Clutter", "Many calculated columns", f"{len(calc_cols)} calculated columns",
            "Calculated columns are stored in memory and computed at refresh.",
            "Move row-level logic into Power Query or the source where you can.")

    if mi.report:
        vis_used = report_usage(mi)
        dax_cols, dax_meas = dax_usage(mi)
        rel_cols = {(r["from_table"], r["from_column"]) for r in mi.relationships} | {(r["to_table"], r["to_column"]) for r in mi.relationships}
        if user_tables:
            checked.add("Possibly unused column")
        if mi.measures:
            checked.add("Possibly unused measure")
        unused_cols = [(t, c["name"]) for t in sorted(user_tables) for c in mi.tables[t]["columns"]
                       if (t, c["name"]) not in vis_used and (t, c["name"]) not in dax_cols
                       and (t, c["name"]) not in rel_cols and not c.get("is_key") and not c.get("hidden")]
        for t, c in unused_cols:
            add("Low", "Clutter", "Possibly unused column", f"{t}[{c}]",
                "Not used in any visual, measure, calculated column, relationship or RLS rule.",
                "Hide it, or remove it in Power Query to also save memory. Check page and report filters first.")
        used_meas = {n for (t, n) in vis_used} | dax_meas
        for m in mi.measures:
            if m["name"] not in used_meas:
                add("Low", "Clutter", "Possibly unused measure", f"{m['table']}[{m['name']}]",
                    "Not used in any visual or other measure.",
                    "Delete it, or move it to a display folder for later use.")
        vis = mi.report["visuals"]
        if {"Visual Type", "Hidden", "Visual ID"} <= set(vis.columns):
            checked.add("Hidden slicer")
            hs = vis[(vis["Visual Type"].astype(str).str.lower().str.contains("slicer")) & (vis["Hidden"] == "Yes")]
            for _, row in hs.drop_duplicates("Visual ID").iterrows():
                add("Medium", "Report", "Hidden slicer", f"{row.get('Page Name', '')} · {row['Visual ID']}",
                    "A hidden slicer still filters the page, but people can't see or change it.",
                    "Show it, or replace it with a visible page/report filter so the filter is obvious.")
        if {"Page Name", "Visual ID"} <= set(vis.columns):
            checked.add("Busy page")
            per_page = vis.groupby("Page Name")["Visual ID"].nunique()
            for p, n in per_page.items():
                if n > 20:
                    add("Medium", "Report", "Busy page", str(p), f"{n} visuals on one page slows rendering.",
                        "Split the page, or combine visuals (for example, use one matrix instead of many cards).")
    else:
        notes.append("No report layout, so unused-column, unused-measure and hidden-slicer checks were skipped.")

    # ---------------- measures / DAX
    for m in mi.measures:
        obj = f"{m['table']}[{m['name']}]"
        e = m.get("expression") or ""
        checked.add("Empty measure")
        if not e.strip():
            add("High", "DAX", "Empty measure", obj, "The measure has no expression.", "Add an expression or delete the measure.")
            continue
        checked.update(["IFERROR / ISERROR", "Division with /", "FILTER over a whole table"])
        if m.get("format") is not None:
            checked.add("No format string")
        if m.get("format") is not None and not str(m.get("format")).strip():
            add("Low", "DAX", "No format string", obj, "Numbers will show with default formatting.",
                "Set a format string (for example #,0 or 0.0%) on the measure.")
        fn = dax.functions(e)
        if fn & {"IFERROR", "ISERROR"}:
            add("Low", "DAX", "IFERROR / ISERROR", obj, "Error-trapping functions force slower evaluation.",
                "Use DIVIDE() for division, or check the condition directly.")
        if dax.has_raw_division(e) and "DIVIDE" not in fn:
            add("Low", "DAX", "Division with /", obj, "Using / fails on divide-by-zero.", "Use DIVIDE(numerator, denominator).")
        if re.search(r"FILTER\s*\(\s*'?[A-Za-z_][^,(]*'?\s*,", dax.clean(e), re.I) and "ALL" not in fn:
            add("Low", "DAX", "FILTER over a whole table", obj, "FILTER() over a full table scans every row.",
                "Filter a column instead, for example KEEPFILTERS(Table[Col] = x) as a CALCULATE argument.")

    # ---------------- suspect fields
    if mi.measures or any(mi.tables[t]["columns"] for t in user_tables):
        checked.add("Suspect field")
    seen = set()
    for t in sorted(user_tables):
        for c in mi.tables[t]["columns"]:
            if _suspect(c["name"]) and (t, c["name"]) not in seen:
                seen.add((t, c["name"]))
                add("Medium", "Suspect for change", "Suspect field", f"{t}[{c['name']}]",
                    "The name matches a keyword flagged for change (EH, BU, functional).",
                    "Check whether this field must be renamed or remapped.")
    for m in mi.measures:
        if _suspect(m["name"]):
            add("Medium", "Suspect for change", "Suspect field", f"{m['table']}[{m['name']}]",
                "The name matches a keyword flagged for change (EH, BU, functional).",
                "Check whether this measure must be renamed or remapped.")

    df = pd.DataFrame(F, columns=["Severity", "Category", "Rule", "Object", "Detail", "How to fix"])
    if not df.empty:
        df["_o"] = df["Severity"].map({"High": 0, "Medium": 1, "Low": 2})
        df = df.sort_values(["_o", "Category", "Rule", "Object"]).drop(columns="_o").reset_index(drop=True)
    df.attrs["passed"] = sorted(checked - set(df["Rule"]))
    df.attrs["notes"] = notes
    return df


def score(findings: pd.DataFrame) -> tuple[int, str]:
    if findings.empty:
        return 100, "A"
    pen = findings.assign(w=findings["Severity"].map(WEIGHT)).groupby("Rule")["w"].sum().clip(upper=RULE_CAP).sum()
    s = int(max(0, round(100 - pen)))
    grade = "A" if s >= 90 else "B" if s >= 75 else "C" if s >= 60 else "D" if s >= 40 else "E"
    return s, grade
