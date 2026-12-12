import pandas as pd
import streamlit as st

from src import fabric_client as fc
from src import ui
from src.graph_view import render_graph

ui.setup("Lineage", ":material/lan:")
ui.hero("Lineage", "Where each report's data comes from: report → semantic model → dataflow / lakehouse → source → gateway.", icon="lineage")
key = ui.need_connection()

ws_df, ws_err = fc.workspaces(key)
if ws_err or ws_df.empty:
    st.warning(f"No workspaces returned. {ws_err or ''}", icon=":material/warning:")
    st.stop()
names = dict(zip(ws_df["id"], ws_df.get("displayName", ws_df.get("name"))))
ws = st.selectbox("Workspace", list(names), format_func=names.get, key="ln_ws")

KINDS = {"gateway": {"label": "Gateway", "color": "#4A4E55"}, "source": {"label": "Data source", "color": "#0891B2"},
         "dataflow": {"label": "Dataflow", "color": "#7C3AED"}, "lake": {"label": "Lakehouse / warehouse", "color": "#059669"},
         "model": {"label": "Semantic model", "color": "#D97706"}, "report": {"label": "Report", "color": "#D71920"}}
LEVEL = {"gateway": 0, "source": 1, "dataflow": 2, "lake": 2, "model": 3, "report": 4}


def g(endpoint):
    df, err = fc.powerbi(key, endpoint)
    return df, err


with st.spinner("Tracing lineage…"):
    reports, rerr = g(f"/groups/{ws}/reports")
    models, merr = g(f"/groups/{ws}/datasets")
    flows, _ = g(f"/groups/{ws}/dataflows")
    up, _ = g(f"/groups/{ws}/datasets/upstreamDataflows")
    items, _ = fc.items(key, ws)
    gws, _ = fc.gateways(key)

if rerr and merr:
    st.error(f"Couldn't read this workspace from the Power BI API. {rerr}", icon=":material/error:")
    st.stop()

gw_names = dict(zip(gws["id"].astype(str).str.lower(), gws.get("displayName", gws["id"]))) if not gws.empty and "id" in gws else {}
lakes = items[items["type"].isin(["Lakehouse", "Warehouse", "SQLEndpoint"])] if not items.empty and "type" in items else pd.DataFrame()
lake_by_name = {str(r["displayName"]).lower(): r for _, r in lakes.iterrows()} if not lakes.empty else {}
lake_by_id = {str(r["id"]).lower(): r for _, r in lakes.iterrows()} if not lakes.empty else {}

nodes, edges = {}, set()


def node(nid, label, kind, sub="", **props):
    nodes.setdefault(nid, {"id": nid, "label": str(label), "kind": kind, "level": LEVEL[kind], "sub": sub,
                           "props": {k: v for k, v in props.items() if v not in (None, "") and not (isinstance(v, float) and pd.isna(v))}})
    return nid


def add_sources(owner_id, df):
    for _, s in df.iterrows():
        cd = {k.replace("connectionDetails_", ""): v for k, v in s.items() if str(k).startswith("connectionDetails_") and pd.notna(v)}
        server, db = str(cd.get("server", "")), str(cd.get("database", ""))
        # Fabric SQL endpoints: point at the lakehouse/warehouse item when we can find it
        lk = lake_by_name.get(db.lower())
        if lk is None:
            lk = lake_by_id.get(db.lower())
        if lk is not None and "fabric.microsoft.com" in server:
            lid = node(f"l:{lk['id']}", lk["displayName"], "lake", lk["type"], Type=lk["type"])
            edges.add((lid, owner_id))
            continue
        label = db or cd.get("url") or cd.get("path") or server or s.get("datasourceType", "Source")
        sid = node(f"s:{s.get('datasourceType', '')}|{server}|{db}|{cd.get('url', '')}|{cd.get('path', '')}", label, "source",
                   str(s.get("datasourceType", "")), Type=s.get("datasourceType"), Server=server, Database=db,
                   URL=cd.get("url"), Path=cd.get("path"), Gateway=gw_names.get(str(s.get("gatewayId", "")).lower(), s.get("gatewayId")))
        edges.add((sid, owner_id))
        gid = str(s.get("gatewayId", "") or "")
        if gid and gid != "nan":
            gw = node(f"g:{gid.lower()}", gw_names.get(gid.lower(), gid[:8] + "…"), "gateway", "Gateway", ID=gid)
            edges.add((gw, sid))


model_ids = set()
for _, m in models.iterrows():
    model_ids.add(m["id"])
    node(f"m:{m['id']}", m.get("name", m["id"]), "model", m.get("configuredBy", ""), Owner=m.get("configuredBy"),
         Refreshable=m.get("isRefreshable"), ID=m["id"])
for _, r in reports.iterrows():
    rid = node(f"r:{r['id']}", r.get("name", r["id"]), "report", r.get("reportType", "Report"), ID=r["id"], Link=r.get("webUrl"))
    ds = r.get("datasetId")
    if pd.notna(ds) and ds:
        if ds not in model_ids:
            node(f"m:{ds}", "Model in another workspace", "model", str(ds)[:8] + "…", ID=ds,
                 Workspace=r.get("datasetWorkspaceId"))
        edges.add((f"m:{ds}", rid))

with st.spinner("Reading data sources…"):
    for _, m in models.iterrows():
        src, _ = g(f"/groups/{ws}/datasets/{m['id']}/datasources")
        if not src.empty:
            add_sources(f"m:{m['id']}", src)
    for _, f in flows.iterrows():
        fid = node(f"f:{f['objectId']}", f.get("name", f["objectId"]), "dataflow", "Dataflow Gen1", ID=f["objectId"])
        src, _ = g(f"/groups/{ws}/dataflows/{f['objectId']}/datasources")
        if not src.empty:
            add_sources(fid, src)
    for _, u in up.iterrows():
        dfid, dsid = u.get("dataflowObjectId"), u.get("datasetObjectId")
        if pd.notna(dfid) and pd.notna(dsid):
            node(f"f:{dfid}", "Dataflow (other workspace)" if f"f:{dfid}" not in nodes else "", "dataflow")
            edges.add((f"f:{dfid}", f"m:{dsid}"))

kc = pd.Series([n["kind"] for n in nodes.values()]).value_counts() if nodes else pd.Series(dtype=int)
ui.stats([("Reports", int(kc.get("report", 0)), True), ("Semantic models", int(kc.get("model", 0)), False),
          ("Dataflows", int(kc.get("dataflow", 0)), False), ("Lakehouses / warehouses", int(kc.get("lake", 0)), False),
          ("Data sources", int(kc.get("source", 0)), False), ("Gateways", int(kc.get("gateway", 0)), False)])

render_graph({"mode": "levels", "nodes": list(nodes.values()), "edges": [{"source": s, "target": t} for s, t in edges if s in nodes and t in nodes],
              "kinds": KINDS, "columnLabels": {0: "Gateways", 1: "Sources", 2: "Dataflows & lakehouses", 3: "Semantic models", 4: "Reports"},
              "inLabel": "Gets data from", "outLabel": "Feeds", "emptyText": "No reports or models in this workspace."}, height=680)

with st.expander("Lineage as a table", icon=":material/table_rows:"):
    rows = [{"From": nodes[s]["label"], "From type": KINDS[nodes[s]["kind"]]["label"], "To": nodes[t]["label"],
             "To type": KINDS[nodes[t]["kind"]]["label"]} for s, t in edges if s in nodes and t in nodes]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
st.caption("Built from the Power BI REST API. Dataflows Gen2 and Fabric notebooks/pipelines don't report data sources here, so they may appear without inputs.")
