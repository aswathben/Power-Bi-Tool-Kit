"""Differences between two ModelInfo objects (for example dev vs prod)."""

import copy
import difflib

import pandas as pd

from src.model_info import ModelInfo

COLS = ["Change", "Object", "Before", "After"]


def _norm(e: str) -> str:
    return " ".join((e or "").split())


def _diff_keyed(a: dict, b: dict, describe=lambda v: v, same=lambda x, y: x == y) -> pd.DataFrame:
    rows = []
    for k in sorted(set(a) | set(b), key=str.lower):
        if k in a and k not in b:
            rows.append(("Removed", k, describe(a[k]), ""))
        elif k in b and k not in a:
            rows.append(("Added", k, "", describe(b[k])))
        elif not same(a[k], b[k]):
            rows.append(("Changed", k, describe(a[k]), describe(b[k])))
    return pd.DataFrame(rows, columns=COLS)


def compare(a: ModelInfo, b: ModelInfo) -> dict[str, pd.DataFrame]:
    out = {}
    out["Tables"] = _diff_keyed({t: len(a.tables[t]["columns"]) for t in a.user_tables()},
                                {t: len(b.tables[t]["columns"]) for t in b.user_tables()},
                                describe=lambda n: f"{n} columns", same=lambda x, y: True)
    ca = {f"{t}[{c['name']}]": c for t in a.user_tables() for c in a.tables[t]["columns"]}
    cb = {f"{t}[{c['name']}]": c for t in b.user_tables() for c in b.tables[t]["columns"]}
    out["Columns"] = _diff_keyed(
        ca, cb, describe=lambda c: (c.get("type") or "") + (" · calculated" if c.get("expression") else "") + (" · hidden" if c.get("hidden") else ""),
        same=lambda x, y: (str(x.get("type")).lower(), _norm(x.get("expression")), bool(x.get("hidden")))
        == (str(y.get("type")).lower(), _norm(y.get("expression")), bool(y.get("hidden"))))
    ma = {f"{m['table']}[{m['name']}]": m for m in a.measures}
    mb = {f"{m['table']}[{m['name']}]": m for m in b.measures}
    out["Measures"] = _diff_keyed(ma, mb, describe=lambda m: m.get("expression") or "",
                                  same=lambda x, y: _norm(x.get("expression")) == _norm(y.get("expression"))
                                  and (x.get("format") or "") == (y.get("format") or ""))

    def rkey(r):
        return f"{r['from_table']}[{r['from_column']}] → {r['to_table']}[{r['to_column']}]"

    def rdesc(r):
        return f"{r['cardinality']} · {r['cross_filter']} · {'active' if r['active'] else 'inactive'}"
    ra = {rkey(r): r for r in a.relationships if not (a.is_auto_date(r["from_table"]) or a.is_auto_date(r["to_table"]))}
    rb = {rkey(r): r for r in b.relationships if not (b.is_auto_date(r["from_table"]) or b.is_auto_date(r["to_table"]))}
    out["Relationships"] = _diff_keyed(ra, rb, describe=rdesc, same=lambda x, y: rdesc(x) == rdesc(y))

    def page_counts(mi):
        if not mi.report:
            return {}
        v = mi.report["visuals"]
        counts = v.groupby("Page Name")["Visual ID"].nunique().to_dict() if not v.empty and "Visual ID" in v else {}
        return {p: counts.get(p, 0) for p in mi.report["pages"]}
    out["Pages"] = _diff_keyed(page_counts(a), page_counts(b), describe=lambda n: f"{n} visuals")
    return out


def summary(diffs: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for k, df in diffs.items():
        vc = df["Change"].value_counts()
        rows.append({"Area": k, "Added": int(vc.get("Added", 0)), "Removed": int(vc.get("Removed", 0)), "Changed": int(vc.get("Changed", 0))})
    return pd.DataFrame(rows)


def unified(before: str, after: str) -> str:
    return "\n".join(difflib.unified_diff((before or "").splitlines(), (after or "").splitlines(), "before", "after", lineterm=""))


def demo_changed(base: ModelInfo) -> ModelInfo:
    """A tweaked copy of the demo, so the compare page has something to show."""
    b = copy.deepcopy(base)
    b.name = "Sales model (demo, v2)"
    for m in b.measures:
        if m["name"] == "Margin %":
            m["expression"] = "DIVIDE ( [Total Sales] - [Total Cost], [Total Sales] )"
        if m["name"] == "Avg Order Value":
            m["format"] = "\\$#,0.00"
    b.measures = [m for m in b.measures if m["name"] != "Customers"]
    b.measures.append({"table": "Sales", "name": "Returns %", "expression": "DIVIDE ( [Returns], [Orders] )", "format": "0.0%",
                       "hidden": False, "folder": "", "description": ""})
    b.tables["Product"]["columns"] = [c for c in b.tables["Product"]["columns"] if c["name"] != "Colour"]
    b.tables["Product"]["columns"].append({"name": "Launch Date", "type": "dateTime", "hidden": False, "format": "", "expression": None, "is_key": False})
    b.tables["Returns"] = {"columns": [{"name": "OrderID", "type": "int64", "hidden": False, "format": "", "expression": None, "is_key": False},
                                       {"name": "Return Date", "type": "dateTime", "hidden": False, "format": "", "expression": None, "is_key": False}],
                           "hidden": False, "expression": None}
    for r in b.relationships:
        if r["from_table"] == "Store":
            r["cross_filter"] = "Single"
    b.relationships.append({"from_table": "Returns", "from_column": "OrderID", "to_table": "Sales", "to_column": "OrderID",
                            "cardinality": "M:1", "cross_filter": "Single", "active": True, "rely_ri": False, "from_keys": None, "to_keys": None})
    v = b.report["visuals"]
    extra = pd.DataFrame([{"Page Name": "Returns", "Visual ID": "v9", "Visual Type": "card", "Hidden": "No", "Field Query Name": "Sales.Returns %",
                           "Visual Title": "", "Field Display Name": "Returns %"}])
    b.report = {"pages": b.report["pages"] + ["Returns"], "visuals": pd.concat([v[v["Visual ID"] != "v3"], extra], ignore_index=True)}
    return b
