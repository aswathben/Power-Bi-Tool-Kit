import pandas as pd
import streamlit as st

from src import fabric_client as fc
from src import ui

ui.setup("Refresh monitor", ":material/sync:")
ui.hero("Refresh monitor", "Last refresh of every semantic model: failures, slow refreshes and stale data.", icon="refresh")
key = ui.need_connection()
ss = st.session_state

ws_df, ws_err = fc.workspaces(key)
if ws_err or ws_df.empty:
    st.warning(f"No workspaces returned. {ws_err or ''}", icon=":material/warning:")
    st.stop()
ws_df = ws_df.assign(Name=ws_df.get("displayName", ws_df.get("name")))
names = dict(zip(ws_df["id"], ws_df["Name"]))

c1, c2, c3 = st.columns([4, 1.4, 1.2], vertical_alignment="bottom")
with c1:
    picked = st.multiselect("Workspaces", list(names), default=list(names)[:25], format_func=names.get, key="rm_ws",
                            help="Each semantic model is one API call, so start with the workspaces you care about.")
with c2:
    stale_h = st.number_input("Stale after (hours)", min_value=1, max_value=720, value=48, step=12, key="rm_stale")
with c3:
    go = st.button("Check refreshes", icon=":material/sync:", type="primary", width="stretch", disabled=not picked)

if go:
    rows, prog = [], st.progress(0.0)
    models = []
    for w in picked:
        it, _ = fc.items(key, w)
        if not it.empty and "type" in it.columns:
            for _, m in it[it["type"] == "SemanticModel"].iterrows():
                models.append((w, m["id"], m.get("displayName", m["id"])))
    now = pd.Timestamp.now(tz="UTC")
    for i, (w, mid, mname) in enumerate(models, 1):
        prog.progress(i / max(len(models), 1), text=f"{names[w]} · {mname}")
        rf, err = fc.refreshes(key, w, mid, top=10)
        base = {"Workspace": names[w], "Model": mname, "ws": w, "id": mid}
        if err or rf.empty or "status" not in rf.columns:
            rows.append({**base, "Last status": "No history", "Note": err or "No refreshes recorded (DirectQuery, or never refreshed)."})
            continue
        rf = rf.copy()
        for c in ("startTime", "endTime"):
            rf[c] = pd.to_datetime(rf.get(c), errors="coerce", utc=True)
        rf["mins"] = (rf["endTime"] - rf["startTime"]).dt.total_seconds() / 60
        last = rf.iloc[0]
        ok = rf[rf["status"] == "Completed"]
        last_ok = ok["endTime"].max() if not ok.empty else pd.NaT
        recent = rf[rf["startTime"] >= now - pd.Timedelta(hours=24)]
        rows.append({**base, "Last status": last["status"], "Last refresh": last["startTime"], "Duration (min)": round(last["mins"], 1) if pd.notna(last["mins"]) else None,
                     "Avg duration (min)": round(ok["mins"].mean(), 1) if not ok.empty else None,
                     "Hours since success": round((now - last_ok).total_seconds() / 3600, 1) if pd.notna(last_ok) else None,
                     "Failures (24h)": int((recent["status"] == "Failed").sum()), "Type": last.get("refreshType", ""),
                     "Note": str(last.get("serviceExceptionJson", "") or "")[:300]})
    prog.empty()
    ss.rm_result = pd.DataFrame(rows)
    ss.rm_checked = pd.Timestamp.now()

if "rm_result" not in ss:
    st.caption("Pick workspaces and click **Check refreshes**.")
    st.stop()

df = ss.rm_result.reindex(columns=list(dict.fromkeys(
    list(ss.rm_result.columns) + ["Last status", "Last refresh", "Duration (min)", "Avg duration (min)", "Hours since success",
                                  "Failures (24h)", "Type", "Note"])))
if df.empty:
    st.info("No semantic models in the selected workspaces.", icon=":material/info:")
    st.stop()
st.caption(f"Checked {ss.rm_checked:%d %b %Y %H:%M}")
hist = df[df["Last status"] != "No history"]
failed_now = df[df["Last status"] == "Failed"]
fail24 = df[df.get("Failures (24h)", pd.Series(0, index=df.index)).fillna(0) > 0]
stale = hist[(hist["Hours since success"].isna()) | (hist["Hours since success"] > stale_h)]
ui.stats([("Models", len(df), False), ("Failing now", len(failed_now), len(failed_now) > 0),
          ("Failures in 24h", int(df.get("Failures (24h)", pd.Series(dtype=int)).fillna(0).sum()), len(fail24) > 0),
          (f"Stale > {stale_h}h", len(stale), len(stale) > 0), ("No history", int((df["Last status"] == "No history").sum()), False),
          ("Slowest (min)", f"{hist['Duration (min)'].max():.0f}" if not hist.empty and hist["Duration (min)"].notna().any() else "—", False)])


def link(r):
    return f"https://app.powerbi.com/groups/{r['ws']}/datasets/{r['id']}/details"


df = df.assign(Open=df.apply(link, axis=1))
cfg = {"Open": st.column_config.LinkColumn("Open", display_text="Open ↗"),
       "Last refresh": st.column_config.DatetimeColumn(format="DD MMM HH:mm"), "Note": st.column_config.TextColumn(width="large")}
show = [c for c in ["Last status", "Workspace", "Model", "Last refresh", "Duration (min)", "Avg duration (min)", "Hours since success",
                    "Failures (24h)", "Type", "Note", "Open"] if c in df.columns]

t1, t2, t3, t4 = st.tabs([f":material/error: Failing · {len(failed_now)}", f":material/schedule: Stale · {len(stale)}",
                          ":material/speed: Slowest", f":material/list: All · {len(df)}"])
with t1:
    if failed_now.empty:
        st.success("No model's last refresh failed.", icon=":material/check_circle:")
    else:
        st.dataframe(ui.tint_status(df.loc[failed_now.index, show], "Last status"), hide_index=True, width="stretch", column_config=cfg)
with t2:
    if stale.empty:
        st.success(f"Every model refreshed successfully in the last {stale_h} hours.", icon=":material/check_circle:")
    else:
        st.dataframe(df.loc[stale.index, show].sort_values("Hours since success", ascending=False, na_position="first"),
                     hide_index=True, width="stretch", column_config=cfg)
with t3:
    slow = hist.dropna(subset=["Duration (min)"]).sort_values("Duration (min)", ascending=False).head(15)
    if slow.empty:
        st.caption("No durations recorded.")
    else:
        ui.bars(slow.set_index("Model")["Duration (min)"], "Last refresh duration (minutes)")
        st.dataframe(df.loc[slow.index, show], hide_index=True, width="stretch", column_config=cfg)
with t4:
    st.dataframe(ui.tint_status(df[show], "Last status", good=("Completed",)), hide_index=True, width="stretch", column_config=cfg)
    st.download_button("Download (CSV)", df.drop(columns=["ws", "id"]).to_csv(index=False), "refresh_monitor.csv", "text/csv",
                       icon=":material/download:")
