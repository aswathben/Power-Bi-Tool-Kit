"""Build a PBIP project (TMDL semantic model + PBIR report) from a ModelInfo and, when
available, the PBIX file's report layout. Also validates edited files.

The result is a {relative path: text} dict, so it can be shown, edited and zipped.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile

from src.migrator.pbir import BASE, REPORT, RESOURCES, THEME
from src.model_info import ModelInfo

TMDL_TYPES = {"string": "string", "int64": "int64", "double": "double", "float64": "double", "decimal": "decimal",
              "datetime": "dateTime", "datetime64[ns]": "dateTime", "datetime64": "dateTime", "date": "dateTime",
              "boolean": "boolean", "bool": "boolean", "binary": "binary", "object": "string", "calculated": "string"}


def _id(*parts) -> str:
    return hashlib.sha256("/".join(map(str, parts)).encode()).hexdigest()[:20]


def _guid(*parts) -> str:
    h = hashlib.md5("/".join(map(str, parts)).encode()).hexdigest()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


def tmdl_name(n: str) -> str:
    return n if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n or "") else "'" + str(n).replace("'", "''") + "'"


def _type(t: str) -> str:
    t = str(t or "").lower()
    for k, v in TMDL_TYPES.items():
        if t == k:
            return v
    if "date" in t:
        return "dateTime"
    if "int" in t:
        return "int64"
    if "float" in t or "double" in t:
        return "double"
    return "string"


def _block(text: str, tabs: int) -> list[str]:
    return [("\t" * tabs + ln) if ln.strip() else "" for ln in str(text).replace("\r\n", "\n").split("\n")]


def _expr_lines(head: str, expr: str, tabs: int) -> list[str]:
    expr = (expr or "").strip()
    if "\n" in expr:
        return [f"{head} ="] + _block(expr, tabs + 2)
    return [f"{head} = {expr}"]


def _safe(name: str, used: set) -> str:
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")[:80] or "item"
    out, i = base, 2
    while out.lower() in used:
        out, i = f"{base} {i}", i + 1
    used.add(out.lower())
    return out


# ================================================================ TMDL
def model_to_tmdl(mi: ModelInfo, include_auto_dates: bool = False) -> dict[str, str]:
    files = {"definition/database.tmdl": "database\n\tcompatibilityLevel: 1600\n"}
    tables = [t for t in mi.tables if include_auto_dates or not mi.is_auto_date(t)]
    model = ["model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3", "\tsourceQueryCulture: en-US",
             "\tdataAccessOptions", "\t\tlegacyRedirects", "\t\treturnErrorValuesAsNull", ""]
    model += [f"ref table {tmdl_name(t)}" for t in tables]
    roles = sorted({r["role"] for r in mi.rls})
    if roles:
        model += [""] + [f"ref role {tmdl_name(r)}" for r in roles]
    files["definition/model.tmdl"] = "\n".join(model) + "\n"

    if mi.expressions:
        out = []
        for e in mi.expressions:
            if e.get("description"):
                out += [f"/// {ln}" for ln in e["description"].splitlines()]
            out += _expr_lines(f"expression {tmdl_name(e['name'])}", e.get("expression") or '""', 0)
            out += [f"\tlineageTag: {_guid('expr', e['name'])}", ""]
        files["definition/expressions.tmdl"] = "\n".join(out) + "\n"

    rels = [r for r in mi.relationships if r["from_table"] in tables and r["to_table"] in tables]
    if rels:
        out = []
        for r in rels:
            out.append(f"relationship {_guid('rel', r['from_table'], r['from_column'], r['to_table'], r['to_column'])}")
            fc, tc = r["cardinality"].split(":") if ":" in str(r["cardinality"]) else ("M", "1")
            if fc == "1":
                out.append("\tfromCardinality: one")
            if tc == "M":
                out.append("\ttoCardinality: many")
            if str(r["cross_filter"]).lower() == "both":
                out.append("\tcrossFilteringBehavior: bothDirections")
            if not r["active"]:
                out.append("\tisActive: false")
            if r.get("rely_ri"):
                out.append("\trelyOnReferentialIntegrity")
            out += [f"\tfromColumn: {tmdl_name(r['from_table'])}.{tmdl_name(r['from_column'])}",
                    f"\ttoColumn: {tmdl_name(r['to_table'])}.{tmdl_name(r['to_column'])}", ""]
        files["definition/relationships.tmdl"] = "\n".join(out) + "\n"

    used = set()
    for t in tables:
        info = mi.tables[t]
        out = [f"table {tmdl_name(t)}"]
        if info.get("hidden"):
            out.append("\tisHidden")
        out += [f"\tlineageTag: {_guid('table', t)}", ""]
        for m in [m for m in mi.measures if m["table"] == t]:
            if m.get("description"):
                out += [f"\t/// {ln}" for ln in m["description"].splitlines()]
            out += _expr_lines(f"\tmeasure {tmdl_name(m['name'])}", m.get("expression") or "BLANK()", 1)
            if m.get("format"):
                out.append(f"\t\tformatString: {m['format']}")
            if m.get("folder"):
                out.append(f"\t\tdisplayFolder: {m['folder']}")
            if m.get("hidden"):
                out.append("\t\tisHidden")
            out += [f"\t\tlineageTag: {_guid('measure', t, m['name'])}", ""]
        for c in info["columns"]:
            head = f"\tcolumn {tmdl_name(c['name'])}"
            out += _expr_lines(head, c["expression"], 1) if c.get("expression") else [head]
            if c.get("type") and c.get("type") != "calculated":
                out.append(f"\t\tdataType: {_type(c['type'])}")
            if c.get("hidden"):
                out.append("\t\tisHidden")
            if c.get("format"):
                out.append(f"\t\tformatString: {c['format']}")
            if c.get("is_key"):
                out.append("\t\tisKey")
            out.append(f"\t\tlineageTag: {_guid('column', t, c['name'])}")
            out.append("\t\tsummarizeBy: none")
            if not c.get("expression") and not info.get("expression"):
                out.append(f"\t\tsourceColumn: {c['name']}")
            out += ["", "\t\tannotation SummarizationSetBy = Automatic", ""]
        if info.get("expression"):
            out += [f"\tpartition {tmdl_name(t)} = calculated", "\t\tmode: import", "\t\tsource ="] + _block(info["expression"], 4) + [""]
        elif t in mi.partitions:
            out += [f"\tpartition {tmdl_name(t)} = m", "\t\tmode: import", "\t\tsource ="] + _block(mi.partitions[t], 4) + [""]
        elif info["columns"]:
            out += [f"\tpartition {tmdl_name(t)} = m", "\t\tmode: import", "\t\tsource =",
                    "\t\t\t\t// The data source isn't available here; replace this with the real Power Query.",
                    "\t\t\t\t#table({}, {})", ""]
        files[f"definition/tables/{_safe(t, used)}.tmdl"] = "\n".join(out).rstrip() + "\n"

    used = set()
    for role in roles:
        out = [f"role {tmdl_name(role)}", "\tmodelPermission: read", ""]
        for r in [r for r in mi.rls if r["role"] == role]:
            out += _expr_lines(f"\ttablePermission {tmdl_name(r['table'])}", r["filter"], 1) + [""]
        files[f"definition/roles/{_safe(role, used)}.tmdl"] = "\n".join(out).rstrip() + "\n"
    return files


# ================================================================ PBIR
def _dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def _resolve_sources(node, aliases: dict):
    """Turn {"SourceRef": {"Source": "s"}} into {"SourceRef": {"Entity": "Sales"}} (PBIR uses entities)."""
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            if k == "SourceRef" and isinstance(v, dict) and "Source" in v and v["Source"] in aliases:
                out[k] = {"Entity": aliases[v["Source"]]}
            else:
                out[k] = _resolve_sources(v, aliases)
        return out
    if isinstance(node, list):
        return [_resolve_sources(x, aliases) for x in node]
    return node


def _jload(s, default):
    try:
        return json.loads(s) if isinstance(s, str) else (s if s is not None else default)
    except Exception:
        return default


def _filters(raw, aliases_default=None) -> list:
    out = []
    for i, f in enumerate(_jload(raw, []) or []):
        if not isinstance(f, dict):
            continue
        aliases = {fr.get("Name"): fr.get("Entity") for fr in (f.get("filter", {}) or {}).get("From", []) if isinstance(fr, dict)}
        item = {"name": f.get("name") or _id("filter", i)}
        if f.get("expression"):
            item["field"] = _resolve_sources(f["expression"], aliases)
        if f.get("type"):
            item["type"] = f["type"]
        if f.get("filter"):
            item["filter"] = f["filter"]
        if f.get("howCreated") is not None:
            item["howCreated"] = {0: "Auto", 1: "User", 2: "Drill", 3: "Include", 4: "Exclude", 5: "Drillthrough"}.get(f["howCreated"], f["howCreated"]) \
                if isinstance(f["howCreated"], int) else f["howCreated"]
        if f.get("isHiddenInViewMode"):
            item["isHiddenInViewMode"] = True
        out.append(item)
    return out


def report_from_layout(layout: dict) -> dict[str, str]:
    files, order = {}, []
    report_cfg = _jload(layout.get("config"), {})
    for n, sec in enumerate(layout.get("sections", [])):
        pid = sec.get("name") or _id("page", n)
        order.append(pid)
        page = {"$schema": REPORT + "page/2.0.0/schema.json", "name": pid, "displayName": sec.get("displayName", f"Page {n + 1}"),
                "displayOption": {0: "FitToPage", 1: "FitToWidth", 2: "ActualSize"}.get(sec.get("displayOption", 1), "FitToWidth"),
                "height": sec.get("height", 720), "width": sec.get("width", 1280)}
        pf = _filters(sec.get("filters"))
        if pf:
            page["filterConfig"] = {"filters": pf}
        scfg = _jload(sec.get("config"), {})
        if scfg.get("visibility") == 1:
            page["visibility"] = "HiddenInViewMode"
        files[f"definition/pages/{pid}/page.json"] = _dump(page)
        for i, vc in enumerate(sec.get("visualContainers", [])):
            cfg = _jload(vc.get("config"), {})
            name = cfg.get("name") or _id(pid, i)
            pos = (cfg.get("layouts") or [{}])[0].get("position", {})
            out = {"$schema": REPORT + "visualContainer/2.0.0/schema.json", "name": name,
                   "position": {"x": pos.get("x", vc.get("x", 0)), "y": pos.get("y", vc.get("y", 0)),
                                "z": pos.get("z", vc.get("z", i * 1000)), "height": pos.get("height", vc.get("height", 100)),
                                "width": pos.get("width", vc.get("width", 100)), "tabOrder": pos.get("tabOrder", i * 1000)}}
            if cfg.get("parentGroupName"):
                out["parentGroupName"] = cfg["parentGroupName"]
            if "singleVisualGroup" in cfg:
                g = cfg["singleVisualGroup"]
                out["visualGroup"] = {"displayName": g.get("displayName", "Group"),
                                      "groupMode": {0: "ScaleMode", 1: "ScrollMode"}.get(g.get("groupMode", 0), "ScaleMode")}
                if g.get("isHidden"):
                    out["isHidden"] = True
            else:
                sv = cfg.get("singleVisual", {})
                pq = sv.get("prototypeQuery", {}) or {}
                aliases = {f.get("Name"): f.get("Entity") for f in pq.get("From", [])}
                selects = {s.get("Name"): s for s in pq.get("Select", [])}
                state = {}
                for role, projs in (sv.get("projections") or {}).items():
                    state[role] = {"projections": []}
                    for pr in projs:
                        ref = pr.get("queryRef", "")
                        sel = selects.get(ref, {})
                        expr = {k: v for k, v in sel.items() if k not in ("Name", "NativeReferenceName")}
                        item = {"field": _resolve_sources(expr, aliases), "queryRef": ref,
                                "nativeQueryRef": sel.get("NativeReferenceName", ref.split(".")[-1])}
                        if pr.get("active"):
                            item["active"] = True
                        state[role]["projections"].append(item)
                visual = {"visualType": sv.get("visualType", "unknown")}
                if state:
                    visual["query"] = {"queryState": state}
                    if pq.get("OrderBy"):
                        visual["query"]["sortDefinition"] = {"sort": [
                            {"field": _resolve_sources(o.get("Expression", {}), aliases),
                             "direction": "Descending" if o.get("Direction") == 2 else "Ascending"} for o in pq["OrderBy"]]}
                if sv.get("objects"):
                    visual["objects"] = _resolve_sources(sv["objects"], aliases)
                if sv.get("vcObjects"):
                    visual["visualContainerObjects"] = _resolve_sources(sv["vcObjects"], aliases)
                visual["drillFilterOtherVisuals"] = sv.get("drillFilterOtherVisuals", True)
                out["visual"] = visual
                if (sv.get("display") or {}).get("mode") == "hidden":
                    out["isHidden"] = True
            vf = _filters(vc.get("filters"))
            if vf:
                out["filterConfig"] = {"filters": vf}
            files[f"definition/pages/{pid}/visuals/{name}/visual.json"] = _dump(out)
    if order:
        files["definition/pages/pages.json"] = _dump({"$schema": REPORT + "pagesMetadata/1.0.0/schema.json",
                                                      "pageOrder": order, "activePageName": order[0]})
    files["definition/version.json"] = _dump({"$schema": REPORT + "versionMetadata/1.0.0/schema.json", "version": "2.0.0"})
    report = _report_json()
    rf = _filters(layout.get("filters"))
    if rf:
        report["filterConfig"] = {"filters": rf}
    files["definition/report.json"] = _dump(report)
    files.update(_theme_files())
    return files


def _report_json() -> dict:
    return {"$schema": REPORT + "report/1.3.0/schema.json",
            "themeCollection": {"baseTheme": {"name": THEME, "reportVersionAtImport": "5.61", "type": "SharedResources"}},
            "layoutOptimization": "None",
            "resourcePackages": [{"name": "SharedResources", "type": "SharedResources",
                                  "items": [{"name": THEME, "path": f"BaseThemes/{THEME}.json", "type": "BaseTheme"}]}],
            "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True,
                         "allowChangeFilterTypes": True, "useEnhancedTooltips": True}}


def _theme_files() -> dict[str, str]:
    return {f"StaticResources/SharedResources/BaseThemes/{THEME}.json": (RESOURCES / f"{THEME}.json").read_text(encoding="utf-8")}


def report_from_summary(report: dict) -> dict[str, str]:
    """Fallback PBIR from the summarised visuals table (demo / live report without layout)."""
    vis = report["visuals"]
    layout = {"sections": []}
    for n, p in enumerate(report["pages"]):
        pv = vis[vis["Page Name"] == p] if not vis.empty else vis
        containers = []
        for i, (vid, grp) in enumerate(pv.groupby("Visual ID", sort=False) if not pv.empty else []):
            selects, projs, froms = [], {"Values": []}, {}
            for q in grp["Field Query Name"].dropna():
                if "." not in str(q):
                    continue
                t, f = str(q).split(".", 1)
                alias = froms.setdefault(t, t[:1].lower() + str(len(froms)))
                selects.append({"Column": {"Expression": {"SourceRef": {"Source": alias}}, "Property": f}, "Name": q})
                projs["Values"].append({"queryRef": q})
            cfg = {"name": str(vid), "layouts": [{"position": {"x": 40 + (i % 3) * 400, "y": 40 + (i // 3) * 260, "z": i,
                                                               "width": 380, "height": 240}}],
                   "singleVisual": {"visualType": grp["Visual Type"].iloc[0], "projections": projs,
                                    "prototypeQuery": {"Version": 2, "From": [{"Name": a, "Entity": t, "Type": 0} for t, a in froms.items()],
                                                       "Select": selects}}}
            if grp.get("Hidden") is not None and (grp["Hidden"] == "Yes").any():
                cfg["singleVisual"]["display"] = {"mode": "hidden"}
            containers.append({"config": json.dumps(cfg)})
        layout["sections"].append({"name": _id("page", n, p), "displayName": p, "width": 1280, "height": 720,
                                   "displayOption": 1, "visualContainers": containers})
    return report_from_layout(layout)


def layout_from_pbix(data: bytes) -> tuple[dict | None, dict[str, str]]:
    """(legacy Layout JSON, already-PBIR files) from a PBIX. One of them is usually empty."""
    pbir, layout = {}, None
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for n in z.namelist():
            if n.startswith("Report/definition/") or n.startswith("Report/StaticResources/"):
                try:
                    pbir[n[len("Report/"):]] = z.read(n).decode("utf-8-sig")
                except UnicodeDecodeError:
                    pass
            if n == "Report/Layout":
                raw = z.read(n)
                for enc in ("utf-16-le", "utf-8-sig", "utf-8"):
                    try:
                        layout = json.loads(raw.decode(enc))
                        break
                    except Exception:
                        continue
    return layout, pbir


# ================================================================ PBIP
def layout_id_map(pbix: bytes) -> dict[str, str]:
    """PBIX visual container id -> PBIR visual folder name."""
    layout, _ = layout_from_pbix(pbix)
    out = {}
    for sec in (layout or {}).get("sections", []):
        for i, vc in enumerate(sec.get("visualContainers", [])):
            cfg = _jload(vc.get("config"), {})
            out[str(vc.get("id", f"visual_{i}"))] = cfg.get("name") or _id(sec.get("name"), i)
    return out


def build_project(mi: ModelInfo, pbix: bytes | None = None, include_auto_dates: bool = False,
                  prefer_tmdl: bool = False) -> dict[str, str]:
    name = _safe(mi.name or "Report", set())
    rep, sm = f"{name}.Report", f"{name}.SemanticModel"

    def platform(kind):
        return _dump({"$schema": BASE + "gitIntegration/platformProperties/2.0.0/schema.json",
                      "metadata": {"type": kind, "displayName": name},
                      "config": {"version": "2.0", "logicalId": _guid("item", kind, name)}})

    files = {f"{name}.pbip": _dump({"$schema": BASE + "pbip/pbipProperties/1.0.0/schema.json", "version": "1.0",
                                    "artifacts": [{"report": {"path": rep}}], "settings": {"enableAutoRecovery": True}}),
             ".gitignore": "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n"}
    # semantic model
    src = mi.source_files or {}
    if "model.bim" in src and not prefer_tmdl:
        model_files = {"model.bim": src["model.bim"]}
    elif any(p.endswith(".tmdl") for p in src):
        model_files = {p: t for p, t in src.items() if p.endswith(".tmdl")}
    else:
        model_files = model_to_tmdl(mi, include_auto_dates)
    files[f"{sm}/definition.pbism"] = _dump({"$schema": BASE + "item/semanticModel/definitionProperties/1.0.0/schema.json",
                                             "version": "4.2", "settings": {}})
    files[f"{sm}/.platform"] = platform("SemanticModel")
    files.update({f"{sm}/{p}": t for p, t in model_files.items()})
    # report
    report_files: dict[str, str] = {}
    if pbix:
        layout, pbir = layout_from_pbix(pbix)
        if pbir:
            report_files = pbir
        elif layout:
            report_files = report_from_layout(layout)
    if not report_files and mi.report:
        report_files = report_from_summary(mi.report)
    if report_files:
        files[f"{rep}/definition.pbir"] = _dump({"$schema": BASE + "item/report/definitionProperties/2.0.0/schema.json",
                                                 "version": "4.0", "datasetReference": {"byPath": {"path": f"../{sm}"}}})
        files[f"{rep}/.platform"] = platform("Report")
        files.update({f"{rep}/{p}": t for p, t in report_files.items()})
    else:
        files[f"{name}.pbip"] = _dump({"$schema": BASE + "pbip/pbipProperties/1.0.0/schema.json", "version": "1.0",
                                       "artifacts": [], "settings": {"enableAutoRecovery": True}})
    return files


def project_from_zip(data: bytes) -> dict[str, str]:
    """Load a zipped PBIP folder (text files only)."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        prefix = ""
        tops = {n.split("/")[0] for n in names}
        if len(tops) == 1 and not any(n.endswith(".pbip") and "/" not in n for n in names):
            prefix = next(iter(tops)) + "/"
        for n in names:
            if not n.startswith(prefix) or "/.pbi/" in n or n.endswith((".abf", ".png", ".jpg", ".gif")):
                continue
            try:
                out[n[len(prefix):]] = z.read(n).decode("utf-8-sig")
            except UnicodeDecodeError:
                continue
    return out


def to_zip(files: dict[str, str], root: str = "") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p, t in files.items():
            z.writestr(f"{root}/{p}" if root else p, t)
    return buf.getvalue()


# ================================================================ validation
def check_file(path: str, text: str) -> list[tuple[str, str]]:
    """[(level, message)] for one file. level: error | warning | ok."""
    out = []
    if path.endswith((".json", ".pbip", ".pbir", ".pbism", ".platform")):
        try:
            doc = json.loads(text)
        except json.JSONDecodeError as e:
            return [("error", f"Not valid JSON: {e.msg} at line {e.lineno}, column {e.colno}.")]
        uri = doc.get("$schema", "") if isinstance(doc, dict) else ""
        if uri:
            try:
                from jsonschema import Draft7Validator
                from src.migrator.validate import schema_registry
                reg = schema_registry()
                if uri in reg:
                    errs = list(Draft7Validator({"$ref": uri}, registry=reg).iter_errors(doc))[:5]
                    for err in errs:
                        out.append(("warning", f"Schema: {'/'.join(map(str, err.absolute_path)) or 'root'}: {err.message[:180]}"))
                    if not errs:
                        out.append(("ok", "Valid JSON and matches Microsoft's schema."))
                else:
                    out.append(("ok", "Valid JSON. (This schema version isn't bundled, so it wasn't checked.)"))
            except Exception as e:
                out.append(("ok", f"Valid JSON. Schema check skipped: {e}"))
        else:
            out.append(("ok", "Valid JSON."))
    elif path.endswith(".tmdl"):
        lines = text.split("\n")
        for i, ln in enumerate(lines, 1):
            stripped = ln.lstrip("\t")
            if stripped.startswith(" ") and stripped.strip() and not ln.strip().startswith("///"):
                lead = len(ln) - len(ln.lstrip())
                if "\t" not in ln[:lead] and lead % 4 != 0:
                    out.append(("warning", f"Line {i}: indentation uses {lead} spaces; TMDL expects tabs."))
                    break
        depth_balance = sum(ln.count("(") - ln.count(")") for ln in lines if not ln.strip().startswith(("//", "///")))
        if depth_balance:
            out.append(("warning", f"Brackets don't balance ({'+' if depth_balance > 0 else ''}{depth_balance} '(')."))
        if not any(re.match(r"^(table|model|database|relationship|role|expression|culture|perspective|ref|createOrReplace)\b", ln) for ln in lines):
            out.append(("warning", "No top-level TMDL object (table, model, relationship, role…) found."))
        if not [o for o in out if o[0] != "ok"]:
            out.append(("ok", "Indentation and brackets look fine."))
    else:
        out.append(("ok", "Text file."))
    return out


def summarize_tmdl(files: dict[str, str]):
    from src.model_info import from_tmdl
    tm = {p.split("/definition/", 1)[-1] if "/definition/" in p else p: t for p, t in files.items() if p.endswith(".tmdl")}
    if not tm:
        return None
    mi = from_tmdl(tm, "edited")
    problems = []
    cols = {(t, c["name"]) for t, i in mi.tables.items() for c in i["columns"]}
    for r in mi.relationships:
        for side in ("from", "to"):
            if (r[f"{side}_table"], r[f"{side}_column"]) not in cols:
                problems.append(f"Relationship points to {r[f'{side}_table']}[{r[f'{side}_column']}], which isn't a column in the model.")
    names = [m["name"].lower() for m in mi.measures]
    problems += [f"Measure '{n}' is defined more than once." for n in sorted({n for n in names if names.count(n) > 1})]
    return mi, problems
