"""Report lineage: page → visual → measures and columns → what those measures are built from."""

import pandas as pd

from src import dax
from src.health import _strip_agg
from src.model_info import ModelInfo

def _s(v) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()


def _mid(name: str) -> str:
    return f"m:{name}"


def _cid(table: str, name: str) -> str:
    return f"c:{table}[{name}]"


def build(mi: ModelInfo) -> dict:
    """Everything the report lineage page shows, as plain data.

    pages:    [{name, visuals: [visual id]}] in report order
    visuals:  {id: {page, title, type, hidden, fields: [{node, display, role}]}}
    nodes:    {id: {kind: measure|column|unknown, name, table, ...}} for measures, columns and unknown fields
    edges:    [(source, target)]: "source is used by target" (measure → visual, column → measure, …)
    """
    measures = {m["name"]: m for m in mi.measures}
    columns = {(t, c["name"]): c for t, info in mi.tables.items() for c in info["columns"]}
    tables = sorted({*mi.tables, *(m["table"] for m in mi.measures)}, key=len, reverse=True)
    nodes, edges = {}, set()

    def measure_node(name: str) -> str:
        nid = _mid(name)
        if nid not in nodes:
            m = measures[name]
            nodes[nid] = {"kind": "measure", "name": name, "table": m["table"], "expression": m.get("expression") or "",
                          "format": m.get("format") or "", "folder": m.get("folder") or "", "hidden": bool(m.get("hidden"))}
            q, bare = dax.references(m.get("expression") or "")
            for t, n in q:
                if (t, n) in columns:
                    edges.add((column_node(t, n), nid))
                elif n in measures and n != name:
                    edges.add((measure_node(n), nid))
            for n in bare:
                if n in measures and n != name:
                    edges.add((measure_node(n), nid))
        return nid

    def column_node(table: str, name: str) -> str:
        nid = _cid(table, name)
        if nid not in nodes:
            c = columns.get((table, name), {})
            nodes[nid] = {"kind": "column", "name": name, "table": table, "type": c.get("type", ""),
                          "expression": c.get("expression") or "", "hidden": bool(c.get("hidden"))}
            if c.get("expression"):  # calculated column: link what it references
                q, bare = dax.references(c["expression"])
                for t, n in q:
                    if (t, n) in columns and (t, n) != (table, name):
                        edges.add((column_node(t, n), nid))
                    elif n in measures:
                        edges.add((measure_node(n), nid))
                for n in bare:
                    if n in measures:
                        edges.add((measure_node(n), nid))
                    elif (table, n) in columns and n != name:
                        edges.add((column_node(table, n), nid))
        return nid

    def field_node(query: str, row, source=None) -> str | None:
        if source:  # the visual's query says exactly which table and field
            table, name, kind = source
            if kind == "measure" and name in measures:
                return measure_node(name)
            if (table, name) in columns:
                return column_node(table, name)
            if name in measures:
                return measure_node(name)
            if kind == "column" and table in mi.tables:  # calculated tables and field parameters list no columns
                return column_node(table, name)
        q = _strip_agg(query)
        if not q:
            return None
        if ".Variation." in q:  # auto date hierarchy: Sales.Date.Variation.Date Hierarchy.Year → Sales[Date]
            q = q.split(".Variation.", 1)[0]
        table = next((t for t in tables if q.startswith(t + ".")), None)
        name = q[len(table) + 1:] if table else q.split(".", 1)[-1]
        table = table or (q.split(".", 1)[0] if "." in q else "")
        if table.startswith(("LocalDateTable_", "DateTableTemplate_")):  # Power BI's hidden auto date tables
            return column_node(table, name)
        base = name.rstrip("0123456789")  # Power BI numbers a second use of the same field: "Total Sales1"
        for n in (name, base):
            if (table, n) in columns:  # Sales.Amount is the column even if some other table has an "Amount" measure
                return column_node(table, n)
            if n in measures:
                return measure_node(n)
        nid = f"u:{q}"  # in the report but not in this model (live connection, deleted table, renamed …)
        is_measure = _s(row.get("Is Measure")).lower() in ("yes", "true")
        note = ("Table not found in the model" if table and table not in mi.tables
                else "Measure not found in the model" if is_measure else "Not found in the model")
        nodes.setdefault(nid, {"kind": "unknown", "name": name, "table": table, "note": note})
        return nid

    pages, visuals = [], {}
    report = mi.report or {}
    vis = report.get("visuals")
    page_names = list(dict.fromkeys(_s(p) for p in report.get("pages") or [] if _s(p)))  # names can end in a space
    sources = {}
    fields = report.get("fields")
    if fields is not None and not fields.empty:
        for r in fields.itertuples(index=False):
            sources[(_s(r[0]), _s(r[1]), _s(r[2]))] = (str(r[3]), str(r[4]), str(r[5]))
    if vis is not None and not vis.empty:
        page_names += [p for p in dict.fromkeys(_s(x) for x in vis.get("Page Name", pd.Series(dtype=str)).dropna()) if p and p not in page_names]
        for _, r in vis.iterrows():
            page, vid = _s(r.get("Page Name")), _s(r.get("Visual ID"))
            key = f"v:{page}|{vid}"
            title = _s(r.get("Visual Title"))
            v = visuals.setdefault(key, {"page": page, "id": vid, "title": "" if title == "[No Title]" else title,
                                         "type": _s(r.get("Visual Type")) or "visual", "hidden": _s(r.get("Hidden")) == "Yes",
                                         "fields": []})
            query = _s(r.get("Field Query Name"))
            nid = field_node(query, r, sources.get((page, vid, query)))
            if nid and all(f["node"] != nid for f in v["fields"]):
                v["fields"].append({"node": nid, "display": _s(r.get("Field Display Name")), "role": _s(r.get("Projection Type"))})
                edges.add((nid, key))
    flt = report.get("filters")
    if flt is not None and not flt.empty:  # a measure used only in a filter is still used
        def add(key, nid, role):
            v = visuals[key]
            if all(f["node"] != nid for f in v["fields"]):
                v["fields"].append({"node": nid, "display": "", "role": role})
                edges.add((nid, key))

        def filter_box(page):
            return visuals.setdefault(f"v:{page}|filters", {"page": page, "id": "filters", "title": "Page and report filters",
                                                           "type": "filters", "hidden": False, "fields": [], "filters": True})
        seen = set(nodes)
        for r in flt.itertuples(index=False):
            page, vid, level, tbl, name, kind = (_s(x) for x in r)
            nid = field_node(f"{tbl}.{name}" if tbl else name, {"Is Measure": "yes" if kind == "measure" else ""}, (tbl, name, kind))
            if not nid:
                continue
            if nid not in seen and nodes[nid]["kind"] == "unknown":  # a leftover filter on a deleted field
                nodes[nid]["note"] = "Used in a filter, but not found in the model (deleted or renamed)"
            if level == "visual":
                if f"v:{page}|{vid}" in visuals:
                    add(f"v:{page}|{vid}", nid, "Filter")
            elif level == "page":
                filter_box(page)
                add(f"v:{page}|filters", nid, "Page filter")
            else:
                for pg in page_names:
                    filter_box(pg)
                    add(f"v:{pg}|filters", nid, "Report filter")
    for v in visuals.values():
        v["label"] = visual_label(v, nodes)
    for p in page_names:
        pages.append({"name": p, "visuals": [k for k, v in visuals.items() if v["page"] == p]})
    return {"pages": pages, "visuals": visuals, "nodes": nodes, "edges": sorted(edges)}


def upstream(lin: dict, start: str) -> set[str]:
    """Everything `start` is built from, however deep."""
    inc = {}
    for s, t in lin["edges"]:
        inc.setdefault(t, []).append(s)
    seen, stack = set(), [start]
    while stack:
        for s in inc.get(stack.pop(), []):
            if s not in seen:
                seen.add(s)
                stack.append(s)
    return seen


def visual_label(v: dict, nodes: dict | None = None) -> str:
    """Its title, or for untitled visuals its type and first field: "slicer · Country"."""
    if v.get("label"):
        return v["label"]
    if v["title"]:
        return v["title"]
    first = v["fields"][0] if v["fields"] and nodes else None
    name = (first["display"] or nodes[first["node"]]["name"]) if first else v["id"]
    return f"{v['type']} · {name}"


def table(lin: dict) -> pd.DataFrame:
    """One row per visual and field it uses directly, plus how many measures it depends on in total."""
    rows = []
    for key, v in lin["visuals"].items():
        deps = upstream(lin, key)
        n_meas = sum(1 for d in deps if lin["nodes"][d]["kind"] == "measure")
        base = {"Page": v["page"], "Visual": visual_label(v), "Visual type": v["type"], "Visual ID": v["id"],
                "Hidden": "Yes" if v["hidden"] else "", "Measures (incl. nested)": n_meas}
        if not v["fields"]:
            rows.append({**base, "Field": "", "Kind": "", "Table": "", "Used as": "", "Shown as": "", "DAX": ""})
        for f in v["fields"]:
            n = lin["nodes"][f["node"]]
            rows.append({**base, "Field": n["name"], "Kind": n["kind"].capitalize(), "Table": n["table"], "Used as": f["role"],
                         "Shown as": f["display"] if f["display"] and f["display"] != n["name"] else "",
                         "DAX": n.get("expression", "")})
    return pd.DataFrame(rows, columns=["Page", "Visual", "Visual type", "Visual ID", "Hidden", "Field", "Kind", "Table",
                                       "Used as", "Shown as", "Measures (incl. nested)", "DAX"])


def page_summary(lin: dict) -> pd.DataFrame:
    """Per page: how much there is to rebuild or test, for estimating."""
    rows = []
    for p in lin["pages"]:
        keys = p["visuals"]
        direct, nested, cols = set(), set(), set()
        for k in keys:
            for f in lin["visuals"][k]["fields"]:
                kind = lin["nodes"][f["node"]]["kind"]
                (direct if kind == "measure" else cols if kind == "column" else set()).add(f["node"])
            nested |= {d for d in upstream(lin, k) if lin["nodes"][d]["kind"] == "measure"}
        data_vis = [k for k in keys if lin["visuals"][k]["fields"] and not lin["visuals"][k].get("filters")]
        rows.append({"Page": p["name"], "Visuals": sum(not lin["visuals"][k].get("filters") for k in keys), "Visuals with data": len(data_vis),
                     "Measures on visuals": len(direct), "Measures incl. nested": len(nested), "Columns on visuals": len(cols)})
    return pd.DataFrame(rows, columns=["Page", "Visuals", "Visuals with data", "Measures on visuals",
                                       "Measures incl. nested", "Columns on visuals"])


def measure_summary(lin: dict) -> pd.DataFrame:
    """Per measure: how many visuals and pages use it, directly or through another measure."""
    out = {}
    for s, t in lin["edges"]:
        out.setdefault(s, []).append(t)
    rows = []
    for nid, n in lin["nodes"].items():
        if n["kind"] != "measure":
            continue
        seen, stack = set(), [nid]
        while stack:
            for t in out.get(stack.pop(), []):
                if t not in seen:
                    seen.add(t)
                    stack.append(t)
        vis = [lin["visuals"][k] for k in seen if k in lin["visuals"]]
        direct = sum(1 for v in lin["visuals"].values() if any(f["node"] == nid for f in v["fields"]))
        rows.append({"Measure": n["name"], "Table": n["table"], "On visuals directly": direct, "Visuals incl. nested": len(vis),
                     "Pages": ", ".join(sorted({v["page"] for v in vis})), "Format": n["format"], "DAX": n["expression"]})
    return pd.DataFrame(rows, columns=["Measure", "Table", "On visuals directly", "Visuals incl. nested", "Pages", "Format", "DAX"]
                        ).sort_values(["Visuals incl. nested", "Measure"], ascending=[False, True], ignore_index=True)


def render(lin: dict, height: int = 760, max_all: int = 150) -> None:
    """The interactive view: pages and visuals on the left, lineage in the middle, DAX on the right."""
    import json
    from pathlib import Path

    import streamlit as st

    data = {"pages": lin["pages"], "visuals": lin["visuals"], "nodes": lin["nodes"], "edges": lin["edges"], "maxAll": max_all}
    payload = json.dumps(data, default=str).replace("</", "<\\/")  # so the JSON can't close the script tag
    html = Path(__file__).with_name("report_lineage.html").read_text(encoding="utf-8")
    st.iframe(html.replace("__DATA__", payload), height=height)
