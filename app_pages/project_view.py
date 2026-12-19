import hashlib
import json
import posixpath

import streamlit as st

from src import pbip, ui
from src.code_editor import code_editor
from src.model_source import _demo, _load_pbix
from src.shared_files import shared_upload

ui.setup("Project files", ":material/folder_code:")
ui.hero("Project files", "See a report as TMDL, PBIR and PBIP. Fold any block, edit or paste files, check them, and download the project.",
        icon="doc")

ss = st.session_state
ss.setdefault("pv_edits", {})
ss.setdefault("pv_custom", {})
ss.setdefault("pv_reset", 0)
ss.setdefault("pv_deleted", [])

# ------------------------------------------------------------------ source
live = ss.get("live_model")
has_fix = bool(ss.get("fix_base"))
opts = (["fixed"] if has_fix else []) + ["upload", "demo", "paste"] + (["live"] if live else [])
names = {"upload": ":material/upload_file: Upload PBIX", "demo": ":material/science: Demo model",
         "paste": ":material/content_paste: Paste or upload files", "live": f":material/cloud: Live: {live.name}" if live else "",
         "fixed": ":material/build: Health check fixes"}
src = st.segmented_control("Source", opts, format_func=names.get, default="upload", key="pv_src")

base, sig = None, None
if src == "fixed" and has_fix:
    sig = ss.fix_sig
    ss.pv_base = ss.fix_base
    if ss.get("pv_sig") != sig:  # start from the fixes as edits, so every change can be reviewed or undone
        ss.pv_sig, ss.pv_edits, ss.pv_deleted = sig, dict(ss.fix_edits), list(ss.fix_deleted)
        ss.pv_reset += 1
    st.info("These are the files from the Health check with your fixes applied as edits. Review them in **Changes**, "
            "keep editing, or download the project.", icon=":material/build:")
elif src == "upload":
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    with c1:
        up = shared_upload(label_visibility="collapsed")
    auto = c2.toggle("Auto date tables", key="pv_auto", help="Include Power BI's hidden LocalDateTable tables in the TMDL.")
    if up is not None:
        data = up.getvalue()
        sig = hashlib.md5(data).hexdigest()[:10] + ("a" if auto else "")
        if ss.get("pv_sig") != sig:
            with st.spinner(f"Converting {up.name} to PBIP…"):
                try:
                    mi = _load_pbix(data, up.name.removesuffix(".pbix"))
                    ss.pv_base = pbip.build_project(mi, pbix=data, include_auto_dates=auto)
                except Exception as e:
                    st.error(f"Couldn't convert this PBIX: {e}", icon=":material/error:")
                    st.stop()
    else:
        st.caption("Upload a PBIX file, try the demo, paste your own TMDL/JSON, or load a live model from Workspaces.")
elif src == "demo":
    sig = "demo"
    if ss.get("pv_sig") != sig:
        ss.pv_base = pbip.build_project(_demo())
elif src == "live" and live:
    sig = "live:" + hashlib.md5(live.name.encode()).hexdigest()[:8] + str(id(live))
    if ss.get("pv_sig") != sig:
        ss.pv_base = pbip.build_project(live)
elif src == "paste":
    with st.expander("Add files", icon=":material/add:", expanded=not ss.pv_custom):
        p1, p2 = st.columns([3, 2], gap="large")
        with p1:
            pasted = st.text_area("Paste TMDL or JSON", height=180, key="pv_paste_text",
                                  placeholder="table Sales\n\tmeasure 'Total Sales' = SUM(Sales[Amount])\n…  or a visual.json / page.json")
            guess = "pasted.json" if pasted.strip().startswith(("{", "[")) else "pasted.tmdl"
            fname = st.text_input("File name", value=guess, key="pv_paste_name",
                                  help="End with .tmdl for TMDL or .json for PBIR/PBIP files. Use folders like definition/tables/Sales.tmdl.")
            if st.button("Add pasted file", icon=":material/add:", disabled=not pasted.strip()):
                ss.pv_custom[fname.strip() or guess] = pasted
                ss.pv_edits.pop(fname.strip() or guess, None)
                ss.pv_reset += 1
                st.rerun()
        with p2:
            files = st.file_uploader("Or upload files, or a zipped PBIP folder", type=["tmdl", "json", "pbir", "pbism", "pbip", "platform", "bim", "zip"],
                                     accept_multiple_files=True, key="pv_upload_files")
            if files and st.button("Add uploaded files", icon=":material/upload:"):
                for f in files:
                    raw = f.getvalue()
                    if f.name.endswith(".zip"):
                        ss.pv_custom.update(pbip.project_from_zip(raw))
                    else:
                        ss.pv_custom[f.name] = raw.decode("utf-8-sig", errors="replace")
                ss.pv_reset += 1
                st.rerun()
            if ss.pv_custom and st.button("Clear all pasted files", icon=":material/delete:"):
                ss.pv_custom, ss.pv_edits = {}, {}
                st.rerun()
    sig = "paste:" + hashlib.md5(json.dumps(sorted(ss.pv_custom), ensure_ascii=False).encode()).hexdigest()[:8]
    ss.pv_base = dict(ss.pv_custom)
    if not ss.pv_custom:
        st.stop()

if sig is None:
    st.stop()
if ss.get("pv_sig") != sig:  # new source: forget old edits
    ss.pv_sig, ss.pv_edits, ss.pv_deleted = sig, {}, []
base = ss.pv_base
files = {p: t for p, t in {**base, **ss.pv_edits}.items() if p not in ss.pv_deleted}


# ------------------------------------------------------------------ helpers
def is_model(p):
    return ".SemanticModel/" in p or p.endswith((".tmdl", ".bim", ".pbism")) or "/definition/tables/" in p


def is_report(p):
    return ".Report/" in p or p.endswith(("visual.json", "page.json", "pages.json", "report.json", ".pbir")) or (p.endswith(".json") and not is_model(p))


def lang_of(p):
    return "tmdl" if p.endswith(".tmdl") else "json"


def page_names():
    out = {}
    for p, t in files.items():
        if p.endswith("/page.json"):
            try:
                out[p.rsplit("/", 1)[0]] = json.loads(t).get("displayName", "")
            except Exception:
                pass
    return out


PAGES = page_names()


def label(p: str) -> str:
    parts = p.split("/")
    depth = len(parts) - 1
    name = parts[-1]
    pad = " " * depth
    edited = " ✱" if p in ss.pv_edits else ""
    if name == "visual.json":
        folder = p.rsplit("/", 1)[0]
        page = PAGES.get(folder.rsplit("/visuals/", 1)[0], "")
        try:
            vt = json.loads(files[p]).get("visual", {}).get("visualType") or "group"
        except Exception:
            vt = "visual"
        return f"{pad}:material/insert_chart: {vt} · {parts[-2][:8]}{edited}" + (f" ({page})" if page and depth < 2 else "")
    if name == "page.json":
        return f"{pad}:material/description: {PAGES.get(p.rsplit('/', 1)[0], 'page')} · page.json{edited}"
    icon = ":material/table: " if "/tables/" in p else ":material/data_object: " if name.endswith((".json", ".pbir", ".pbism", ".pbip", ".platform")) else ":material/code: "
    folder = parts[-2] if depth >= 1 else ""
    hint = f":gray[{folder}/]" if folder and not folder.endswith((".SemanticModel", ".Report")) and folder != "definition" else ""
    return f"{pad}{icon}{hint}{name}{edited}"


def tree_order(paths):
    return sorted(paths, key=lambda p: [x.lower() for x in p.split("/")])


def file_panel(scope: str, paths: list[str], height=560):
    if not paths:
        st.info(f"No {scope} files in this source.", icon=":material/info:")
        return
    left, right = st.columns([1.15, 3], gap="medium")
    with left:
        q = st.text_input("Find file", key=f"pv_q_{scope}", placeholder="Filter files", label_visibility="collapsed", icon=":material/search:")
        shown = [p for p in paths if q.lower() in p.lower() or q.lower() in label(p).lower()] if q else paths
        if not shown:
            st.caption("No matching files.")
            return
        with st.container(height=height + 40, border=True):
            prefer = {"tmdl": "/tables/", "pbir": "/page.json", "pbip": ".pbip"}[scope]
            start = next((i for i, p in enumerate(shown) if prefer in p), 0)
            if ss.get(f"pv_pick_{scope}") not in shown:
                ss.pop(f"pv_pick_{scope}", None)
            pick = st.radio("Files", shown, index=start, format_func=label, key=f"pv_pick_{scope}", label_visibility="collapsed")
    with right:
        text = files[pick]
        st.markdown(f"<div class='ux-muted' style='margin-bottom:6px'><b style='color:#1E2024'>{ui.esc(posixpath.basename(pick))}</b> · "
                    f"{ui.esc(posixpath.dirname(pick) or '/')} · {len(text.splitlines())} lines"
                    f"{' · <span style=\"color:#A8121A;font-weight:700\">edited</span>' if pick in ss.pv_edits else ''}</div>", unsafe_allow_html=True)
        ver = f"{ss.pv_sig}:{ss.pv_reset}:{hashlib.md5(base.get(pick, '').encode()).hexdigest()[:6]}"
        new = code_editor(text, lang_of(pick), key="pv_ed_" + hashlib.md5((scope + pick).encode()).hexdigest()[:12], height=height, version=ver)
        if new != text:
            if new == base.get(pick):
                ss.pv_edits.pop(pick, None)
            else:
                ss.pv_edits[pick] = new
            st.rerun()
        checks = pbip.check_file(pick, files[pick])
        bad = [c for c in checks if c[0] != "ok"]
        b1, b2, b3 = st.columns([1.2, 1.2, 3])
        b1.download_button("Download file", files[pick], posixpath.basename(pick), icon=":material/download:", width="stretch",
                           key=f"pv_dl_{scope}")
        if b2.button("Undo my edits", icon=":material/undo:", disabled=pick not in ss.pv_edits, width="stretch", key=f"pv_undo_{scope}"):
            ss.pv_edits.pop(pick, None)
            ss.pv_reset += 1
            st.rerun()
        with b3:
            if bad:
                for lvl, msg in bad[:4]:
                    (st.error if lvl == "error" else st.warning)(msg, icon=":material/error:" if lvl == "error" else ":material/warning:")
            else:
                st.success(checks[0][1] if checks else "Looks fine.", icon=":material/check_circle:")


# ------------------------------------------------------------------ overview
model_paths = tree_order([p for p in files if is_model(p)])
report_paths = tree_order([p for p in files if is_report(p) and not is_model(p) and "/StaticResources/" not in p])
static_paths = tree_order([p for p in files if "/StaticResources/" in p])
visuals = [p for p in files if p.endswith("visual.json")]
ui.stats([("Files", len(files), False), ("TMDL files", sum(p.endswith(".tmdl") for p in files), True),
          ("Report pages", len(PAGES), False), ("Visuals", len(visuals), False), ("Changed", len(ss.pv_edits) + len(ss.pv_deleted), bool(ss.pv_edits or ss.pv_deleted))])

n_changes = len(ss.pv_edits) + len(ss.pv_deleted)
tab_tmdl, tab_pbir, tab_pbip, tab_changes = st.tabs([":material/table: TMDL · semantic model", ":material/insert_chart: PBIR · report",
                                                     ":material/folder: PBIP · whole project", f":material/difference: Changes · {n_changes}"])

with tab_tmdl:
    st.caption("TMDL describes the semantic model: tables, columns, measures, relationships and roles. Indentation (tabs) shows what belongs to what. "
               "Use **Outline** to fold blocks and **Edit** to change them, then **Save**.")
    file_panel("tmdl", model_paths)
    summ = pbip.summarize_tmdl({p: files[p] for p in model_paths})
    if summ:
        mi_e, problems = summ
        c = mi_e.counts()
        with st.expander("Model check (reads all TMDL files back)", icon=":material/fact_check:", expanded=bool(problems)):
            ui.stats([("Tables", c["tables"], False), ("Columns", c["columns"], False), ("Measures", c["measures"], False),
                      ("Relationships", c["relationships"], False), ("Problems", len(problems), bool(problems))])
            for p in problems:
                st.warning(p, icon=":material/warning:")
            if not problems:
                st.success("Every relationship points at a real column and no measure is defined twice.", icon=":material/check_circle:")

with tab_pbir:
    st.caption("PBIR stores the report as JSON: one file per page and per visual. Fold objects with the arrows, or edit and **Save**.")
    file_panel("pbir", report_paths + static_paths)
    if report_paths:
        with st.expander("Check all report files against Microsoft's schemas", icon=":material/fact_check:"):
            if st.button("Run check", icon=":material/play_arrow:", key="pv_check_pbir"):
                rows = []
                for p in report_paths:
                    for lvl, msg in pbip.check_file(p, files[p]):
                        if lvl != "ok":
                            rows.append({"File": p, "Level": lvl, "Message": msg})
                if rows:
                    st.dataframe(rows, hide_index=True, width="stretch")
                else:
                    st.success(f"All {len(report_paths)} report files are valid JSON and match the schemas that are bundled.", icon=":material/check_circle:")

with tab_pbip:
    st.caption("The whole Power BI Project: the .pbip file, the Report folder (PBIR) and the SemanticModel folder (TMDL). "
               "Your edits are included in the download.")
    file_panel("pbip", tree_order(list(files)), height=520)
    root = next((p[:-5] for p in files if p.endswith(".pbip") and "/" not in p), "project")
    d1, d2, _ = st.columns([1.3, 1.3, 2.5])
    d1.download_button("Download PBIP (.zip)", pbip.to_zip(files, root), f"{root}.zip", "application/zip", icon=":material/folder_zip:",
                       type="primary", width="stretch")
    d2.download_button("Only my edited files", pbip.to_zip(ss.pv_edits), "edited_files.zip", "application/zip", icon=":material/download:",
                       width="stretch", disabled=not ss.pv_edits)
    st.caption("Open the .pbip in Power BI Desktop (with the PBIP and TMDL preview features turned on). "
               "Converted reports should be checked visually: some visual formatting from older PBIX files may not carry over exactly.")

with tab_changes:
    from src.compare import unified
    if not n_changes:
        st.info("No changes yet. Edit a file and click **Save**, or apply fixes from the Health check.", icon=":material/info:")
    else:
        rows = []
        for p in sorted(ss.pv_edits):
            d = unified(base.get(p, ""), ss.pv_edits[p])
            plus = sum(1 for ln in d.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
            minus = sum(1 for ln in d.splitlines() if ln.startswith("-") and not ln.startswith("---"))
            rows.append((p, "Added" if p not in base else "Edited", plus, minus, d))
        rows += [(p, "Deleted", 0, len(base.get(p, "").splitlines()), "") for p in sorted(ss.pv_deleted)]
        ui.stats([("Files edited", sum(r[1] == "Edited" for r in rows), True), ("Files added", sum(r[1] == "Added" for r in rows), False),
                  ("Files deleted", sum(r[1] == "Deleted" for r in rows), False),
                  ("Lines added", sum(r[2] for r in rows), False), ("Lines removed", sum(r[3] for r in rows), False)])
        c1, c2, _ = st.columns([1.2, 1.4, 3])
        if c1.button("Undo all changes", icon=":material/undo:", width="stretch", key="pv_undo_all"):
            ss.pv_edits, ss.pv_deleted = {}, []
            ss.pv_reset += 1
            st.rerun()
        changed_files = {**{p: ss.pv_edits[p] for p in ss.pv_edits}}
        c2.download_button("Download changed files", pbip.to_zip(changed_files), "changed_files.zip", "application/zip",
                           icon=":material/download:", width="stretch", disabled=not changed_files)
        for i, (p, kind, plus, minus, d) in enumerate(rows):
            icon = {"Edited": ":material/edit:", "Added": ":material/add_circle:", "Deleted": ":material/delete:"}[kind]
            with st.expander(f"{p.split('/')[-1]}  ·  {kind.lower()}  ·  +{plus} −{minus}", icon=icon):
                st.caption(p)
                if kind == "Deleted":
                    st.caption("This file will not be in the downloaded project.")
                else:
                    st.code(d or "(no line changes)", language="diff")
                if st.button("Undo this file", icon=":material/undo:", key=f"pv_undo_f_{i}"):
                    ss.pv_edits.pop(p, None)
                    if p in ss.pv_deleted:
                        ss.pv_deleted.remove(p)
                    ss.pv_reset += 1
                    st.rerun()
