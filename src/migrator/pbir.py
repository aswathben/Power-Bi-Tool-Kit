"""Layer 2: write the report as PBIR (one JSON file per page and visual)."""
import hashlib
import json
from pathlib import Path

RESOURCES = Path(__file__).parent / "resources"
BASE = "https://developer.microsoft.com/json-schemas/fabric/"
REPORT = BASE + "item/report/definition/"
THEME = "CY24SU10"


def object_id(*parts):
    return hashlib.sha256("/".join(map(str, parts)).encode()).hexdigest()[:20]


def literal(value):
    return {"expr": {"Literal": {"Value": value}}}


def text_literal(text):
    return literal("'" + text.replace("'", "''") + "'")


def field_expr(ref, source=None):
    kind = "Measure" if ref.measure else "Column"
    src = {"Source": source} if source else {"Entity": ref.table}
    return {kind: {"Expression": {"SourceRef": src}, "Property": ref.name}}


def filter_definition(vf):
    expr, where = field_expr(vf.ref, "t"), []
    if vf.minimum or vf.maximum:
        for value, kind in ((vf.minimum, 2), (vf.maximum, 4)):      # 2 is >=, 4 is <=
            if value:
                where.append({"Condition": {"Comparison": {
                    "ComparisonKind": kind, "Left": expr, "Right": {"Literal": {"Value": value}}}}})
    else:
        cond = {"In": {"Expressions": [expr], "Values": [[{"Literal": {"Value": v}}] for v in vf.values]}}
        where.append({"Condition": {"Not": {"Expression": cond}} if vf.exclude else cond})
    return {"Version": 2, "From": [{"Name": "t", "Entity": vf.ref.table, "Type": 0}], "Where": where}


def visual_json(page, index, v):
    x, y, w, h = v.box
    out = {
        "$schema": REPORT + "visualContainer/2.0.0/schema.json",
        "name": object_id(page.name, index, v.name),
        "position": {"x": round(x * page.width, 2), "y": round(y * page.height, 2), "z": index * 1000,
                     "height": round(h * page.height, 2), "width": round(w * page.width, 2),
                     "tabOrder": index * 1000},
        "visual": {"visualType": v.type, "drillFilterOtherVisuals": True},
    }
    visual = out["visual"]
    if v.type == "textbox":
        paragraphs = [{"textRuns": [{"value": line}]} for line in v.text.splitlines() or [""]]
        visual["objects"] = {"general": [{"properties": {"paragraphs": paragraphs}}]}
        return out
    state = {}
    for role, refs in v.roles.items():
        state[role] = {"projections": []}
        for r in refs:
            proj = {"field": field_expr(r), "queryRef": f"{r.table}.{r.name}", "nativeQueryRef": r.name}
            if not r.measure and role in ("Category", "Rows", "Columns", "Group"):
                proj["active"] = True
            state[role]["projections"].append(proj)
    visual["query"] = {"queryState": state}
    if v.sort:
        visual["query"]["sortDefinition"] = {"sort": [{"field": field_expr(v.sort[0]), "direction": v.sort[1]}]}
    if v.type == "slicer":
        visual["objects"] = {"data": [{"properties": {"mode": text_literal("Dropdown")}}]}
        if v.selection and v.selection.values:
            visual["objects"]["general"] = [{"properties": {"filter": {"filter": filter_definition(v.selection)}}}]
    if v.title:
        visual["visualContainerObjects"] = {"title": [{"properties": {
            "show": literal("true"), "text": text_literal(v.title)}}]}
    if v.filters:
        out["filterConfig"] = {"filters": [{
            "name": object_id(page.name, index, v.name, "filter", i), "field": field_expr(f.ref),
            "type": "Advanced" if f.minimum or f.maximum else "Categorical",
            "filter": filter_definition(f), "howCreated": "User"} for i, f in enumerate(v.filters)]}
    return out


def report_files(pages):
    """Return {relative path: text} for the Report item."""
    def dump(obj):
        return json.dumps(obj, indent=2, ensure_ascii=False)
    files, order = {}, []
    for n, page in enumerate(pages):
        pid = object_id("page", n, page.name)
        order.append(pid)
        folder = f"definition/pages/{pid}"
        files[f"{folder}/page.json"] = dump({
            "$schema": REPORT + "page/1.4.0/schema.json", "name": pid, "displayName": page.name,
            "displayOption": "FitToPage", "height": page.height, "width": page.width})
        for i, v in enumerate(page.visuals):
            data = visual_json(page, i, v)
            files[f"{folder}/visuals/{data['name']}/visual.json"] = dump(data)
    files["definition/pages/pages.json"] = dump({
        "$schema": REPORT + "pagesMetadata/1.0.0/schema.json", "pageOrder": order, "activePageName": order[0]})
    files["definition/version.json"] = dump({
        "$schema": REPORT + "versionMetadata/1.0.0/schema.json", "version": "2.0.0"})
    files["definition/report.json"] = dump({
        "$schema": REPORT + "report/1.3.0/schema.json",
        "themeCollection": {"baseTheme": {"name": THEME, "reportVersionAtImport": "5.61", "type": "SharedResources"}},
        "layoutOptimization": "None",
        "resourcePackages": [{"name": "SharedResources", "type": "SharedResources", "items": [
            {"name": THEME, "path": f"BaseThemes/{THEME}.json", "type": "BaseTheme"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True,
                     "defaultFilterActionIsDataFilter": True, "allowChangeFilterTypes": True,
                     "useEnhancedTooltips": True}})
    files[f"StaticResources/SharedResources/BaseThemes/{THEME}.json"] = (
        RESOURCES / f"{THEME}.json").read_text(encoding="utf-8")
    return files
