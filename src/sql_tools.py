"""SQL formatter, dialect converter and explainer built on sqlglot. Runs locally."""

from __future__ import annotations

import sqlglot
from sqlglot import exp

DIALECTS = {
    "tsql": "SQL Server / Fabric Warehouse (T-SQL)", "snowflake": "Snowflake", "databricks": "Databricks",
    "spark": "Spark SQL", "postgres": "PostgreSQL", "mysql": "MySQL", "oracle": "Oracle", "bigquery": "BigQuery",
    "redshift": "Redshift", "duckdb": "DuckDB", "": "Generic SQL",
}


def format_sql(sql: str, read: str = "tsql", write: str | None = None, indent: int = 4,
               leading_comma: bool = False, lower_functions: bool = False) -> str:
    out = sqlglot.transpile(sql, read=read or None, write=(write if write is not None else read) or None, pretty=True,
                            indent=indent, pad=indent, leading_comma=leading_comma,
                            normalize_functions="lower" if lower_functions else "upper", comments=True)
    return ";\n\n".join(out) + (";" if len(out) > 1 else "")


def _sql(e, dialect) -> str:
    return e.sql(dialect=dialect or None) if e is not None else ""


def _and_parts(cond):
    if isinstance(cond, exp.And):
        return _and_parts(cond.left) + _and_parts(cond.right)
    return [cond]


def _table_name(t: exp.Table) -> str:
    parts = [p for p in (t.catalog, t.db, t.name) if p]
    return ".".join(parts)


def explain_sql(sql: str, dialect: str = "tsql") -> list[dict]:
    """One explanation dict per statement."""
    return [_explain_stmt(s, dialect) for s in sqlglot.parse(sql, read=dialect or None) if s is not None]


def _explain_stmt(stmt: exp.Expression, d: str) -> dict:
    info = {"type": type(stmt).__name__.upper(), "summary": "", "steps": [], "tables": [], "columns": {}, "warnings": [],
            "metrics": {}, "ctes": []}
    aliases = {}
    for t in stmt.find_all(exp.Table):
        name = _table_name(t)
        if not name:
            continue
        aliases[t.alias_or_name] = name
    cte_names = set()
    for cte in (stmt.ctes if isinstance(stmt, exp.Query) else []):
        if True:
            cte_names.add(cte.alias)
            info["ctes"].append({"Name": cte.alias, "Definition": _sql(cte.this, d)})
    info["tables"] = sorted({v for k, v in aliases.items() if v not in cte_names})
    # columns grouped by table
    cols: dict[str, set] = {}
    for c in stmt.find_all(exp.Column):
        tbl = aliases.get(c.table, c.table) if c.table else "(unqualified)"
        cols.setdefault(tbl, set()).add(c.name)
    info["columns"] = {k: sorted(v) for k, v in sorted(cols.items())}
    joins = list(stmt.find_all(exp.Join))
    subqueries = [s for s in stmt.find_all(exp.Subquery)]
    windows = list(stmt.find_all(exp.Window))
    aggs = [a for a in stmt.find_all(exp.AggFunc)]
    info["metrics"] = {"Tables": len(info["tables"]), "Joins": len(joins), "Subqueries": len(subqueries), "CTEs": len(info["ctes"]),
                       "Aggregates": len(aggs), "Window functions": len(windows)}

    steps = info["steps"]
    if info["ctes"]:
        steps.append(("Prepare", f"Builds {len(info['ctes'])} named intermediate result(s) first: " + ", ".join(f"`{c['Name']}`" for c in info["ctes"]) + "."))

    sel = stmt if isinstance(stmt, exp.Select) else stmt.find(exp.Select)
    if isinstance(stmt, (exp.Union, exp.Except, exp.Intersect)):
        kind = {"Union": "UNION ALL" if not stmt.args.get("distinct") else "UNION", "Except": "EXCEPT", "Intersect": "INTERSECT"}[type(stmt).__name__]
        steps.append(("Combine", f"Combines the results of two queries with **{kind}**" + (" (duplicates removed, which costs a sort)." if kind == "UNION" else ".")))
        if kind == "UNION":
            info["warnings"].append("UNION removes duplicates, which needs a sort. Use UNION ALL if duplicates can't occur.")

    if isinstance(stmt, exp.Insert):
        steps.insert(0, ("Write", f"Inserts rows into **{_table_name(stmt.this.find(exp.Table) or stmt.this)}**."))
    if isinstance(stmt, exp.Update):
        steps.append(("Write", f"Updates rows in **{_table_name(stmt.this)}**, setting " + ", ".join(f"`{_sql(e, d)}`" for e in stmt.expressions) + "."))
        if not stmt.args.get("where"):
            info["warnings"].append("UPDATE without WHERE changes every row in the table.")
    if isinstance(stmt, exp.Delete):
        steps.append(("Write", f"Deletes rows from **{_table_name(stmt.this)}**."))
        if not stmt.args.get("where"):
            info["warnings"].append("DELETE without WHERE removes every row in the table.")
    if isinstance(stmt, exp.Create):
        steps.append(("Create", f"Creates {stmt.args.get('kind', 'an object').lower()} **{_sql(stmt.this, d)}**."))
    if isinstance(stmt, exp.Merge):
        steps.append(("Merge", f"Merges rows into **{_sql(stmt.this, d)}** from {_sql(stmt.args.get('using'), d)} on `{_sql(stmt.args.get('on'), d)}`."))

    if sel is not None:
        frm = sel.args.get("from") or sel.args.get("from_")
        if frm:
            src = frm.this
            if isinstance(src, exp.Subquery):
                steps.append(("Read", f"Reads from a subquery aliased `{src.alias}`."))
            else:
                name = _table_name(src) if isinstance(src, exp.Table) else _sql(src, d)
                al = f" (as `{src.alias}`)" if getattr(src, "alias", "") and src.alias != getattr(src, "name", "") else ""
                steps.append(("Read", f"Starts from **{name}**{al}."))
        for j in sel.args.get("joins") or []:
            side = (j.side or "").upper()
            kind = (j.kind or "").upper()
            jt = " ".join(x for x in (side, kind) if x) or "INNER"
            on = j.args.get("on")
            target = j.this
            tname = target.alias_or_name if isinstance(target, exp.Subquery) else _table_name(target) if isinstance(target, exp.Table) else _sql(target, d)
            meaning = {"LEFT": "keeps every row from the left side, adding matches where they exist",
                       "RIGHT": "keeps every row from the joined table", "FULL": "keeps rows from both sides",
                       "CROSS": "pairs every row with every row (can explode row counts)"}.get(side or kind, "keeps only rows that match on both sides")
            steps.append(("Join", f"**{jt} JOIN** {tname}" + (f" on `{_sql(on, d)}`" if on else (f" using {', '.join(_sql(u, d) for u in j.args.get('using'))}" if j.args.get('using') else "")) + f": {meaning}."))
            if not on and not j.args.get("using") and kind != "CROSS" and side != "CROSS":
                info["warnings"].append(f"The join to {tname} has no ON condition, so every row is paired with every row.")
        where = sel.args.get("where")
        if where:
            parts = _and_parts(where.this)
            steps.append(("Filter", f"Keeps rows where " + " **and** ".join(f"`{_sql(p, d)}`" for p in parts) + "."))
            for p in parts:
                if isinstance(p, exp.Like) and str(p.expression.this if hasattr(p.expression, "this") else "").startswith("%"):
                    info["warnings"].append(f"`{_sql(p, d)}` starts with a wildcard, so an index can't be used.")
                if isinstance(p, (exp.EQ, exp.GT, exp.GTE, exp.LT, exp.LTE)) and isinstance(p.left, exp.Func) and p.left.find(exp.Column):
                    info["warnings"].append(f"`{_sql(p, d)}` wraps a column in a function, which stops indexes being used.")
                if isinstance(p, exp.Not) and isinstance(p.this, exp.In) and p.this.args.get("query"):
                    info["warnings"].append("NOT IN with a subquery returns nothing if the subquery has a NULL; NOT EXISTS is safer.")
        group = sel.args.get("group")
        if group:
            steps.append(("Group", "Groups rows by " + ", ".join(f"`{_sql(g, d)}`" for g in group.expressions) + "."))
        having = sel.args.get("having")
        if having:
            steps.append(("Filter groups", f"Keeps only groups where `{_sql(having.this, d)}`."))
        projections = sel.expressions
        if any(isinstance(p, exp.Star) or (isinstance(p, exp.Column) and isinstance(p.this, exp.Star)) for p in projections):
            info["warnings"].append("SELECT * returns every column; listing the columns you need is faster and safer when tables change.")
        desc = []
        for p in projections[:12]:
            alias = p.alias if isinstance(p, exp.Alias) else ""
            body = p.this if isinstance(p, exp.Alias) else p
            tag = " (window)" if body.find(exp.Window) else " (aggregate)" if body.find(exp.AggFunc) else ""
            desc.append(f"`{_sql(body, d)}`" + (f" as **{alias}**" if alias else "") + tag)
        more = f" and {len(projections) - 12} more" if len(projections) > 12 else ""
        steps.append(("Return", ("Returns distinct rows with " if sel.args.get("distinct") else "Returns ") + ", ".join(desc) + more + "."))
        if sel.args.get("distinct") and group:
            info["warnings"].append("DISTINCT together with GROUP BY is redundant.")
        order = sel.args.get("order")
        if order:
            steps.append(("Sort", "Sorts by " + ", ".join(f"`{_sql(o.this, d)}` {'descending' if o.args.get('desc') else 'ascending'}" for o in order.expressions) + "."))
        lim = sel.args.get("limit") or sel.args.get("top")
        if lim:
            n = _sql(lim.expression if hasattr(lim, "expression") and lim.expression is not None else lim.this, d)
            steps.append(("Limit", f"Returns only the first {n} rows."))
            if not order:
                info["warnings"].append("TOP/LIMIT without ORDER BY returns an unpredictable set of rows.")
        if windows:
            steps.append(("Window", f"Uses {len(windows)} window function(s), which calculate across related rows without collapsing them."))
        if subqueries:
            steps.append(("Subquery", f"Contains {len(subqueries)} subquer{'y' if len(subqueries) == 1 else 'ies'}."))

    # summary
    t = info["type"]
    if sel is not None and t in ("SELECT", "UNION", "EXCEPT", "INTERSECT"):
        n_cols = len(sel.expressions)
        what = f"returns {n_cols} column{'s' if n_cols != 1 else ''}"
        src = (" from " + ", ".join(f"**{x}**" for x in info["tables"][:4]) + (" and more" if len(info["tables"]) > 4 else "")) if info["tables"] else ""
        extra = []
        if joins:
            extra.append(f"joining {len(joins)} table{'s' if len(joins) > 1 else ''}")
        if sel.args.get("where"):
            extra.append("filtered")
        if sel.args.get("group"):
            extra.append("grouped" + (" with totals" if aggs else ""))
        if sel.args.get("order"):
            extra.append("sorted")
        info["summary"] = f"This query {what}{src}" + (f", {', '.join(extra)}" if extra else "") + "."
    else:
        info["summary"] = f"Statement type: **{t}**" + (f" touching {', '.join(f'**{x}**' for x in info['tables'])}" if info["tables"] else "") + "."
    statement_types = ("Select", "Union", "Except", "Intersect", "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter",
                       "Use", "Set", "Transaction", "Commit", "Rollback", "Describe", "Show", "Grant", "Copy", "TruncateTable", "Analyze")
    if isinstance(stmt, exp.Command) or type(stmt).__name__ not in statement_types:
        info["summary"] = "This statement wasn't recognised, so it can't be explained. Check the spelling and the dialect."
        info["warnings"].append("Not recognised as SQL in this dialect; it was kept as raw text.")
    info["warnings"] = list(dict.fromkeys(info["warnings"]))
    return info
