import pandas as pd
import streamlit as st

from src import dax, ui
from src.graph_view import render_graph
from src.health import _strip_agg
from src.model_source import pick_model

ui.setup("DAX dependencies", ":material/account_tree:")
ui.hero("DAX dependencies", "See what each measure is built from, and what breaks if you change it.", icon="tree")

mi = pick_model("dd")
if mi is None:
    st.stop()

KINDS = {"column": {"label": "Column", "color": "#80858D"}, "calc": {"label": "Calculated column", "color": "#D97706"},
         "measure": {"label": "Measure", "color": "#D71920"}, "table": {"label": "Calculated table", "color": "#7C3AED"},
         "visual": {"label": "Visual", "color": "#2563EB"}}

measure_names = {m["name"]: m for m in mi.measures}
col_lookup = {(t, c["name"]): c for t, i in mi.tables.items() for c in i["columns"]}
nodes, edges, used_cols = {}, set(), set()


def mid(name):
    return f"m:{name}"


def cid(t, c):
    return f"c:{t}[{c}]"


for m in mi.measures:
    nodes[mid(m["name"])] = {"id": mid(m["name"]), "label": m["name"], "kind": "measure", "sub": m["table"], "code": m["expression"],
                             "props": {"Table": m["table"], "Format": m.get("format") or "", "Folder": m.get("folder") or ""}}
for t, info in mi.tables.items():
    for c in info["columns"]:
        if c.get("expression"):
            nodes[cid(t, c["name"])] = {"id": cid(t, c["name"]), "label": c["name"], "kind": "calc", "sub": t, "code": c["expression"],
                                        "props": {"Table": t, "Type": c.get("type", "")}}
    if info.get("expression"):
        nodes[f"t:{t}"] = {"id": f"t:{t}", "label": t, "kind": "table", "sub": "", "code": info["expression"], "props": {}}


def link_refs(owner_id, owner_table, expr):
    q, bare = dax.references(expr)
    for t, n in q:
        if (t, n) in col_lookup:
            used_cols.add((t, n)); edges.add((cid(t, n), owner_id))
        elif n in measure_names:
            edges.add((mid(n), owner_id))
    for n in bare:
        if n in measure_names:
            edges.add((mid(n), owner_id))
        elif (owner_table, n) in col_lookup:
            used_cols.add((owner_table, n)); edges.add((cid(owner_table, n), owner_id))


for m in mi.measures:
    link_refs(mid(m["name"]), m["table"], m["expression"])
for t, info in mi.tables.items():
    for c in info["columns"]:
        if c.get("expression"):
            link_refs(cid(t, c["name"]), t, c["expression"])
    if info.get("expression"):
        link_refs(f"t:{t}", t, info["expression"])

for (t, n) in used_cols:
    nodes.setdefault(cid(t, n), {"id": cid(t, n), "label": n, "kind": "column", "sub": t,
                                 "props": {"Table": t, "Type": col_lookup[(t, n)].get("type", "")}})

# visuals that use measures / columns
show_visuals = st.toggle("Include report visuals", value=bool(mi.report), disabled=not mi.report,
                         help="Adds the visuals that use each measure, so 'used by' reaches the report.")
if show_visuals and mi.report and not mi.report["visuals"].empty:
    vis = mi.report["visuals"]
    tables = sorted(mi.tables, key=len, reverse=True)
    for _, r in vis.iterrows():
        q = _strip_agg(str(r.get("Field Query Name", "")))
        tgt = next((t for t in tables if q.startswith(t + ".")), None)
        if not tgt:
            continue
        field = q[len(tgt) + 1:]
        src = mid(field) if field in measure_names else cid(tgt, field) if (tgt, field) in col_lookup else None
        if not src:
            continue
        vid = f"v:{r.get('Page Name', '')}|{r.get('Visual ID', '')}"
        nodes.setdefault(vid, {"id": vid, "label": str(r.get("Visual Type", "visual")), "kind": "visual",
                               "sub": f"{r.get('Page Name', '')}", "props": {"Page": r.get("Page Name", ""), "Visual ID": r.get("Visual ID", "")}})
        if src not in nodes:
            nodes[src] = {"id": src, "label": field, "kind": "column", "sub": tgt, "props": {"Table": tgt}}
        edges.add((src, vid))

edge_list = [{"source": s, "target": t} for s, t in edges if s in nodes and t in nodes]
inc = {k: 0 for k in nodes}
out = {k: 0 for k in nodes}
for e in edge_list:
    out[e["source"]] += 1; inc[e["target"]] += 1

top = max((m for m in mi.measures), key=lambda m: out.get(mid(m["name"]), 0), default=None)
orphans = [m for m in mi.measures if out.get(mid(m["name"]), 0) == 0]
ui.stats([("Measures", len(mi.measures), False), ("Calculated columns", sum(1 for n in nodes.values() if n["kind"] == "calc"), False),
          ("Links", len(edge_list), False),
          ("Most reused", top["name"] if top else "—", True, f"used by {out.get(mid(top['name']), 0)}" if top else ""),
          ("Not used anywhere", len(orphans), len(orphans) > 0)])

if not nodes:
    st.info("This model has no measures or calculated columns to trace.", icon=":material/info:")
    st.stop()

render_graph({"mode": "focus", "nodes": list(nodes.values()), "edges": edge_list, "kinds": KINDS,
              "listKinds": ["measure", "calc", "table"], "focus": mid(top["name"]) if top else None, "depth": 3,
              "codeLabel": "DAX", "inLabel": "Depends on", "outLabel": "Used by"}, height=700)

st.markdown("#### Impact list")
st.caption("For each measure: how many things it uses, and how many measures, columns and visuals would break if you renamed it.")


def downstream(nid):
    seen, stack = set(), [nid]
    while stack:
        cur = stack.pop()
        for e in edge_list:
            if e["source"] == cur and e["target"] not in seen:
                seen.add(e["target"]); stack.append(e["target"])
    return seen


rows = []
for m in mi.measures:
    d = downstream(mid(m["name"]))
    rows.append({"Measure": m["name"], "Table": m["table"], "Uses": inc.get(mid(m["name"]), 0),
                 "Directly used by": out.get(mid(m["name"]), 0),
                 "Everything downstream": len(d), "Visuals affected": sum(1 for x in d if x.startswith("v:")),
                 "DAX": m["expression"]})
impact = pd.DataFrame(rows).sort_values("Everything downstream", ascending=False) if rows else pd.DataFrame()
st.dataframe(impact, hide_index=True, width="stretch",
             column_config={"DAX": st.column_config.TextColumn(width="large"),
                            "Everything downstream": st.column_config.ProgressColumn(
                                format="%d", min_value=0, max_value=int(impact["Everything downstream"].max() or 1) if not impact.empty else 1)})
