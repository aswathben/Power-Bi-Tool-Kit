import pandas as pd
import streamlit as st

from src import fabric_client as fc
from src import ui

ui.setup("Gateways & connections", ":material/router:")
ui.hero("Gateways & connections", "Every gateway and data connection your account can see, for audits and migrations.", icon="gateway")
key = ui.need_connection()

with st.spinner("Loading gateways and connections…"):
    gws, gerr = fc.gateways(key)
    cons, cerr = fc.connections(key)


def col(df, *names, default=""):
    for n in names:
        if n in df.columns:
            return df[n]
    return pd.Series([default] * len(df), index=df.index)


if not gws.empty:
    gws = gws.assign(Name=col(gws, "displayName", default="(unnamed)"), Type=col(gws, "type"), Version=col(gws, "version"),
                     Members=col(gws, "numberOfMemberGateways", default=None), Region=col(gws, "capacityId", "virtualNetworkAzureResource_resourceGroupName"))
if not cons.empty:
    cons = cons.assign(Name=col(cons, "displayName", default="(unnamed)"), Connectivity=col(cons, "connectivityType"),
                       Kind=col(cons, "connectionDetails_type"), Path=col(cons, "connectionDetails_path"),
                       Gateway=col(cons, "gatewayId"), Privacy=col(cons, "privacyLevel"),
                       Credential=col(cons, "credentialDetails_credentialType"))
    gw_name = dict(zip(gws["id"], gws["Name"])) if not gws.empty and "id" in gws else {}
    cons["Gateway name"] = cons["Gateway"].map(lambda g: gw_name.get(g, "") if g else "")

on_prem = int((gws["Type"] == "OnPremises").sum()) if not gws.empty else 0
ui.stats([("Gateways", len(gws), True), ("On-premises", on_prem, False), ("Virtual network", len(gws) - on_prem if not gws.empty else 0, False),
          ("Connections", len(cons), True), ("Via a gateway", int((cons["Gateway"].astype(str).str.len() > 0).sum()) if not cons.empty else 0, False),
          ("Cloud", int(cons["Connectivity"].astype(str).str.contains("Cloud").sum()) if not cons.empty else 0, False)])

t1, t2, t3 = st.tabs([f":material/router: Gateways · {len(gws)}", f":material/cable: Connections · {len(cons)}", ":material/insights: Breakdown"])
with t1:
    if gerr:
        st.info(f"Gateways aren't available for this account. {gerr}", icon=":material/info:")
    elif gws.empty:
        st.caption("No gateways.")
    else:
        if not cons.empty:
            gws["Connections"] = gws["id"].map(cons["Gateway"].value_counts()).fillna(0).astype(int)
        show = [c for c in ["Name", "Type", "Version", "Members", "Connections", "id"] if c in gws.columns]
        st.dataframe(gws[show], hide_index=True, width="stretch", column_config={"id": "ID"})
with t2:
    if cerr:
        st.info(f"Connections aren't available for this account. {cerr}", icon=":material/info:")
    elif cons.empty:
        st.caption("No connections.")
    else:
        f1, f2, f3 = st.columns([2, 2, 3])
        with f1:
            k = st.multiselect("Kind", sorted(cons["Kind"].dropna().astype(str).unique()), key="gw_kind")
        with f2:
            g = st.multiselect("Connectivity", sorted(cons["Connectivity"].dropna().astype(str).unique()), key="gw_conn")
        with f3:
            q = st.text_input("Search", placeholder="Search names, servers and paths", key="gw_q", icon=":material/search:")
        view = cons
        if k:
            view = view[view["Kind"].isin(k)]
        if g:
            view = view[view["Connectivity"].isin(g)]
        if q:
            view = view[view.astype(str).apply(lambda s: s.str.contains(q, case=False, na=False)).any(axis=1)]
        show = ["Name", "Kind", "Connectivity", "Path", "Gateway name", "Credential", "Privacy", "id"]
        st.dataframe(view[[c for c in show if c in view.columns]], hide_index=True, width="stretch",
                     column_config={"Path": st.column_config.TextColumn(width="large"), "id": "ID"})
        st.caption(f"{len(view)} of {len(cons)} connections")
        st.download_button("Download connections (CSV)", view.to_csv(index=False), "connections.csv", "text/csv", icon=":material/download:")
with t3:
    b1, b2 = st.columns(2)
    with b1:
        if not cons.empty:
            ui.bars(cons["Kind"].replace("", "Unknown").value_counts(), "Connections by kind")
            ui.bars(cons["Credential"].replace("", "Unknown").value_counts(), "Credential types")
    with b2:
        if not cons.empty:
            ui.bars(cons["Connectivity"].replace("", "Unknown").value_counts(), "Connectivity")
            gwc = cons[cons["Gateway name"] != ""]["Gateway name"].value_counts()
            ui.bars(gwc, "Connections per gateway")
