import hashlib
import io

import json

import pandas as pd
import streamlit as st

from src import compare, fixes, health, pbip, ui
from src.model_info import from_tmdl
from src.model_source import pick_model
from src.shared_files import MAIN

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

passed = findings.attrs["passed"]
counts = mi.counts()
size = f"{mi.size_bytes / 1024**2:,.1f} MiB" if mi.size_bytes is not None else "Unavailable"
critical, warnings, low = (int(sev.get(k, 0)) for k in ("High", "Medium", "Low"))
notes = list(mi.notes) + findings.attrs["notes"]
recommendations = [
    {"Rule": rule, "Findings": len(group), "Action": group["How to fix"].iloc[0]}
    for rule, group in findings.groupby("Rule", sort=False)
]

with st.container(border=True):
    title, value = st.columns([3, 1])
    title.subheader("Model health")
    title.text(mi.name)
    value.metric(f"Grade {grade}", f"{score} / 100")
    st.progress(score)
    ui.stats([("Tables", counts["tables"], False), ("Measures", counts["measures"], False),
              ("Relationships", counts["relationships"], False), ("PBIX size", size, False)])
    status, actions = st.columns([2, 3], gap="medium")
    with status:
        st.markdown("#### Check results")
        for label, number in [("🔴 Critical issues", critical), ("🟠 Warnings", warnings),
                              ("🔵 Low priority", low), ("🟢 Passed checks", len(passed))]:
            label_col, number_col = st.columns([4, 1])
            label_col.write(label)
            number_col.markdown(f"**{number}**")
        if passed:
            with st.expander("Passed rules"):
                st.markdown("\n".join(f"- {rule}" for rule in passed))
        st.caption("Issues count individual findings. Each rule with no findings counts as one pass.")
    with actions:
        st.markdown("#### Recommendations")
        for rec in recommendations[:4]:
            st.markdown(f"**{rec['Rule']} · {rec['Findings']}**  \n{rec['Action']}")
        if len(recommendations) > 4:
            st.caption(f"{len(recommendations) - 4} more rules in the details below.")
        if not recommendations:
            st.write("No fixes recommended.")

summary = {"Model": mi.name, "Score": score, "Grade": grade, "Tables": counts["tables"],
           "Measures": counts["measures"], "Relationships": counts["relationships"], "PBIX size": size,
           "Critical issues": critical, "Warnings": warnings, "Low priority": low, "Passed checks": len(passed)}
buf = io.BytesIO()
with pd.ExcelWriter(buf, engine="openpyxl") as w:
    pd.DataFrame([summary]).to_excel(w, index=False, sheet_name="Summary")
    pd.DataFrame(recommendations, columns=["Rule", "Findings", "Action"]).to_excel(w, index=False, sheet_name="Recommendations")
    findings.to_excel(w, index=False, sheet_name="Findings")
    pd.DataFrame({"Passed rule": passed}).to_excel(w, index=False, sheet_name="Passed checks")
    if notes:
        pd.DataFrame({"Notes": notes}).to_excel(w, index=False, sheet_name="Notes")

d1, d2, d3 = st.columns(3)
show_details = d1.toggle("View Details", value=True, key="hc_details")
d2.download_button("Export Report", buf.getvalue(), f"{mi.name}_health_check.xlsx",
                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                   icon=":material/download:", type="primary", width="stretch")
d3.download_button("Download CSV", findings.to_csv(index=False), f"{mi.name}_health_check.csv", "text/csv",
                   icon=":material/download:", width="stretch")
for n in notes:
    st.caption(f"ℹ {n}")
if not show_details:
    st.stop()
if findings.empty:
    st.success("No issues found in the checks performed.", icon=":material/verified:")
    st.stop()
ui.bars(findings["Category"].value_counts(), "Findings by category")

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
    view = view[view.astype(str).apply(lambda s: s.str.contains(q, case=False, na=False, regex=False)).any(axis=1)]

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
    pbix = ss[MAIN][0][1] if ss.get("hc_src", "upload") == "upload" and ss.get(MAIN) else None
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
