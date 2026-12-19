"""Small everyday developer helpers: where a field is used, rename impact, handover gaps, DAX queries."""

import pandas as pd

from src import dax
from src import report_lineage as rl
from src.model_info import ModelInfo

DAX_USES = ("Measure", "Calculated column", "Calculated table", "Row-level security")
FILTER_USES = ("Visual filter", "Page filter", "Report filter")


def _quote(table: str) -> str:
    return "'" + table.replace("'", "''") + "'"


def _bracket(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def label(key: tuple) -> str:
    """How Power BI writes it: [Total Sales] for a measure, Sales[Amount] for a column."""
    return _bracket(key[1]) if key[0] == "m" else f"{key[1]}{_bracket(key[2])}"


def objects(mi: ModelInfo) -> list[tuple]:
    """Every measure, then every column of the user's tables, as keys: ("m", name) or ("c", table, name)."""
    keys = [("m", m["name"]) for m in sorted(mi.measures, key=lambda m: m["name"].lower())]
    for t in sorted(mi.user_tables(), key=str.lower):
        keys += [("c", t, c["name"]) for c in mi.tables[t]["columns"] if not c["name"].startswith("RowNumber-")]
    return keys


def _expressions(mi: ModelInfo):
    """(used in, owner, table a bare [Name] refers to, expression) for every DAX expression in the model."""
    for m in mi.measures:
        yield "Measure", _bracket(m["name"]), None, m.get("expression") or ""
    for t, info in mi.tables.items():
        for c in info["columns"]:
            if c.get("expression"):
                yield "Calculated column", f"{t}{_bracket(c['name'])}", t, c["expression"]
        if info.get("expression"):
            yield "Calculated table", t, None, info["expression"]
    for r in mi.rls:
        yield "Row-level security", f"{r['role']} · {r['table']}", r["table"], r.get("filter") or ""


def _mask(expr: str) -> str:
    """The expression with comments and strings blanked out, same length, so positions still line up."""
    out = expr
    for pat in (dax._COMMENTS, dax._STRINGS):
        out = pat.sub(lambda m: " " * len(m.group(0)), out)
    return out


def _refs(mi: ModelInfo, expr: str, ctx: str | None, measures: set, columns: set):
    """(key, match) for each reference in the expression that points at a model measure or column."""
    for m in dax._REF.finditer(_mask(expr)):
        table = m.group(1).replace("''", "'") if m.group(1) else m.group(2)
        if table and table.upper() in ("VAR", "RETURN", "IN"):
            table = None
        name = m.group(3).strip()
        if table:
            key = ("c", table, name) if (table, name) in columns else ("m", name) if name in measures else ("c", table, name)
        elif name in measures:
            key = ("m", name)
        elif ctx and (ctx, name) in columns:
            key = ("c", ctx, name)
        else:
            continue  # a variable's column or a name we can't place
        yield key, m


def _sets(mi: ModelInfo):
    return {m["name"] for m in mi.measures}, {(t, c["name"]) for t, i in mi.tables.items() for c in i["columns"]}


def usage(mi: ModelInfo) -> pd.DataFrame:
    """One row per place a measure or column is used: DAX, row-level security, relationships, visuals and filters."""
    measures, columns = _sets(mi)
    rows = []
    for used_in, owner, ctx, expr in _expressions(mi):
        for key in dict.fromkeys(k for k, _ in _refs(mi, expr, ctx, measures, columns)):
            rows.append({"Key": key, "Used in": used_in, "Where": owner, "Detail": ""})
    for r in mi.relationships:
        a, b = ("c", r["from_table"], r["from_column"]), ("c", r["to_table"], r["to_column"])
        where = f"{label(a)} → {label(b)}"
        detail = f"{r.get('cardinality', '')}, {'active' if r.get('active', True) else 'inactive'}".strip(", ")
        rows += [{"Key": k, "Used in": "Relationship", "Where": where, "Detail": detail} for k in (a, b)]
    if mi.report and mi.report.get("visuals") is not None and not mi.report["visuals"].empty:
        lin = rl.build(mi)
        for v in lin["visuals"].values():
            for f in v["fields"]:
                n = lin["nodes"][f["node"]]
                if n["kind"] == "unknown":
                    continue
                key = ("m", n["name"]) if n["kind"] == "measure" else ("c", n["table"], n["name"])
                role = f["role"]
                used_in = "Visual filter" if role == "Filter" else role if role in FILTER_USES else "Visual"
                where = v["page"] if v.get("filters") else f"{v['page']} · {v['label']}"
                rows.append({"Key": key, "Used in": used_in, "Where": where,
                             "Detail": "" if used_in != "Visual" else role})
    df = pd.DataFrame(rows, columns=["Key", "Used in", "Where", "Detail"])
    if not df.empty:
        df.insert(0, "Object", df["Key"].map(label))
    else:
        df.insert(0, "Object", pd.Series(dtype=str))
    return df


def usage_counts(mi: ModelInfo, uses: pd.DataFrame | None = None) -> pd.DataFrame:
    """Per measure and column: how often it is used, by kind of use. Unused objects are included with zeros."""
    uses = usage(mi) if uses is None else uses
    keys = objects(mi)
    by = {k: {"In DAX": 0, "On visuals": 0, "In filters": 0, "In relationships": 0} for k in keys}
    for k, u in zip(uses["Key"], uses["Used in"]):
        if k not in by:
            continue
        col = ("In DAX" if u in DAX_USES else "In filters" if u in FILTER_USES
               else "In relationships" if u == "Relationship" else "On visuals")
        by[k][col] += 1
    rows = [{"Object": label(k), "Kind": "Measure" if k[0] == "m" else "Column",
             "Table": next((m["table"] for m in mi.measures if m["name"] == k[1]), "") if k[0] == "m" else k[1],
             **c, "Total": sum(c.values())} for k, c in by.items()]
    return pd.DataFrame(rows, columns=["Object", "Kind", "Table", "In DAX", "On visuals", "In filters",
                                       "In relationships", "Total"])


def name_clash(mi: ModelInfo, key: tuple, new: str) -> str | None:
    """Why `new` can't be used as the new name, or None. Power BI compares names without case."""
    new_l = new.strip().lower()
    if not new_l:
        return "Type a new name."
    old = key[1] if key[0] == "m" else key[2]
    if new_l == old.lower():
        return "That is the current name."
    if any(m["name"].lower() == new_l for m in mi.measures):
        return f"A measure called {_bracket(new.strip())} already exists."
    table = next((m["table"] for m in mi.measures if m["name"] == key[1]), "") if key[0] == "m" else key[1]
    if any(c["name"].lower() == new_l for c in mi.tables.get(table, {}).get("columns", [])):
        return f"Table {table} already has a column called {_bracket(new.strip())}."
    return None


def rename_preview(mi: ModelInfo, key: tuple, new: str) -> pd.DataFrame:
    """Every DAX expression that refers to `key`, before and after renaming it to `new`."""
    measures, columns = _sets(mi)
    rows = []
    for used_in, owner, ctx, expr in _expressions(mi):
        parts, last, hits = [], 0, 0
        for k, m in _refs(mi, expr, ctx, measures, columns):
            if k != key:
                continue
            start, end = m.start(3) - 1, m.end(3) + 1  # the [Name] part, brackets included
            parts += [expr[last:start], _bracket(new.strip())]
            last, hits = end, hits + 1
        if hits:
            rows.append({"Used in": used_in, "Where": owner, "References": hits, "Before": expr,
                         "After": "".join(parts) + expr[last:]})
    return pd.DataFrame(rows, columns=["Used in", "Where", "References", "Before", "After"])


def handover(mi: ModelInfo) -> pd.DataFrame:
    """Measures with what a reader needs: description, display folder and format string, and which are missing."""
    rows = []
    for m in sorted(mi.measures, key=lambda m: (m["table"].lower(), m["name"].lower())):
        missing = [n for n, v in (("Description", m.get("description")), ("Display folder", m.get("folder")),
                                  ("Format string", m.get("format"))) if not str(v or "").strip()]
        rows.append({"Table": m["table"], "Measure": m["name"], "Hidden": "Yes" if m.get("hidden") else "",
                     "Display folder": m.get("folder") or "", "Format string": m.get("format") or "",
                     "Description": m.get("description") or "", "Missing": ", ".join(missing)})
    return pd.DataFrame(rows, columns=["Table", "Measure", "Hidden", "Display folder", "Format string", "Description", "Missing"])


def dax_query(mi: ModelInfo, measure: str, group_by: list[tuple[str, str]] | None = None) -> str:
    """A query to paste into DAX Studio or Power BI's DAX query view. The measure is defined in the query,
    so you can change its DAX there and test it without touching the model."""
    m = next(x for x in mi.measures if x["name"] == measure)
    body = "\n".join("        " + line for line in (m.get("expression") or "BLANK ()").strip().splitlines())
    name, header = _bracket(measure), '"' + measure.replace('"', '""') + '"'
    lines = ["DEFINE", f"    MEASURE {_quote(m['table'])}{name} =", body, ""]
    if group_by:
        cols = [f"{_quote(t)}{_bracket(c)}" for t, c in group_by]
        lines += ["EVALUATE", "    SUMMARIZECOLUMNS (", *[f"        {c}," for c in cols], f"        {header}, {name}",
                  "    )", "ORDER BY", "    " + ", ".join(cols)]
    else:
        lines += ["EVALUATE", f"    ROW ( {header}, {name} )"]
    return "\n".join(lines)
