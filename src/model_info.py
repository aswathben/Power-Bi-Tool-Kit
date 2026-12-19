"""One model shape for every page: built from a PBIX file, a live Fabric
definition (TMSL model.bim or TMDL), or the built-in demo.

ModelInfo is plain data (dicts/lists/DataFrames) so Streamlit can cache it.
"""

from __future__ import annotations

import base64
import io
import json
import re
import zipfile
from dataclasses import dataclass, field

import pandas as pd

AUTO_DATE_PREFIXES = ("LocalDateTable_", "DateTableTemplate_")


@dataclass
class ModelInfo:
    name: str
    source: str  # pbix | live | demo
    # table name -> {"columns": [ {name,type,hidden,format,expression,is_key} ], "hidden": bool, "expression": str|None}
    tables: dict = field(default_factory=dict)
    # [{table,name,expression,format,hidden,folder,description}]
    measures: list = field(default_factory=list)
    # [{from_table,from_column,to_table,to_column,cardinality,cross_filter,active,rely_ri,from_keys,to_keys}]
    relationships: list = field(default_factory=list)
    rls: list = field(default_factory=list)  # [{role, table, filter}]
    # report: {"pages": [names], "visuals": DataFrame} or None
    report: dict | None = None
    size_bytes: int | None = None
    notes: list = field(default_factory=list)
    partitions: dict = field(default_factory=dict)   # table -> Power Query (M) source
    expressions: list = field(default_factory=list)  # [{name, expression, description}] M parameters / shared queries
    source_files: dict = field(default_factory=dict)  # original definition files (live models), path -> text

    # ---------- helpers ----------
    def is_auto_date(self, t: str) -> bool:
        return str(t).startswith(AUTO_DATE_PREFIXES)

    def user_tables(self) -> list[str]:
        return [t for t in self.tables if not self.is_auto_date(t)]

    def all_expressions(self) -> list[tuple[str, str, str]]:
        """(kind, owner, expression) for every DAX expression in the model."""
        out = [("measure", f"{m['table']}[{m['name']}]", m.get("expression") or "") for m in self.measures]
        for t, info in self.tables.items():
            for c in info["columns"]:
                if c.get("expression"):
                    out.append(("calculated column", f"{t}[{c['name']}]", c["expression"]))
            if info.get("expression"):
                out.append(("calculated table", t, info["expression"]))
        out += [("RLS filter", f"{r['role']} · {r['table']}", r.get("filter") or "") for r in self.rls]
        return out

    def counts(self) -> dict:
        ut = self.user_tables()
        return {
            "tables": len(ut),
            "columns": sum(len(self.tables[t]["columns"]) for t in ut),
            "measures": len(self.measures),
            "relationships": len([r for r in self.relationships
                                  if not (self.is_auto_date(r["from_table"]) or self.is_auto_date(r["to_table"]))]),
            "calc_columns": sum(1 for t in ut for c in self.tables[t]["columns"] if c.get("expression")),
            "calc_tables": sum(1 for t in ut if self.tables[t].get("expression")),
            "auto_date_tables": len(self.tables) - len(ut),
            "pages": len(self.report["pages"]) if self.report else None,
            "visuals": (self.report["visuals"]["Visual ID"].nunique()
                        if self.report and not self.report["visuals"].empty and "Visual ID" in self.report["visuals"] else None),
        }


# =====================================================================  helpers
def _s(v) -> str:
    if v is None:
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    return str(v)


def _truthy(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes")
    try:
        return bool(v) and not pd.isna(v)
    except (TypeError, ValueError):
        return bool(v)


def _num(v):
    try:
        return None if pd.isna(v) else float(v)
    except (TypeError, ValueError):
        return None


def _df(obj, attr) -> pd.DataFrame:
    try:
        d = getattr(obj, attr)
        return d if isinstance(d, pd.DataFrame) else pd.DataFrame()
    except Exception:
        return pd.DataFrame()


DATA_TYPE_CODES = {2: "string", 6: "int64", 8: "double", 9: "dateTime", 10: "decimal", 11: "boolean", 17: "binary"}


# =====================================================================  PBIX
FIELD_COLUMNS = ["Page Name", "Visual ID", "Field Query Name", "Table", "Field", "Kind"]
FILTER_COLUMNS = ["Page Name", "Visual ID", "Level", "Table", "Field", "Kind"]  # Level: report, page or visual


def report_from_layout(report_data: dict | None) -> dict | None:
    if not report_data:
        return None
    pages = [p.get("Page Name") for p in report_data.get("pages", [])]
    vis = pd.DataFrame(report_data.get("visuals", []))
    fields = pd.DataFrame(report_data.get("field_sources", []), columns=FIELD_COLUMNS)
    filters = pd.DataFrame(report_data.get("filter_sources", []), columns=FILTER_COLUMNS)
    return {"pages": pages, "visuals": vis, "fields": fields, "filters": filters, "raw": report_data}


def from_pbix(data: bytes, name: str) -> ModelInfo:
    from pbixray.core import PBIXRay
    from src.report import extract_report_metadata

    mi = ModelInfo(name=name, source="pbix", size_bytes=len(data))
    model = PBIXRay(io.BytesIO(data))

    cols = _df(model, "tmschema_columns")
    if not cols.empty and {"TableName", "Name"} <= set(cols.columns):
        for r in cols.to_dict("records"):
            t, n = _s(r.get("TableName")), _s(r.get("Name"))
            if not t or not n or n.startswith("RowNumber-"):
                continue
            dt = r.get("DataType")
            dtype = DATA_TYPE_CODES.get(int(dt), _s(dt)) if _num(dt) is not None else _s(dt)
            expr = _s(r.get("Expression")) or None
            mi.tables.setdefault(t, {"columns": [], "hidden": False, "expression": None})["columns"].append({
                "name": n, "type": dtype, "hidden": _truthy(r.get("IsHidden")), "format": _s(r.get("FormatString")),
                "expression": expr, "is_key": _truthy(r.get("IsKey"))})
    else:  # older pbixray: schema only
        schema = _df(model, "schema")
        for r in schema.to_dict("records"):
            t, n = _s(r.get("TableName")), _s(r.get("ColumnName"))
            if t and n and not n.startswith("RowNumber-"):
                mi.tables.setdefault(t, {"columns": [], "hidden": False, "expression": None})["columns"].append({
                    "name": n, "type": _s(r.get("PandasDataType")), "hidden": False, "format": "", "expression": None, "is_key": False})
        for r in _df(model, "dax_columns").to_dict("records"):
            t, n = _s(r.get("TableName")), _s(r.get("ColumnName"))
            cols_ = mi.tables.setdefault(t, {"columns": [], "hidden": False, "expression": None})["columns"]
            hit = next((c for c in cols_ if c["name"] == n), None)
            if hit:
                hit["expression"] = _s(r.get("Expression"))
            else:
                cols_.append({"name": n, "type": "", "hidden": False, "format": "", "expression": _s(r.get("Expression")), "is_key": False})

    tbl = _df(model, "tmschema_tables")
    if not tbl.empty and "Name" in tbl.columns and "IsHidden" in tbl.columns:
        for r in tbl.to_dict("records"):
            if _s(r.get("Name")) in mi.tables:
                mi.tables[_s(r["Name"])]["hidden"] = _truthy(r.get("IsHidden"))
    for r in _df(model, "dax_tables").to_dict("records"):
        t = _s(r.get("TableName"))
        mi.tables.setdefault(t, {"columns": [], "hidden": False, "expression": None})["expression"] = _s(r.get("Expression"))

    # measures, with format strings straight from the metadata DB when possible
    fmt = {}
    try:
        db = model._metadata.source._db
        q = db.query("SELECT t.Name AS TableName, m.Name AS Name, m.FormatString AS FormatString, m.IsHidden AS IsHidden "
                     "FROM Measure m JOIN [Table] t ON m.TableID = t.ID")
        fmt = {(_s(r["TableName"]), _s(r["Name"])): (_s(r["FormatString"]), _truthy(r["IsHidden"])) for r in q.to_dict("records")}
    except Exception:
        mi.notes.append("Measure format strings couldn't be read from this file.")
    for r in _df(model, "dax_measures").to_dict("records"):
        t, n = _s(r.get("TableName")), _s(r.get("Name"))
        if not n:
            continue
        f, h = fmt.get((t, n), (None, False))
        mi.measures.append({"table": t, "name": n, "expression": _s(r.get("Expression")), "format": f,
                            "hidden": h, "folder": _s(r.get("DisplayFolder")), "description": _s(r.get("Description"))})
        mi.tables.setdefault(t, {"columns": [], "hidden": False, "expression": None})

    rel = _df(model, "relationships")
    for r in rel.to_dict("records"):
        if not all(_s(r.get(k)) for k in ("FromTableName", "FromColumnName", "ToTableName", "ToColumnName")):
            continue
        mi.relationships.append({
            "from_table": _s(r["FromTableName"]), "from_column": _s(r["FromColumnName"]),
            "to_table": _s(r["ToTableName"]), "to_column": _s(r["ToColumnName"]),
            "cardinality": _s(r.get("Cardinality")) or "M:1", "cross_filter": _s(r.get("CrossFilteringBehavior")) or "Single",
            "active": _truthy(r.get("IsActive", True)), "rely_ri": _truthy(r.get("RelyOnReferentialIntegrity")),
            "from_keys": _num(r.get("FromKeyCount")), "to_keys": _num(r.get("ToKeyCount"))})

    for r in _df(model, "power_query").to_dict("records"):
        t, e = _s(r.get("TableName")), _s(r.get("Expression"))
        if t and e:
            mi.partitions[t] = e
    for r in _df(model, "m_parameters").to_dict("records"):
        n = _s(r.get("ParameterName") or r.get("Name"))
        if n:
            mi.expressions.append({"name": n, "expression": _s(r.get("Expression")), "description": _s(r.get("Description"))})

    for r in _df(model, "rls").to_dict("records"):
        mi.rls.append({"role": _s(r.get("RoleName")), "table": _s(r.get("TableName")), "filter": _s(r.get("FilterExpression"))})

    try:
        mi.report = report_from_layout(extract_report_metadata(io.BytesIO(data)))
    except Exception:
        mi.notes.append("The report layout couldn't be read, so visual usage checks are skipped.")
    return mi


# =====================================================================  live definitions
def _parts(definition: dict) -> dict[str, str]:
    d = definition.get("definition", definition) if isinstance(definition, dict) else {}
    out = {}
    for p in d.get("parts", []) or []:
        try:
            out[p["path"]] = base64.b64decode(p.get("payload", "")).decode("utf-8-sig", errors="replace")
        except Exception:
            continue
    return out


def _expr(v) -> str:
    return "\n".join(v) if isinstance(v, list) else _s(v)


def from_tmsl(bim: dict, name: str) -> ModelInfo:
    mi = ModelInfo(name=name, source="live")
    model = bim.get("model", bim)
    for t in model.get("tables", []):
        tname = t.get("name", "")
        info = {"columns": [], "hidden": bool(t.get("isHidden")), "expression": None}
        for p in t.get("partitions", []):
            src = p.get("source", {})
            if src.get("type") == "calculated":
                info["expression"] = _expr(src.get("expression"))
            elif src.get("type") == "m":
                mi.partitions[tname] = _expr(src.get("expression"))
        for c in t.get("columns", []):
            if c.get("type") == "rowNumber":
                continue
            info["columns"].append({"name": c.get("name", ""), "type": c.get("dataType", ""), "hidden": bool(c.get("isHidden")),
                                    "format": c.get("formatString", ""),
                                    "expression": _expr(c.get("expression")) if c.get("type") == "calculated" else None,
                                    "is_key": bool(c.get("isKey"))})
        mi.tables[tname] = info
        for m in t.get("measures", []):
            mi.measures.append({"table": tname, "name": m.get("name", ""), "expression": _expr(m.get("expression")),
                                "format": m.get("formatString"), "hidden": bool(m.get("isHidden")),
                                "folder": m.get("displayFolder", ""), "description": _expr(m.get("description"))})
    for r in model.get("relationships", []):
        fc_, tc_ = r.get("fromCardinality", "many"), r.get("toCardinality", "one")
        mi.relationships.append({
            "from_table": r.get("fromTable", ""), "from_column": r.get("fromColumn", ""),
            "to_table": r.get("toTable", ""), "to_column": r.get("toColumn", ""),
            "cardinality": f"{'M' if fc_ == 'many' else '1'}:{'M' if tc_ == 'many' else '1'}",
            "cross_filter": "Both" if r.get("crossFilteringBehavior") == "bothDirections" else "Single",
            "active": r.get("isActive", True), "rely_ri": bool(r.get("relyOnReferentialIntegrity")),
            "from_keys": None, "to_keys": None})
    for role in model.get("roles", []):
        for tp in role.get("tablePermissions", []):
            mi.rls.append({"role": role.get("name", ""), "table": tp.get("name", ""), "filter": _expr(tp.get("filterExpression"))})
    return mi


_TMDL_NAME = re.compile(r"""^\s*(?:'((?:[^']|'')*)'|([^=]+?))\s*(?:=\s*(.*))?$""")


def _indent(line: str) -> int:
    n = len(line) - len(line.lstrip("\t"))
    if n == 0:
        n = (len(line) - len(line.lstrip(" "))) // 4
    return n


def _tmdl_name(rest: str) -> tuple[str, str | None]:
    m = _TMDL_NAME.match(rest)
    if not m:
        return rest.strip(), None
    name = (m.group(1).replace("''", "'") if m.group(1) is not None else (m.group(2) or "").strip())
    return name, m.group(3)


def _tmdl_ref(v: str) -> tuple[str, str]:
    """'My Table'.'My Col' or Table.Col -> (table, col)"""
    v = v.strip()
    m = re.match(r"""^(?:'((?:[^']|'')*)'|([^.]+))\.(?:'((?:[^']|'')*)'|(.+))$""", v)
    if not m:
        return v, ""
    t = m.group(1).replace("''", "'") if m.group(1) is not None else m.group(2)
    c = m.group(3).replace("''", "'") if m.group(3) is not None else m.group(4)
    return t.strip(), c.strip()


def _parse_tmdl_objects(text: str):
    """Yield (depth0_header, [(kind, name, expr, props)]) for one TMDL file."""
    lines = text.replace("\r\n", "\n").split("\n")
    objects, top, cur, mode = [], None, None, None
    expr_lines: list[str] = []

    def close():
        nonlocal cur, expr_lines
        if cur is not None:
            if expr_lines:
                cur["expr"] = ((cur["expr"] or "") + "\n" + "\n".join(expr_lines)).strip()
            objects.append(cur)
        cur, expr_lines = None, []

    for raw in lines:
        if not raw.strip() or raw.strip().startswith("///"):
            continue
        d = _indent(raw)
        s = raw.strip()
        if d == 0:
            close()
            kw, _, rest = s.partition(" ")
            name, ex = _tmdl_name(rest)
            top = {"kind": kw, "name": name}
            cur = {"kind": kw, "name": name, "expr": ex, "props": {}, "depth": 0, "parent": None}
            continue
        if d == 1 and top and top["kind"] in ("table", "role"):
            kw, _, rest = s.partition(" ")
            if kw in ("measure", "column", "partition", "tablePermission", "hierarchy", "calculationGroup", "calculationItem"):
                close()
                name, ex = _tmdl_name(rest)
                cur = {"kind": kw, "name": name, "expr": ex, "props": {}, "depth": 1, "parent": top["name"]}
                continue
            if cur is not None and cur["depth"] == 0:
                k, _, v = s.partition(":")
                cur["props"][k.strip()] = v.strip() if _ else True
            continue
        if cur is None:
            continue
        prop_depth = cur["depth"] + 1
        if d == prop_depth and not (cur["expr"] == "" and not expr_lines and not cur["props"]):
            # property line (key: value  or  bare flag)
            m = re.match(r"^([A-Za-z]+)\s*(?::\s*(.*)|=\s*(.*))?$", s)
            if m:
                cur["props"][m.group(1)] = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else True)
                continue
        if d > prop_depth or (cur["expr"] == "" and d >= prop_depth):
            expr_lines.append(s if s != "```" else "")
    close()
    return objects


def from_tmdl(files: dict[str, str], name: str) -> ModelInfo:
    mi = ModelInfo(name=name, source="live")
    for path, text in files.items():
        if not path.endswith(".tmdl"):
            continue
        for o in _parse_tmdl_objects(text):
            k = o["kind"]
            if k == "table" and o["depth"] == 0:
                mi.tables.setdefault(o["name"], {"columns": [], "hidden": "isHidden" in o["props"], "expression": None})
            elif k == "column":
                p = o["props"]
                mi.tables.setdefault(o["parent"], {"columns": [], "hidden": False, "expression": None})["columns"].append({
                    "name": o["name"], "type": str(p.get("dataType", "")), "hidden": "isHidden" in p,
                    "format": str(p.get("formatString", "") or ""), "expression": (o["expr"] or None),
                    "is_key": "isKey" in p})
            elif k == "measure":
                p = o["props"]
                mi.measures.append({"table": o["parent"], "name": o["name"], "expression": o["expr"] or "",
                                    "format": p.get("formatString", ""), "hidden": "isHidden" in p,
                                    "folder": str(p.get("displayFolder", "") or ""), "description": ""})
            elif k == "partition" and o["parent"]:
                first, _, rest = str(o["expr"] or "").partition("\n")
                if first.strip().lower() == "calculated":
                    mi.tables.setdefault(o["parent"], {"columns": [], "hidden": False, "expression": None})["expression"] = rest.strip()
            elif k == "relationship":
                p = o["props"]
                ft, fcol = _tmdl_ref(str(p.get("fromColumn", "")))
                tt, tcol = _tmdl_ref(str(p.get("toColumn", "")))
                fc_, tc_ = p.get("fromCardinality", "many"), p.get("toCardinality", "one")
                mi.relationships.append({
                    "from_table": ft, "from_column": fcol, "to_table": tt, "to_column": tcol,
                    "cardinality": f"{'M' if fc_ == 'many' else '1'}:{'M' if tc_ == 'many' else '1'}",
                    "cross_filter": "Both" if p.get("crossFilteringBehavior") == "bothDirections" else "Single",
                    "active": str(p.get("isActive", "true")).lower() != "false",
                    "rely_ri": "relyOnReferentialIntegrity" in p, "from_keys": None, "to_keys": None})
            elif k == "tablePermission":
                mi.rls.append({"role": o["parent"], "table": o["name"], "filter": o["expr"] or ""})
    return mi


def from_definition(definition: dict, name: str) -> ModelInfo:
    parts = _parts(definition)
    if "model.bim" in parts:
        mi = from_tmsl(json.loads(parts["model.bim"]), name)
    elif any(p.endswith(".tmdl") for p in parts):
        mi = from_tmdl({p: t for p, t in parts.items() if p.endswith(".tmdl")}, name)
    else:
        raise ValueError("The definition has neither model.bim nor TMDL files.")
    mi.source_files = parts
    return mi


def report_from_definition(definition: dict) -> dict | None:
    """Pages and visuals from a live report definition (legacy report.json or PBIR)."""
    parts = _parts(definition)
    if "report.json" in parts:
        from src.report import extract_report_metadata
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Report/Layout", parts["report.json"].encode("utf-16-le"))
        buf.seek(0)
        return report_from_layout(extract_report_metadata(buf))
    from src.report import filter_fields, query_field

    pages, rows, sources, filters = {}, [], [], []

    def add_filters(cfg, page, vid, level):
        filters.extend({"Page Name": page, "Visual ID": vid, "Level": level, "Table": s[0], "Field": s[1], "Kind": s[2]}
                       for s in filter_fields(cfg or {}))

    for path, text in parts.items():
        m = re.match(r"definition/pages/([^/]+)/page\.json$", path)
        if m:
            try:
                pj = json.loads(text)
                pages[m.group(1)] = pj.get("displayName", m.group(1))
                add_filters(pj.get("filterConfig"), pages[m.group(1)], "", "page")
            except Exception:
                pages[m.group(1)] = m.group(1)
        elif path == "definition/report.json":
            try:
                add_filters(json.loads(text).get("filterConfig"), "", "", "report")
            except Exception:
                pass
    for path, text in parts.items():
        m = re.match(r"definition/pages/([^/]+)/visuals/([^/]+)/visual\.json$", path)
        if not m:
            continue
        try:
            v = json.loads(text)
        except Exception:
            continue
        vis = v.get("visual", {})
        vtype = vis.get("visualType", "unknown")
        hidden = "Yes" if v.get("isHidden") else "No"
        fields = []
        for proj in (vis.get("query", {}).get("queryState", {}) or {}).values():
            for pr in proj.get("projections", []) if isinstance(proj, dict) else []:
                ref = pr.get("queryRef") or pr.get("nativeQueryRef") or ""
                fields.append(ref)
                src = query_field(pr.get("field"))
                if src and src[1]:
                    sources.append({"Page Name": pages.get(m.group(1), m.group(1)), "Visual ID": m.group(2),
                                    "Field Query Name": ref, "Table": src[0], "Field": src[1], "Kind": src[2]})
        add_filters(v.get("filterConfig"), pages.get(m.group(1), m.group(1)), m.group(2), "visual")
        base = {"Page Name": pages.get(m.group(1), m.group(1)), "Visual ID": m.group(2), "Visual Type": vtype,
                "Hidden": hidden, "Visual Title": ""}
        if fields:
            rows += [{**base, "Field Query Name": f} for f in fields]
        else:
            rows.append({**base, "Field Query Name": ""})
    if not pages and not rows:
        return None
    return {"pages": list(pages.values()), "visuals": pd.DataFrame(rows), "fields": pd.DataFrame(sources, columns=FIELD_COLUMNS),
            "filters": pd.DataFrame(filters, columns=FILTER_COLUMNS)}


# =====================================================================  demo
def demo() -> ModelInfo:
    from src.model_diagram import demo_model_data

    d = demo_model_data()
    mi = ModelInfo(name="Sales model (demo)", source="demo", size_bytes=48 * 1024 * 1024)
    expr = {
        "Total Sales": "SUM ( Sales[SalesAmount] )",
        "Total Cost": "SUM ( Sales[Cost] )",
        "Margin %": "( [Total Sales] - [Total Cost] ) / [Total Sales]",
        "Sales YoY %": "VAR Prev = CALCULATE ( [Total Sales], SAMEPERIODLASTYEAR ( 'Date'[Date] ) )\nRETURN DIVIDE ( [Total Sales] - Prev, Prev )",
        "Total Budget": "SUM ( Budget[Budget Amount] )",
        "Variance to Budget": "[Total Sales] - [Total Budget]",
        "Avg Order Value": "IFERROR ( [Total Sales] / [Orders], 0 )",
        "Orders": "DISTINCTCOUNT ( Sales[OrderID] )",
        "Customers": "DISTINCTCOUNT ( Sales[CustomerKey] )",
        "Shipped Sales": "CALCULATE ( [Total Sales], USERELATIONSHIP ( Sales[ShipDate], 'Date'[Date] ) )",
    }
    fmt = {"Total Sales": "\\$#,0", "Total Cost": "\\$#,0", "Margin %": "0.0%", "Sales YoY %": "0.0%", "Total Budget": "\\$#,0",
           "Orders": "#,0"}
    for t in d["tables"]:
        mi.tables[t["name"]] = {"columns": [], "hidden": False, "expression": None}
        for c in t["columns"]:
            if c["kind"] == "measure":
                mi.measures.append({"table": t["name"], "name": c["name"], "expression": expr.get(c["name"], "BLANK()"),
                                    "format": fmt.get(c["name"], ""), "hidden": False, "folder": "", "description": ""})
            else:
                mi.tables[t["name"]]["columns"].append({"name": c["name"], "type": c["type"], "hidden": False, "format": "",
                                                        "expression": None, "is_key": False})
    mi.measures.append({"table": "Sales", "name": "Shipped Sales", "expression": expr["Shipped Sales"], "format": "\\$#,0",
                        "hidden": False, "folder": "", "description": ""})
    mi.tables["Sales"]["columns"].append({"name": "Line Total", "type": "double", "hidden": False, "format": "",
                                          "expression": "Sales[Quantity] * Sales[UnitPrice]", "is_key": False})
    mi.tables["Sales"]["columns"].append({"name": "EH Revenue Flag", "type": "string", "hidden": False, "format": "",
                                          "expression": "IF ( RELATED ( Product[Category] ) = \"Essential Home\", \"EH\", \"Other\" )", "is_key": False})
    mi.tables["LocalDateTable_8a1f"] = {"columns": [{"name": "Date", "type": "dateTime", "hidden": True, "format": "",
                                                     "expression": None, "is_key": False}], "hidden": True, "expression": None}
    mi.relationships = [dict(r) for r in d["relationships"]]
    mi.relationships.append({"from_table": "Customer", "from_column": "Join Date", "to_table": "LocalDateTable_8a1f",
                             "to_column": "Date", "cardinality": "M:1", "cross_filter": "Single", "active": True,
                             "rely_ri": False, "from_keys": None, "to_keys": None})
    mi.relationships.append({"from_table": "Promotion", "from_column": "PromotionKey", "to_table": "Budget",
                             "to_column": "Category", "cardinality": "M:M", "cross_filter": "Both", "active": True,
                             "rely_ri": False, "from_keys": None, "to_keys": None})
    mi.rls = [{"role": "Region managers", "table": "Region", "filter": "[Region] = USERPRINCIPALNAME()"}]
    V = [
        ("Overview", "v1", "card", "No", "Sales.Total Sales"), ("Overview", "v2", "lineChart", "No", "Sales.Total Sales"),
        ("Overview", "v2", "lineChart", "No", "Date.Month"), ("Overview", "v3", "slicer", "Yes", "Date.Year"),
        ("Overview", "v4", "clusteredBarChart", "No", "Product.Category"), ("Overview", "v4", "clusteredBarChart", "No", "Sales.Margin %"),
        ("Regional", "v5", "map", "No", "Region.Country"), ("Regional", "v5", "map", "No", "Sales.Total Sales"),
        ("Regional", "v6", "pivotTable", "No", "Region.Region"), ("Regional", "v6", "pivotTable", "No", "Budget.Variance to Budget"),
        ("Regional", "v6", "pivotTable", "No", "Sales.EH Revenue Flag"),
        ("Finance", "v7", "slicer", "No", "Date.Fiscal Year"), ("Finance", "v8", "tableEx", "No", "Sales.Sales YoY %"),
        ("Finance", "v8", "tableEx", "No", "Customer.Segment"),
    ]
    vis = pd.DataFrame(V, columns=["Page Name", "Visual ID", "Visual Type", "Hidden", "Field Query Name"])
    vis["Visual Title"] = ""
    vis["Field Display Name"] = vis["Field Query Name"].str.split(".").str[-1]
    mi.report = {"pages": ["Overview", "Regional", "Finance"], "visuals": vis}
    return mi


def to_diagram_data(mi: ModelInfo, include_auto_dates: bool = False) -> dict:
    tables = []
    for t, info in sorted(mi.tables.items(), key=lambda kv: kv[0].lower()):
        if not include_auto_dates and mi.is_auto_date(t):
            continue
        cols = [{"name": c["name"], "type": c.get("type", ""), "kind": "column"} for c in info["columns"]]
        cols += [{"name": m["name"], "type": "measure", "kind": "measure"} for m in mi.measures if m["table"] == t]
        tables.append({"name": t, "columns": cols})
    names = {t["name"] for t in tables}
    rels = [r for r in mi.relationships if r["from_table"] in names and r["to_table"] in names]
    return {"tables": tables, "relationships": rels}
