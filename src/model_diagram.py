"""Model diagram (relationship view) for PBIX files.

Builds a JSON description of tables, columns, measures and relationships from a
PBIXRay model and renders it as an interactive HTML component.
"""

import json
from pathlib import Path

import pandas as pd
import streamlit as st

_TEMPLATE = Path(__file__).with_name("model_diagram.html")
AUTO_DATE_PREFIXES = ("LocalDateTable_", "DateTableTemplate_")


def _df(model, attr) -> pd.DataFrame:
    try:
        df = getattr(model, attr)
        return df if isinstance(df, pd.DataFrame) else pd.DataFrame()
    except Exception:
        return pd.DataFrame()


def _is_auto_date(name: str) -> bool:
    return str(name).startswith(AUTO_DATE_PREFIXES)


def _truthy(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes")
    try:
        return bool(v) and not pd.isna(v)
    except Exception:
        return False


def _num(v):
    try:
        return None if pd.isna(v) else float(v)
    except Exception:
        return None


def build_model_data(model, include_auto_dates: bool = False) -> dict:
    """Turn a PBIXRay model into {tables: [...], relationships: [...]}."""
    tables: dict[str, list[dict]] = {}

    schema = _df(model, "schema")
    if not schema.empty and {"TableName", "ColumnName"} <= set(schema.columns):
        for row in schema.itertuples(index=False):
            t, c = getattr(row, "TableName"), getattr(row, "ColumnName")
            if pd.isna(t) or pd.isna(c) or str(c).startswith("RowNumber-"):
                continue
            tables.setdefault(str(t), []).append(
                {"name": str(c), "type": str(getattr(row, "PandasDataType", "") or ""), "kind": "column"})

    calc = _df(model, "dax_columns")
    if not calc.empty and {"TableName", "ColumnName"} <= set(calc.columns):
        for row in calc.itertuples(index=False):
            t, c = str(row.TableName), str(row.ColumnName)
            cols = tables.setdefault(t, [])
            if not any(x["name"] == c for x in cols):
                cols.append({"name": c, "type": "calculated", "kind": "column"})

    measures = _df(model, "dax_measures")
    if not measures.empty and {"TableName", "Name"} <= set(measures.columns):
        for row in measures.itertuples(index=False):
            if pd.isna(row.Name):
                continue
            tables.setdefault(str(row.TableName), []).append({"name": str(row.Name), "type": "measure", "kind": "measure"})

    rels = []
    rel_df = _df(model, "relationships")
    needed = {"FromTableName", "FromColumnName", "ToTableName", "ToColumnName"}
    if not rel_df.empty and needed <= set(rel_df.columns):
        for r in rel_df.to_dict("records"):
            if any(pd.isna(r.get(k)) for k in needed):
                continue
            rels.append({
                "from_table": str(r["FromTableName"]), "from_column": str(r["FromColumnName"]),
                "to_table": str(r["ToTableName"]), "to_column": str(r["ToColumnName"]),
                "cardinality": str(r.get("Cardinality") or "M:1"),
                "cross_filter": str(r.get("CrossFilteringBehavior") or "Single"),
                "active": _truthy(r.get("IsActive", True)),
                "rely_ri": _truthy(r.get("RelyOnReferentialIntegrity", False)),
                "from_keys": _num(r.get("FromKeyCount")), "to_keys": _num(r.get("ToKeyCount")),
            })

    if not include_auto_dates:
        tables = {t: c for t, c in tables.items() if not _is_auto_date(t)}
        rels = [r for r in rels if not (_is_auto_date(r["from_table"]) or _is_auto_date(r["to_table"]))]

    # make sure every table referenced by a relationship exists
    for r in rels:
        for t, c in ((r["from_table"], r["from_column"]), (r["to_table"], r["to_column"])):
            cols = tables.setdefault(t, [])
            if not any(x["name"] == c for x in cols):
                cols.insert(0, {"name": c, "type": "", "kind": "column"})

    return {
        "tables": [{"name": t, "columns": c} for t, c in sorted(tables.items(), key=lambda kv: kv[0].lower())],
        "relationships": rels,
    }


def demo_model_data() -> dict:
    def cols(*names, types=None):
        types = types or {}
        return [{"name": n, "type": types.get(n, "string"), "kind": "column"} for n in names]

    def meas(*names):
        return [{"name": n, "type": "measure", "kind": "measure"} for n in names]

    i, d, f = "int64", "datetime64[ns]", "float64"
    tables = [
        {"name": "Sales", "columns": cols("OrderID", "OrderDate", "ShipDate", "ProductKey", "CustomerKey", "StoreKey",
                                          "PromotionKey", "Quantity", "UnitPrice", "Discount", "SalesAmount", "Cost",
                                          types={"OrderID": i, "OrderDate": d, "ShipDate": d, "ProductKey": i,
                                                 "CustomerKey": i, "StoreKey": i, "PromotionKey": i, "Quantity": i,
                                                 "UnitPrice": f, "Discount": f, "SalesAmount": f, "Cost": f})
                 + meas("Total Sales", "Total Cost", "Margin %", "Sales YoY %")},
        {"name": "Date", "columns": cols("Date", "Year", "Quarter", "Month", "Month Name", "Week", "Fiscal Year",
                                         "Is Weekend", types={"Date": d, "Year": i, "Week": i, "Is Weekend": "bool"})},
        {"name": "Product", "columns": cols("ProductKey", "Product Name", "Category", "Subcategory", "Brand", "Colour",
                                            "List Price", types={"ProductKey": i, "List Price": f})},
        {"name": "Customer", "columns": cols("CustomerKey", "Customer Name", "Segment", "City", "Country", "RegionKey",
                                             "Join Date", types={"CustomerKey": i, "RegionKey": i, "Join Date": d})},
        {"name": "Region", "columns": cols("RegionKey", "Region", "Country", "Continent", types={"RegionKey": i})},
        {"name": "Store", "columns": cols("StoreKey", "Store Name", "Store Type", "RegionKey", "Open Date",
                                          types={"StoreKey": i, "RegionKey": i, "Open Date": d})},
        {"name": "Promotion", "columns": cols("PromotionKey", "Promotion", "Discount %", "Start Date", "End Date",
                                              types={"PromotionKey": i, "Discount %": f, "Start Date": d, "End Date": d})},
        {"name": "Budget", "columns": cols("Date", "Category", "RegionKey", "Budget Amount",
                                           types={"Date": d, "RegionKey": i, "Budget Amount": f})
                  + meas("Total Budget", "Variance to Budget")},
        {"name": "Measures", "columns": meas("Avg Order Value", "Orders", "Customers")},
    ]

    def rel(ft, fc, tt, tc, card="M:1", cf="Single", active=True):
        return {"from_table": ft, "from_column": fc, "to_table": tt, "to_column": tc, "cardinality": card,
                "cross_filter": cf, "active": active, "rely_ri": False, "from_keys": None, "to_keys": None}

    rels = [
        rel("Sales", "OrderDate", "Date", "Date"),
        rel("Sales", "ShipDate", "Date", "Date", active=False),
        rel("Sales", "ProductKey", "Product", "ProductKey"),
        rel("Sales", "CustomerKey", "Customer", "CustomerKey"),
        rel("Sales", "StoreKey", "Store", "StoreKey"),
        rel("Sales", "PromotionKey", "Promotion", "PromotionKey"),
        rel("Customer", "RegionKey", "Region", "RegionKey"),
        rel("Store", "RegionKey", "Region", "RegionKey", cf="Both"),
        rel("Budget", "Date", "Date", "Date"),
        rel("Budget", "RegionKey", "Region", "RegionKey"),
    ]
    return {"tables": tables, "relationships": rels}


def render_model_diagram(data: dict, height: int = 760):
    payload = json.dumps(data, default=str).replace("</", "<\\/")
    html = _TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", payload)
    # Table and column names are escaped in the template (esc()) and "</" is escaped in the JSON payload.
    st.iframe(html, height=height)
