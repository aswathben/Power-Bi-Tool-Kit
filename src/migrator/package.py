"""Layer 2: assemble the PBIP project, the zip and the Excel report."""
import io
import json
import re
import zipfile
import pandas as pd
from .pbir import BASE, report_files
from .tmdl import model_files, safe_file, stable_id


def build_project(plan):
    """Return {path: text} for the whole PBIP project."""
    name = safe_file(plan.name, set())
    report, model = f"{name}.Report", f"{name}.SemanticModel"

    def dump(obj):
        return json.dumps(obj, indent=2, ensure_ascii=False)

    def platform(kind):
        return dump({"$schema": BASE + "gitIntegration/platformProperties/2.0.0/schema.json",
                     "metadata": {"type": kind, "displayName": name},
                     "config": {"version": "2.0", "logicalId": stable_id("item", kind, name)}})
    files = {
        f"{name}.pbip": dump({"$schema": BASE + "pbip/pbipProperties/1.0.0/schema.json", "version": "1.0",
                              "artifacts": [{"report": {"path": report}}],
                              "settings": {"enableAutoRecovery": True}}),
        f"{report}/definition.pbir": dump({
            "$schema": BASE + "item/report/definitionProperties/2.0.0/schema.json", "version": "4.0",
            "datasetReference": {"byPath": {"path": f"../{model}"}}}),
        f"{report}/.platform": platform("Report"),
        f"{model}/definition.pbism": dump({
            "$schema": BASE + "item/semanticModel/definitionProperties/1.0.0/schema.json",
            "version": "4.2", "settings": {}}),
        f"{model}/.platform": platform("SemanticModel"),
        ".gitignore": "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n",
    }
    files.update({f"{report}/{k}": v for k, v in report_files(plan.pages).items()})
    files.update({f"{model}/{k}": v for k, v in model_files(plan.model).items()})
    files.update({f"Converted data/{k}": v for k, v in getattr(plan, "extra_files", {}).items()})
    return files


def to_zip(projects, extra=None):
    """Zip several projects ({folder: files}); one project goes at the top level."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for folder, files in projects.items():
            prefix = f"{folder}/" if len(projects) > 1 else ""
            for path, text in files.items():
                archive.writestr(prefix + path, text)
        for path, data in (extra or {}).items():
            archive.writestr(path, data)
    return buffer.getvalue()


def findings_frame(plan):
    return pd.DataFrame([{"Workbook": plan.name, "Area": f.area, "Item": f.item, "Status": f.status,
                          "Power BI result": f.result, "What to do": f.note, f"{plan.source_tool} source": f.source}
                         for f in plan.findings])


def excel_report(plans, checks):
    """checks: {workbook: [Check]}"""
    items = pd.concat([findings_frame(p) for p in plans], ignore_index=True)
    summary = (items.groupby(["Workbook", "Status"]).size().unstack(fill_value=0)
               .reindex(columns=["Automated", "Review", "Manual"], fill_value=0).reset_index())
    tests = pd.DataFrame([{"Workbook": w, "Check": c.name, "Result": c.result, "Detail": "\n".join(c.problems) or c.detail}
                          for w, rows in checks.items() for c in rows])

    def safe(value):
        # Keep formulas as text and drop characters Excel rejects
        if isinstance(value, str):
            value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)[:32000]
            return "'" + value if value[:1] in ("=", "+", "-", "@") else value
        return value
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet, frame in {"Summary": summary, "Items": items, "Validation": tests}.items():
            frame.map(safe).to_excel(writer, sheet_name=sheet, index=False)
            ws = writer.sheets[sheet]
            ws.freeze_panes = "A2"
            for col in ws.columns:
                longest = max(len(str(c.value or "")) for c in col)
                ws.column_dimensions[col[0].column_letter].width = min(max(longest + 2, 12), 70)
    return buffer.getvalue()
