"""Report lineage: page → visual → measures, and the DAX behind them."""
import unittest
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from src import model_info, report_lineage as rl
from src.model_info import FIELD_COLUMNS, FILTER_COLUMNS
from src.report import filter_fields, query_field

PAGES = Path(__file__).parent.parent / "app_pages"


def demo_lineage():
    return rl.build(model_info.demo())


class BuildTests(unittest.TestCase):
    def test_demo_pages_visuals_and_nested_measures(self):
        lin = demo_lineage()
        self.assertEqual([p["name"] for p in lin["pages"]], ["Overview", "Regional", "Finance"])
        bar = lin["visuals"]["v:Overview|v4"]
        self.assertEqual({lin["nodes"][f["node"]]["name"] for f in bar["fields"]}, {"Category", "Margin %"})
        # Margin % is built from Total Sales and Total Cost
        deps = {lin["nodes"][d]["name"] for d in rl.upstream(lin, "v:Overview|v4") if lin["nodes"][d]["kind"] == "measure"}
        self.assertEqual(deps, {"Margin %", "Total Sales", "Total Cost"})
        self.assertIn("SUM", lin["nodes"]["m:Total Sales"]["expression"])
        self.assertFalse([n for n in lin["nodes"].values() if n["kind"] == "unknown"])

    def test_summaries(self):
        lin = demo_lineage()
        pages = rl.page_summary(lin).set_index("Page")
        self.assertEqual(pages.loc["Overview", "Visuals"], 4)
        self.assertEqual(pages.loc["Overview", "Measures incl. nested"], 3)
        m = rl.measure_summary(lin).set_index("Measure")
        self.assertEqual(m.loc["Total Sales", "Pages"], "Finance, Overview, Regional")
        self.assertGreater(m.loc["Total Sales", "Visuals incl. nested"], m.loc["Total Sales", "On visuals directly"])
        t = rl.table(lin)
        self.assertEqual(set(t["Kind"]) - {""}, {"Measure", "Column"})

    def test_renamed_table_resolved_from_query(self):
        mi = model_info.demo()
        vis = pd.DataFrame([{"Page Name": "P", "Visual ID": "x", "Visual Type": "card", "Hidden": "No",
                             "Field Query Name": "Sum(Old Sales.SalesAmount)"},
                            {"Page Name": "P", "Visual ID": "x", "Visual Type": "card", "Hidden": "No",
                             "Field Query Name": "Old Sales.Total Sales"}])
        fields = pd.DataFrame([["P", "x", "Sum(Old Sales.SalesAmount)", "Sales", "SalesAmount", "column"],
                               ["P", "x", "Old Sales.Total Sales", "Sales", "Total Sales", "measure"]], columns=FIELD_COLUMNS)
        mi.report = {"pages": ["P"], "visuals": vis, "fields": fields}
        lin = rl.build(mi)
        self.assertEqual({f["node"] for f in lin["visuals"]["v:P|x"]["fields"]}, {"c:Sales[SalesAmount]", "m:Total Sales"})

    def test_fallbacks_for_date_hierarchy_duplicates_and_missing(self):
        mi = model_info.demo()
        q = ["Date.Date.Variation.Date Hierarchy.Year", "Sales.Total Sales1", "Gone.Thing"]
        mi.report = {"pages": ["P"], "visuals": pd.DataFrame([{"Page Name": "P", "Visual ID": "y", "Visual Type": "table",
                                                              "Hidden": "No", "Field Query Name": x} for x in q])}
        lin = rl.build(mi)
        nodes = [f["node"] for f in lin["visuals"]["v:P|y"]["fields"]]
        self.assertEqual(nodes[:2], ["c:Date[Date]", "m:Total Sales"])
        self.assertEqual(lin["nodes"][nodes[2]]["kind"], "unknown")
        self.assertEqual(lin["nodes"][nodes[2]]["note"], "Table not found in the model")

    def test_query_field(self):
        aliases = {"s": "Sales"}
        self.assertEqual(query_field({"Measure": {"Expression": {"SourceRef": {"Source": "s"}}, "Property": "Total"}}, aliases),
                         ("Sales", "Total", "measure"))
        agg = {"Aggregation": {"Expression": {"Column": {"Expression": {"SourceRef": {"Entity": "Sales"}}, "Property": "Amt"}}, "Function": 0}}
        self.assertEqual(query_field(agg), ("Sales", "Amt", "column"))
        var = {"HierarchyLevel": {"Expression": {"Hierarchy": {"Expression": {"PropertyVariationSource": {
            "Expression": {"SourceRef": {"Source": "s"}}, "Name": "Variation", "Property": "OrderDate"}}, "Hierarchy": "Date Hierarchy"}},
            "Level": "Year"}}
        self.assertEqual(query_field(var, aliases), ("Sales", "OrderDate", "column"))
        self.assertIsNone(query_field({"Literal": {"Value": "1"}}))

    def test_page_names_with_spaces(self):
        mi = model_info.demo()
        mi.report = {"pages": ["Analysis Report "], "visuals": pd.DataFrame([{"Page Name": "Analysis Report ", "Visual ID": "z",
                     "Visual Type": "card", "Visual Title": "[No Title]", "Field Query Name": "Sales.Total Sales"}])}
        lin = rl.build(mi)
        self.assertEqual(lin["pages"], [{"name": "Analysis Report", "visuals": ["v:Analysis Report|z"]}])
        self.assertEqual(lin["visuals"]["v:Analysis Report|z"]["label"], "card · Total Sales")

    def test_column_wins_over_same_named_measure(self):
        mi = model_info.demo()
        mi.measures.append({"table": "Budget", "name": "SalesAmount", "expression": "1", "format": "", "hidden": False,
                            "folder": "", "description": ""})
        mi.report = {"pages": ["P"], "visuals": pd.DataFrame([{"Page Name": "P", "Visual ID": "a", "Visual Type": "table",
                                                                "Hidden": "No", "Field Query Name": "Sum(Sales.SalesAmount)"}])}
        self.assertEqual(rl.build(mi)["visuals"]["v:P|a"]["fields"][0]["node"], "c:Sales[SalesAmount]")

    def test_filters_count_as_use(self):
        mi = model_info.demo()
        mi.report = {"pages": ["P", "Q"],
                     "visuals": pd.DataFrame([{"Page Name": "P", "Visual ID": "a", "Visual Type": "card", "Hidden": "No",
                                               "Field Query Name": "Sales.Total Sales"}]),
                     "filters": pd.DataFrame([("P", "a", "visual", "Sales", "Margin %", "measure"),
                                              ("P", "", "page", "Sales", "Total Cost", "measure"),
                                              ("", "", "report", "Sales", "Region", "column")], columns=FILTER_COLUMNS)}
        lin = rl.build(mi)
        card = lin["visuals"]["v:P|a"]["fields"]
        self.assertIn({"node": "m:Margin %", "display": "", "role": "Filter"}, card)
        box = {f["node"]: f["role"] for f in lin["visuals"]["v:P|filters"]["fields"]}
        self.assertEqual(box, {"m:Total Cost": "Page filter", "c:Sales[Region]": "Report filter"})
        self.assertIn("v:Q|filters", lin["visuals"])  # report filters apply to every page
        self.assertEqual(rl.page_summary(lin).set_index("Page").loc["P", "Visuals"], 1)

    def test_filter_fields(self):
        f = '[{"name": "x", "expression": {"Measure": {"Expression": {"SourceRef": {"Entity": "Sales"}}, "Property": "Total"}}}]'
        self.assertEqual(filter_fields(f), [("Sales", "Total", "measure")])
        pbir = {"filters": [{"field": {"Column": {"Expression": {"SourceRef": {"Entity": "Geo"}}, "Property": "Country"}}}]}
        self.assertEqual(filter_fields(pbir), [("Geo", "Country", "column")])
        self.assertEqual(filter_fields("not json"), [])

    def test_pbir_inside_pbix(self):
        """Newer PBIX files keep the report as PBIR: one JSON file per page and visual, no Report/Layout."""
        import io, json, zipfile
        from src.report import extract_report_metadata
        col = lambda t, c: {"Column": {"Expression": {"SourceRef": {"Entity": t}}, "Property": c}}
        mea = lambda t, m: {"Measure": {"Expression": {"SourceRef": {"Entity": t}}, "Property": m}}
        card = {"name": "v1", "position": {"x": 0, "y": 0, "width": 100, "height": 50},
                "visual": {"visualType": "barChart", "query": {"queryState": {
                    "Category": {"projections": [{"field": col("Product", "Category"), "queryRef": "Product.Category", "active": True}]},
                    "Y": {"projections": [{"field": mea("Sales", "Total Sales"), "queryRef": "Sales.Total Sales"}]}}}},
                "filterConfig": {"filters": [{"name": "f", "field": mea("Sales", "Margin %"), "type": "Advanced"}]}}
        group = {"name": "g1", "position": {"x": 0, "y": 0, "width": 10, "height": 10}, "visualGroup": {"displayName": "Header"}}
        page = {"name": "p1", "displayName": "Overview ", "filterConfig": {"filters": [{"name": "pf", "field": col("Date", "Year")}]}}
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Report/definition/pages/pages.json", json.dumps({"pageOrder": ["p1"]}))
            z.writestr("Report/definition/pages/p1/page.json", json.dumps(page))
            z.writestr("Report/definition/pages/p1/visuals/v1/visual.json", json.dumps(card))
            z.writestr("Report/definition/pages/p1/visuals/g1/visual.json", json.dumps(group))
            z.writestr("Report/definition/report.json", json.dumps({}))
        rd = extract_report_metadata(io.BytesIO(buf.getvalue()))
        self.assertEqual(rd["summary"]["Total Pages"], 1)
        self.assertEqual(rd["summary"]["Total Visuals"], 1)
        self.assertEqual(rd["pages"][0]["Groups"], 1)
        mi = model_info.demo()
        mi.report = model_info.report_from_layout(rd)
        lin = rl.build(mi)
        self.assertEqual([p["name"] for p in lin["pages"]], ["Overview"])
        fields = {f["node"]: f["role"] for f in lin["visuals"]["v:Overview|v1"]["fields"]}
        self.assertEqual(fields, {"c:Product[Category]": "Category", "m:Total Sales": "Y", "m:Margin %": "Filter"})
        self.assertEqual({f["node"] for f in lin["visuals"]["v:Overview|filters"]["fields"]}, {"c:Date[Year]"})

    def test_no_report(self):
        mi = model_info.demo()
        mi.report = None
        self.assertEqual(rl.build(mi)["visuals"], {})


class PageTests(unittest.TestCase):
    def test_page_with_demo(self):
        at = AppTest.from_file(str(PAGES / "report_lineage.py"), default_timeout=90)
        at.session_state["rl_src"] = "demo"
        at.run()
        self.assertEqual([e.value for e in at.exception], [])
        self.assertTrue(at.tabs)
        self.assertIn("Download report lineage (Excel)", [b.label for b in at.get("download_button")])
        at.text_input(key="rl_mq").set_value("margin").run()
        self.assertEqual([e.value for e in at.exception], [])

    def test_page_without_report(self):
        mi = model_info.demo()
        mi.report = None
        at = AppTest.from_file(str(PAGES / "report_lineage.py"), default_timeout=90)
        at.session_state["live_model"] = mi
        at.session_state["rl_src"] = "live"
        at.run()
        self.assertEqual([e.value for e in at.exception], [])
        self.assertTrue(at.info)


if __name__ == "__main__":
    unittest.main()
