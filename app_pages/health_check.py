import hashlib
import io

import json

import pandas as pd
import streamlit as st

from src import compare, fixes, health, pbip, ui
from src.model_info import from_tmdl
from src.model_source import pick_model

def json_dump(o):
    return json.dumps(o, sort_keys=True, ensure_ascii=False)


ui.setup("Health check", ":material/health_and_safety:")
ui.hero("Health check", "Best-practice review of a model and report, with a to-do list of fixes.", icon="heart")

mi = pick_model("hc")
if mi is None:
    st.stop()

findings = health.run(mi)
score, grade = health.score(findings)
sev = findings["Severity"].value_counts() if not findings.empty else pd.Series(dtype=int)

# ---------- score + summary
left, right = st.columns([1, 2], gap="medium")
with left:
    pct = score / 100
    color = ui.RED if score < 75 else ui.G7
    C = 2 * 3.14159 * 54
    ui.card(f"Health score · {mi.name}", f"""
<div style="display:flex;align-items:center;gap:20px">
  <svg width="132" height="132" viewBox="0 0 132 132">
    <circle cx="66" cy="66" r="54" fill="none" stroke="{ui.G1}" stroke-width="12"/>
    <circle cx="66" cy="66" r="54" fill="none" stroke="{color}" stroke-width="12" stroke-linecap="round"
      stroke-dasharray="{C * pct:.1f} {C:.1f}" transform="rotate(-90 66 66)"/>
    <text x="66" y="64" text-anchor="middle" font-size="34" font-weight="800" fill="{ui.INK}">{score}</text>
    <text x="66" y="86" text-anchor="middle" font-size="13" fill="{ui.G5}">out of 100</text>
  </svg>
  <div><div style="font-size:44px;font-weight:800;color:{color};line-height:1">{grade}</div>
  <div class="ux-muted">{len(findings)} findings<br>{int(sev.get('High', 0))} high · {int(sev.get('Medium', 0))} medium · {int(sev.get('Low', 0))} low</div></div>
</div>""")
with right:
    c = mi.counts()
    ui.stats([("High", int(sev.get("High", 0)), sev.get("High", 0) > 0), ("Medium", int(sev.get("Medium", 0)), False),
              ("Low", int(sev.get("Low", 0)), False), ("Tables", c["tables"], False), ("Measures", c["measures"], False),
              ("Relationships", c["relationships"], False)])
    if not findings.empty:
        ui.bars(findings["Category"].value_counts(), "Findings by category")

for n in list(mi.notes) + findings.attrs.get("notes", []):
    st.caption(f"ℹ {n}")

if findings.empty:
    st.success("No issues found. This model follows every rule checked here.", icon=":material/verified:")
    st.stop()

# ---------- to-do list
st.markdown("#### To-do list")
f1, f2, f3 = st.columns([2, 2, 3])
with f1:
    sev_pick = st.multiselect("Severity", ["High", "Medium", "Low"], default=["High", "Medium", "Low"], key="hc_sev")
with f2:
    cat_pick = st.multiselect("Category", sorted(findings["Category"].unique()), key="hc_cat")
with f3:
    q = st.text_input("Search", placeholder="Search objects, rules or details", key="hc_q", icon=":material/search:")
view = findings[findings["Severity"].isin(sev_pick)]
if cat_pick:
    view = view[view["Category"].isin(cat_pick)]
if q:
    view = view[view.astype(str).apply(lambda s: s.str.contains(q, case=False, na=False)).any(axis=1)]

tab_rules, tab_all, tab_fix = st.tabs([":material/checklist: By rule", ":material/table_rows: All findings", ":material/build: Fix"])
with tab_rules:
    for rule, grp in view.groupby("Rule", sort=False):
        s = grp["Severity"].iloc[0]
        icon = {"High": ":material/error:", "Medium": ":material/warning:", "Low": ":material/info:"}[s]
        with st.expander(f"{rule} · {len(grp)}", icon=icon, expanded=s == "High"):
            st.markdown(f'<span class="ux-tag {"red" if s == "High" else "dark" if s == "Medium" else "grey"}">{s}</span> '
                        f'<span class="ux-muted">{ui.esc(grp["Detail"].iloc[0])}</span>', unsafe_allow_html=True)
            st.markdown(f"**How to fix:** {grp['How to fix'].iloc[0]}")
            st.dataframe(grp[["Object", "Detail"]], hide_index=True, width="stretch")
with tab_all:
    st.dataframe(ui.tint_status(view, "Severity"), hide_index=True, width="stretch",
                 column_config={"Detail": st.column_config.TextColumn(width="large"),
                                "How to fix": st.column_config.TextColumn(width="large")})
    st.caption(f"{len(view)} of {len(findings)} findings")

# ---------- one-click fixes
with tab_fix:
    ss = st.session_state
    up = ss.get("hc_file") if ss.get("hc_src", "upload") == "upload" else None
    pbix = up.getvalue() if up is not None else None
    proj_key = hashlib.md5((mi.name + str(len(findings)) + (hashlib.md5(pbix).hexdigest() if pbix else mi.source)).encode()).hexdigest()[:10]
    if ss.get("hc_proj_key") != proj_key:
        with st.spinner("Preparing the project files…"):
            ss.hc_proj = pbip.build_project(mi, pbix=pbix, include_auto_dates=True, prefer_tmdl=True)
            ss.hc_idmap = pbip.layout_id_map(pbix) if pbix else {}
        ss.hc_proj_key = proj_key
        ss.pop("hc_fix_result", None)

    st.caption("Pick the findings to fix. Each fix edits only the lines it needs in the TMDL / PBIR files. "
               "Preview the changes, then download the fixed project or keep editing it.")
    o1, o2, o3 = st.columns([1.3, 1.6, 1.3])
    col_action = o1.segmented_control("Unused columns", ["hide", "remove"], default="hide", key="hc_colact",
                                      format_func={"hide": "Hide them", "remove": "Remove them"}.get,
                                      help="Hiding is safe. Removing saves memory but breaks anything outside this report that uses them.")
    preset = o2.segmented_control("Preselect", ["safe", "all", "none"], default="safe", key="hc_preset",
                                  format_func={"safe": "Safe fixes", "all": "Everything", "none": "Nothing"}.get)
    fmt_all = o3.toggle("Also format all DAX", key="hc_fmtall", help="Lays out every measure with the DAX formatter.")
    plan = fixes.plan(findings, mi, col_action or "hide", ss.get("hc_idmap"))
    fixable_rules = {f.rule for f in plan}
    manual = findings[~findings["Rule"].isin(fixable_rules)]
    ui.stats([("Can be fixed", len(plan), True), ("Safe", sum(f.impact == fixes.SAFE for f in plan), False),
              ("Review first", sum(f.impact == fixes.REVIEW for f in plan), False),
              ("Change results", sum(f.impact == fixes.CHANGES for f in plan), False), ("Manual only", len(manual), False)])
    if not plan:
        st.info("None of these findings can be fixed automatically. See **By rule** for what to do.", icon=":material/info:")
    else:
        pick_default = {"safe": lambda f: f.default, "all": lambda f: True, "none": lambda f: False}[preset or "safe"]
        table = pd.DataFrame([{"Fix": pick_default(f), "Impact": f.impact, "Rule": f.rule, "Object": f.obj, "What it does": f.action}
                              for f in plan])
        edited = st.data_editor(table, hide_index=True, width="stretch", key=f"hc_fix_table_{preset}_{col_action}",
                                disabled=["Impact", "Rule", "Object", "What it does"],
                                column_config={"Fix": st.column_config.CheckboxColumn(width="small"),
                                               "What it does": st.column_config.TextColumn(width="large")})
        st.caption("**Safe** doesn't change any numbers. **Review** rewrites DAX to the same intent (check it). "
                   "**Changes results** can change totals or what people see, so check with the report owner.")
        chosen = [f for f, keep in zip(plan, edited["Fix"]) if keep]
        if st.button(f"Preview {len(chosen)} fix{'es' if len(chosen) != 1 else ''}", icon=":material/preview:", type="primary",
                     disabled=not chosen and not fmt_all):
            out, log = fixes.apply(ss.hc_proj, chosen, format_all_dax=fmt_all, measures=mi.measures)
            ss.hc_fix_result = {"out": out, "log": log, "key": proj_key}

        res = ss.get("hc_fix_result")
        if res and res["key"] == proj_key:
            base, out, log = ss.hc_proj, res["out"], pd.DataFrame(res["log"])
            changed = sorted(p for p in out if out[p] != base.get(p))
            deleted = sorted(p for p in base if p not in out)
            # score after the fixes
            tm = {p.split("/definition/", 1)[-1]: t for p, t in out.items() if p.endswith(".tmdl")}
            after_mi = from_tmdl(tm, mi.name)
            if mi.report:
                rep = {"pages": mi.report["pages"], "visuals": mi.report["visuals"].copy()}
                done_vis = [o.split(" · ", 1)[1] for o, r, rule in zip(log["Object"], log["Result"], log["Rule"]) if rule == "Hidden slicer" and r == "Done"]
                if done_vis and "Hidden" in rep["visuals"]:
                    rep["visuals"].loc[rep["visuals"]["Visual ID"].astype(str).isin(done_vis), "Hidden"] = "No"
                after_mi.report = rep
            new_score, new_grade = health.score(health.run(after_mi))
            st.markdown("#### Preview")
            ui.stats([("Score", f"{score} → {new_score}", new_score > score, f"grade {grade} → {new_grade}"),
                      ("Fixes applied", int((log["Result"] == "Done").sum()), False),
                      ("Skipped", int((log["Result"] == "Skipped").sum()), (log["Result"] == "Skipped").any()),
                      ("Files changed", len(changed), False), ("Files deleted", len(deleted), False)])
            st.dataframe(ui.tint_status(log, "Result", bad=("Skipped",), good=("Done",)), hide_index=True, width="stretch",
                         column_config={"Note": st.column_config.TextColumn(width="large")})
            st.markdown("**What changes in each file**")
            for p in changed:
                diff = compare.unified(base.get(p, ""), out[p])
                plus = sum(1 for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
                minus = sum(1 for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---"))
                with st.expander(f"{p.split('/')[-1]}  ·  +{plus} −{minus}", icon=":material/difference:"):
                    st.caption(p)
                    st.code(diff, language="diff")
            for p in deleted:
                with st.expander(f"{p.split('/')[-1]}  ·  deleted", icon=":material/delete:"):
                    st.caption(p)
            root = next((p[:-5] for p in out if p.endswith(".pbip") and "/" not in p), "project")
            a, b, _ = st.columns([1.4, 1.6, 2])
            a.download_button("Download fixed PBIP", pbip.to_zip(out, root), f"{root}_fixed.zip", "application/zip",
                              icon=":material/folder_zip:", type="primary", width="stretch")
            if b.button("Open in the TMDL · PBIR · PBIP editor", icon=":material/edit_note:", width="stretch"):
                ss.fix_base = base
                ss.fix_edits = {p: out[p] for p in changed}
                ss.fix_deleted = deleted
                ss.fix_sig = "fix:" + proj_key + ":" + hashlib.md5(json_dump(ss.fix_edits).encode()).hexdigest()[:8]
                ss.pv_src = "fixed"
                st.switch_page("app_pages/project_view.py")

buf = io.BytesIO()
with pd.ExcelWriter(buf, engine="openpyxl") as w:
    findings.to_excel(w, index=False, sheet_name="Findings")
    pd.DataFrame([{"Model": mi.name, "Score": score, "Grade": grade, **sev.to_dict()}]).to_excel(w, index=False, sheet_name="Summary")
d1, d2, _ = st.columns([1, 1, 3])
d1.download_button("Download Excel", buf.getvalue(), f"{mi.name}_health_check.xlsx", icon=":material/download:", type="primary",
                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch")
d2.download_button("Download CSV", findings.to_csv(index=False), f"{mi.name}_health_check.csv", "text/csv",
                   icon=":material/download:", width="stretch")
