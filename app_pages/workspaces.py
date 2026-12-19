import html
import uuid

import pandas as pd
import streamlit as st

from src import fabric_client as fc
from src import ui
from src.model_info import from_definition, report_from_definition

st.set_page_config(page_title="Workspaces", page_icon=":material/cloud:", layout="wide")

RED, RED_DARK, RED_SOFT, INK, G5, G3, G1 = "#D71920", "#A8121A", "#FDECEC", "#1E2024", "#80858D", "#D5D8DC", "#F2F3F5"

st.markdown(f"""
<style>
.ws-hero {{ background: linear-gradient(120deg, {RED} 0%, {RED_DARK} 100%); color:#fff; border-radius:18px;
  padding:22px 28px; margin-bottom:16px; position:relative; overflow:hidden; }}
.ws-hero:after {{ content:""; position:absolute; right:-70px; top:-70px; width:240px; height:240px; border-radius:50%; background:#fff; opacity:.08; }}
.ws-hero .t {{ font-weight:800; font-size:clamp(1.4rem, 3.5vw, 2.4rem); line-height:1.2; display:flex; align-items:center; }}
.ws-hero .s {{ margin-top:6px; font-size:15px; color:#FFE3E4; }}
.ws-tile {{ display:inline-flex; align-items:center; justify-content:center; width:1.5em; height:1.5em; border-radius:.35em;
  background:rgba(255,255,255,.18); border:1px solid rgba(255,255,255,.35); margin-right:.45em; flex:none; }}
.ws-status {{ display:inline-flex; align-items:center; gap:8px; margin-top:12px; background:rgba(255,255,255,.16);
  border:1px solid rgba(255,255,255,.3); padding:4px 12px; border-radius:999px; font-size:13px; font-weight:600; }}
.ws-status i {{ width:8px; height:8px; border-radius:50%; background:#7CF29A; display:block; }}
.ws-status.off i {{ background:#FFC2C4; }}
.ws-grid {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(150px, 1fr)); gap:12px; margin:6px 0 14px; }}
.ws-stat {{ background:#fff; border:1px solid {G3}; border-radius:12px; padding:12px 14px; position:relative; }}
.ws-stat:before {{ content:""; position:absolute; left:0; top:12px; bottom:12px; width:3px; border-radius:3px; background:{G3}; }}
.ws-stat.hot:before {{ background:{RED}; }}
.ws-stat .l {{ font-size:11px; font-weight:700; letter-spacing:.06em; text-transform:uppercase; color:{G5}; display:flex; align-items:center; gap:6px; }}
.ws-stat .v {{ font-size:26px; font-weight:700; color:{INK}; line-height:1.2; margin-top:4px; }}
.ws-card {{ background:#fff; border:1px solid {G3}; border-radius:14px; padding:16px 18px; }}
.ws-card h4 {{ margin:0 0 10px; padding:0; font-size:15px; font-weight:700; color:{INK}; }}
.ws-bar {{ display:grid; grid-template-columns:150px 1fr 40px; align-items:center; gap:10px; font-size:13px; color:#4A4E55; padding:5px 0; }}
.ws-track {{ height:8px; background:{G1}; border-radius:999px; overflow:hidden; }}
.ws-fill {{ height:100%; background:{G5}; border-radius:999px; }}
.ws-fill.top {{ background:{RED}; }}
.ws-n {{ text-align:right; font-weight:600; color:{INK}; }}
.ws-help {{ font-size:13px; color:{G5}; line-height:1.5; }}
.ws-help code {{ font-size:12px; }}
div[data-testid="stTabs"] button[aria-selected="true"] p {{ color:{RED}; font-weight:700; }}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"] {{ background-color:{RED}; }}
</style>
""", unsafe_allow_html=True)

CLOUD = ('<svg width="0.9em" height="0.9em" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4" '
         'stroke-linecap="round" stroke-linejoin="round"><path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"/></svg>')

# Friendly names + icons for Fabric item types
TYPE_LABELS = {
    "Report": ("Reports", "bar_chart"), "SemanticModel": ("Semantic models", "database"),
    "Dashboard": ("Dashboards", "dashboard"), "PaginatedReport": ("Paginated reports", "description"),
    "Dataflow": ("Dataflows", "account_tree"), "Lakehouse": ("Lakehouses", "water"),
    "Warehouse": ("Warehouses", "warehouse"), "Notebook": ("Notebooks", "code"),
    "DataPipeline": ("Pipelines", "conversion_path"), "SQLEndpoint": ("SQL endpoints", "dns"),
    "Environment": ("Environments", "eco"), "Eventhouse": ("Eventhouses", "bolt"),
    "KQLDatabase": ("KQL databases", "storage"), "MirroredDatabase": ("Mirrored DBs", "content_copy"),
}
KEY_TYPES = ["Report", "SemanticModel", "Dataflow", "Lakehouse", "Warehouse", "Notebook", "DataPipeline", "Dashboard"]

ss = st.session_state
ss.setdefault("fab_connected", False)


def hero(sub: str, connected: bool):
    status = ('<span class="ws-status"><i></i>Connected · ' + html.escape(ss.get("fab_method_label", "")) + "</span>"
              if connected else '<span class="ws-status off"><i></i>Not connected</span>')
    st.markdown(f'<div class="ws-hero"><div class="t"><span class="ws-tile">{CLOUD}</span>Workspaces</div>'
                f'<div class="s">{sub}</div>{status}</div>', unsafe_allow_html=True)


def stat_grid(items_):
    cells = "".join(f'<div class="ws-stat{" hot" if hot else ""}"><div class="l">{html.escape(l)}</div>'
                    f'<div class="v">{v}</div></div>' for l, v, hot in items_)
    st.markdown(f'<div class="ws-grid">{cells}</div>', unsafe_allow_html=True)


def bars(counts: pd.Series, title: str):
    if counts.empty:
        return
    peak = max(int(counts.max()), 1)
    rows = "".join(
        f'<div class="ws-bar"><span>{html.escape(TYPE_LABELS.get(t, (t, ""))[0])}</span><div class="ws-track">'
        f'<div class="ws-fill{" top" if i == 0 else ""}" style="width:{n / peak * 100:.0f}%"></div></div>'
        f'<span class="ws-n">{n}</span></div>' for i, (t, n) in enumerate(counts.items()))
    st.markdown(f'<div class="ws-card"><h4>{html.escape(title)}</h4>{rows}</div>', unsafe_allow_html=True)


def col(df, *names, default=None):
    for n in names:
        if n in df.columns:
            return df[n]
    return pd.Series([default] * len(df), index=df.index)


# ---------------------------------------------------------------- not installed
if fc.pf is None:
    hero("Browse your Fabric and Power BI workspaces live.", False)
    st.error("pyfabricops isn't installed in this environment.", icon=":material/error:")
    st.code("pip install -U pyfabricops", language="bash")
    st.stop()

# ---------------------------------------------------------------- sign in
if not ss.fab_connected:
    hero("Connect to Microsoft Fabric and Power BI to browse workspaces, reports, models and more.", False)
    left, right = st.columns([3, 2], gap="large")
    with left:
        method = st.segmented_control(
            "Sign-in method",
            options=["browser", "spn", "dotenv"],
            format_func={"browser": ":material/login: Browser sign-in",
                         "spn": ":material/key: Service principal",
                         "dotenv": ":material/description: .env file"}.get,
            default="browser", key="fab_method_pick")
        tenant = client = secret = ""
        if method == "spn":
            tenant = st.text_input("Tenant ID", placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx")
            client = st.text_input("Client (app) ID", placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx")
            secret = st.text_input("Client secret", type="password")
        ready = method == "browser" or method == "dotenv" or (method == "spn" and tenant and client and secret)
        if st.button("Connect", type="primary", icon=":material/link:", disabled=not (method and ready)):
            with st.spinner("Connecting… (browser sign-in opens a new browser tab)" if method == "browser" else "Connecting…"):
                ok, err = fc.connect(method, tenant, client, secret)
            if ok:
                ss.fab_connected = True
                ss.fab_method = method
                ss.fab_method_label = {"browser": "browser sign-in", "spn": "service principal", "dotenv": ".env file"}[method]
                ss.fab_auth_key = f"{method}:{client or ''}:{uuid.uuid4().hex[:8]}"
                st.rerun()
            else:
                st.error(f"Couldn't connect. {err or ''}", icon=":material/error:")
    with right:
        st.markdown(
            '<div class="ws-card"><h4>How each option works</h4><div class="ws-help">'
            '<b>Browser sign-in</b> opens the Microsoft sign-in page on this computer and uses your own account. '
            'Best for running the app locally.<br><br>'
            '<b>Service principal</b> uses an Azure app registration. Your tenant admin must allow service principals '
            'to use Fabric APIs, and the app must be a member of each workspace. The secret is kept in memory only '
            'while the app runs.<br><br>'
            '<b>.env file</b> reads <code>FAB_TENANT_ID</code>, <code>FAB_CLIENT_ID</code> and '
            '<code>FAB_CLIENT_SECRET</code> from a <code>.env</code> file in the project folder.'
            '</div></div>', unsafe_allow_html=True)
    st.stop()

# ---------------------------------------------------------------- connected
key = ss.fab_auth_key
with st.spinner("Loading workspaces…"):
    ws_df, ws_err = fc.workspaces(key)
    cap_df, _ = fc.capacities(key)

hero("Live view of your Fabric and Power BI workspaces.", True)

bar_l, bar_r1, bar_r2 = st.columns([6, 1, 1], vertical_alignment="center")
with bar_r1:
    if st.button("Reload", icon=":material/refresh:", width="stretch"):
        st.cache_data.clear()
        st.rerun()
with bar_r2:
    if st.button("Disconnect", icon=":material/logout:", width="stretch"):
        fc.disconnect(ss.fab_method, set_by_app=ss.fab_method == "spn")
        for k in ("fab_connected", "fab_method", "fab_method_label", "fab_auth_key", "fab_scan"):
            ss.pop(k, None)
        st.rerun()

if ws_err or ws_df.empty:
    st.warning(f"No workspaces returned. {ws_err or 'This account may not have access to any workspaces.'}",
               icon=":material/warning:")
    st.stop()

ws_df = ws_df.copy()
ws_df["Name"] = col(ws_df, "displayName", "name")
ws_df["Type"] = col(ws_df, "type", default="Workspace")
ws_df["capacityId"] = col(ws_df, "capacityId")
cap_names = {}
if not cap_df.empty and "id" in cap_df.columns:
    cap_names = {str(r["id"]).lower(): f'{r.get("displayName", "")} ({r.get("sku", "")})' for _, r in cap_df.iterrows()}
ws_df["Capacity"] = ws_df["capacityId"].map(lambda c: cap_names.get(str(c).lower(), "Assigned") if pd.notna(c) and c else "Shared / Pro")

on_capacity = int((ws_df["Capacity"] != "Shared / Pro").sum())
stat_grid([("Workspaces", len(ws_df), True), ("On a capacity", on_capacity, False),
           ("Shared / Pro", len(ws_df) - on_capacity, False), ("Capacities", len(cap_df) if not cap_df.empty else "—", False)])

tab_ws, tab_all = st.tabs([":material/folder_open: Workspace explorer", ":material/travel_explore: All workspaces"])

# ---------------------------------------------------------------- explorer
with tab_ws:
    names = ws_df.sort_values("Name", key=lambda s: s.str.lower())
    pick = st.selectbox("Workspace", options=names["id"].tolist(),
                        format_func=lambda i: names.set_index("id").loc[i, "Name"], key="fab_ws_pick")
    wrow = ws_df.set_index("id").loc[pick]
    ws_url = f"https://app.powerbi.com/groups/{pick}/list"
    st.caption(f"{wrow['Type']} · {wrow['Capacity']} · [Open in Power BI ↗]({ws_url})")

    with st.spinner("Loading items…"):
        it_df, it_err = fc.items(key, pick)
    if it_err:
        st.warning(f"Couldn't list items. {it_err}", icon=":material/warning:")
    it_df = it_df.copy()
    if not it_df.empty:
        it_df["Name"] = col(it_df, "displayName")
        it_df["Type"] = col(it_df, "type", default="Unknown")
    counts = it_df["Type"].value_counts() if not it_df.empty else pd.Series(dtype=int)

    stat_grid([(TYPE_LABELS[t][0], int(counts.get(t, 0)), t in ("Report", "SemanticModel")) for t in KEY_TYPES]
              + [("All items", int(counts.sum()), False)])

    t_over, t_items, t_rep, t_models, t_access = st.tabs([
        ":material/insights: Overview", ":material/list: All items", ":material/bar_chart: Reports",
        ":material/database: Semantic models", ":material/group: Access"])

    def link_for(row):
        t, i = row["Type"], row["id"]
        if t == "Report":
            return f"https://app.powerbi.com/groups/{pick}/reports/{i}"
        if t == "SemanticModel":
            return f"https://app.powerbi.com/groups/{pick}/datasets/{i}/details"
        return ws_url

    with t_over:
        if counts.empty:
            st.caption("This workspace is empty.")
        else:
            bars(counts, "Items by type")

    with t_items:
        if it_df.empty:
            st.caption("No items.")
        else:
            c1, c2 = st.columns([2, 3])
            with c1:
                types = st.multiselect("Type", sorted(it_df["Type"].unique()), key="fab_type_filter",
                                       format_func=lambda t: TYPE_LABELS.get(t, (t, ""))[0])
            with c2:
                q = st.text_input("Search", placeholder="Search names and descriptions", key="fab_item_q", icon=":material/search:")
            view = it_df
            if types:
                view = view[view["Type"].isin(types)]
            if q:
                view = view[view.astype(str).apply(lambda s: s.str.contains(q, case=False, na=False)).any(axis=1)]
            view = view.assign(Open=view.apply(link_for, axis=1), Description=col(view, "description", default=""))
            st.dataframe(view[["Name", "Type", "Description", "Open", "id"]], hide_index=True, width="stretch",
                         column_config={"Open": st.column_config.LinkColumn("Open", display_text="Open ↗"),
                                        "id": st.column_config.TextColumn("ID", width="small")})
            st.caption(f"{len(view)} of {len(it_df)} items")

    with t_rep:
        rep = it_df[it_df["Type"] == "Report"] if not it_df.empty else it_df
        if rep.empty:
            st.caption("No reports in this workspace.")
        else:
            rep = rep.assign(Open=rep.apply(link_for, axis=1), Description=col(rep, "description", default=""))
            st.dataframe(rep[["Name", "Description", "Open"]], hide_index=True, width="stretch",
                         column_config={"Open": st.column_config.LinkColumn("Open", display_text="Open in Power BI ↗")})
            rid = st.selectbox("Report", rep["id"].tolist(), format_func=lambda i: rep.set_index("id").loc[i, "Name"], key="fab_rep_pick")
            if st.button("Analyse this report", icon=":material/query_stats:", type="primary", key="fab_analyse_report"):
                with st.spinner("Downloading the report definition…"):
                    raw, derr = fc.report_definition(key, pick, rid)
                rinfo = report_from_definition(raw) if raw and not derr else None
                if not rinfo:
                    st.error(f"Couldn't read this report's definition. {derr or ''}", icon=":material/error:")
                else:
                    ss.live_report = {"id": rid, "ws": pick, "name": rep.set_index("id").loc[rid, "Name"], **rinfo}
                    meta, _ = fc.powerbi(key, f"/groups/{pick}/reports/{rid}")
                    ds = meta["datasetId"].iloc[0] if not meta.empty and "datasetId" in meta else None
                    if ds and ss.get("live_model_id") == ds:
                        ss.live_model.report = rinfo  # enables unused-field checks on the live model
                        st.toast("Report linked to the loaded live model.", icon=":material/link:")
            lr = ss.get("live_report")
            if lr and lr["id"] == rid:
                v = lr["visuals"]
                per_page = v.groupby("Page Name")["Visual ID"].nunique() if not v.empty else pd.Series(dtype=int)
                stat_grid([("Pages", len(lr["pages"]), True), ("Visuals", int(v["Visual ID"].nunique()) if not v.empty else 0, False),
                           ("Fields used", int(v["Field Query Name"].replace("", pd.NA).dropna().nunique()) if not v.empty else 0, False)])
                b1, b2 = st.columns(2)
                with b1:
                    bars(per_page.sort_values(ascending=False), "Visuals per page")
                with b2:
                    if not v.empty:
                        bars(v.drop_duplicates("Visual ID")["Visual Type"].value_counts(), "Visual types")
                st.dataframe(v, hide_index=True, width="stretch")

    with t_models:
        mod = it_df[it_df["Type"] == "SemanticModel"] if not it_df.empty else it_df
        if mod.empty:
            st.caption("No semantic models in this workspace.")
        else:
            mid = st.selectbox("Semantic model", mod["id"].tolist(),
                               format_func=lambda i: mod.set_index("id").loc[i, "Name"], key="fab_model_pick")
            st.caption(f"[Open model in Power BI ↗](https://app.powerbi.com/groups/{pick}/datasets/{mid}/details)")
            mname = mod.set_index("id").loc[mid, "Name"]
            if st.button("Analyse this model", icon=":material/query_stats:", type="primary", key="fab_analyse_model"):
                with st.spinner(f"Downloading the definition of {mname}…"):
                    raw, derr = fc.model_definition(key, pick, mid)
                if derr or not raw:
                    st.error(f"Couldn't get the model definition. {derr or ''} "
                             "This needs write access to the model (Contributor or above).", icon=":material/error:")
                else:
                    try:
                        live = from_definition(raw, mname)
                        live.notes.append(f"Live model from workspace {wrow['Name']}.")
                        ss.live_model, ss.live_model_id, ss.live_model_ws = live, mid, pick
                        ss.model_default = "live"
                        for k in ("hc_src", "dd_src", "doc_src", "mdl_src", "rl_src", "dev_src"):
                            ss.pop(k, None)  # so each page opens on the live model
                    except Exception as e:
                        st.error(f"Couldn't read the model definition: {e}", icon=":material/error:")
            if ss.get("live_model_id") == mid:
                lm = ss.live_model
                cnt = lm.counts()
                st.success(f"Loaded **{lm.name}**: {cnt['tables']} tables, {cnt['measures']} measures, "
                           f"{cnt['relationships']} relationships. Open it on any of these pages:", icon=":material/check_circle:")
                l1, l2, l3, l4 = st.columns(4)
                with l1:
                    ui.page_link("app_pages/modelling.py", label="Modelling", icon=":material/schema:")
                with l2:
                    ui.page_link("app_pages/health_check.py", label="Health check", icon=":material/health_and_safety:")
                with l3:
                    ui.page_link("app_pages/dax_dependencies.py", label="DAX dependencies", icon=":material/account_tree:")
                with l4:
                    ui.page_link("app_pages/documentation.py", label="Documentation", icon=":material/description:")
            st.markdown("**Refresh history**")
            with st.spinner("Loading refresh history…"):
                rf, rf_err = fc.refreshes(key, pick, mid)
            if rf_err:
                st.info(f"Refresh history isn't available for this model. {rf_err}", icon=":material/info:")
            elif rf.empty:
                st.caption("No refreshes recorded.")
            else:
                rf = rf.copy()
                for c in ("startTime", "endTime"):
                    if c in rf.columns:
                        rf[c] = pd.to_datetime(rf[c], errors="coerce", utc=True)
                if {"startTime", "endTime"} <= set(rf.columns):
                    rf["Duration (min)"] = ((rf["endTime"] - rf["startTime"]).dt.total_seconds() / 60).round(1)
                last = str(rf.iloc[0].get("status", "Unknown"))
                ok = int((col(rf, "status") == "Completed").sum())
                failed = int((col(rf, "status") == "Failed").sum())
                stat_grid([("Last refresh", last, last == "Failed"), ("Completed", ok, False), ("Failed", failed, failed > 0)])
                show = [c for c in ("status", "refreshType", "startTime", "endTime", "Duration (min)", "serviceExceptionJson") if c in rf.columns]

                def tint(v):
                    return (f"background-color:{RED_SOFT};color:{RED_DARK};font-weight:600" if v == "Failed"
                            else f"color:{G5}" if v in ("Completed",) else "")
                st.dataframe(rf[show].style.map(tint, subset=["status"]) if "status" in show else rf[show],
                             hide_index=True, width="stretch")

    with t_access:
        with st.spinner("Loading access…"):
            ra, ra_err = fc.role_assignments(key, pick)
        if ra_err or ra.empty:
            st.caption(f"Access list isn't available. {ra_err or ''}")
        else:
            ra = ra.assign(Who=col(ra, "principal_displayName"), Kind=col(ra, "principal_type"),
                           Email=col(ra, "principal_userDetails_userPrincipalName", default=""), Role=col(ra, "role"))
            st.dataframe(ra[["Who", "Kind", "Email", "Role"]], hide_index=True, width="stretch")
            bars(ra["Role"].value_counts(), "People and groups by role")

# ---------------------------------------------------------------- all workspaces
with tab_all:
    st.dataframe(ws_df[["Name", "Type", "Capacity", "id"]].assign(
        Open=ws_df["id"].map(lambda i: f"https://app.powerbi.com/groups/{i}/list")),
        hide_index=True, width="stretch",
        column_config={"Open": st.column_config.LinkColumn("Open", display_text="Open ↗"), "id": "ID"})

    st.markdown("**Count items across every workspace**")
    st.caption(f"Lists the items in all {len(ws_df)} workspaces. This makes one API call per workspace.")
    if st.button("Scan all workspaces", icon=":material/radar:", type="primary"):
        rows, prog = [], st.progress(0.0)
        for n, (_, w) in enumerate(ws_df.iterrows(), 1):
            d, e = fc.items(key, w["id"])
            c = d["type"].value_counts() if not d.empty and "type" in d.columns else pd.Series(dtype=int)
            rows.append({"Workspace": w["Name"], **{TYPE_LABELS[t][0]: int(c.get(t, 0)) for t in KEY_TYPES},
                         "All items": int(c.sum()), "Error": e or ""})
            prog.progress(n / len(ws_df), text=f"Scanning {w['Name']}")
        prog.empty()
        ss.fab_scan = pd.DataFrame(rows)
    if "fab_scan" in ss:
        scan = ss.fab_scan
        totals = scan[[TYPE_LABELS[t][0] for t in KEY_TYPES]].sum()
        stat_grid([(k, int(v), k in ("Reports", "Semantic models")) for k, v in totals.items()])
        cols = [c for c in scan.columns if c != "Error" or scan["Error"].any()]
        st.dataframe(scan[cols].sort_values("All items", ascending=False), hide_index=True, width="stretch")
        st.download_button("Download scan (CSV)", scan.to_csv(index=False), "workspace_scan.csv", "text/csv",
                           icon=":material/download:")
