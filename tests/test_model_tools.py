"""Model loading, health check, fixes, PBIP conversion, compare and docs."""
import base64
import json
import unittest

from src import compare, docs, fixes, health, pbip
from src.dax import references, userelationship_pairs
from src.model_info import demo, from_definition, from_tmdl, report_from_definition, to_diagram_data


def part(path, text):
    return {"path": path, "payload": base64.b64encode(text.encode()).decode(), "payloadType": "InlineBase64"}


TMDL_SALES = """table Sales
\tlineageTag: abc

\tmeasure 'Total Sales' = SUM(Sales[Amount])
\t\tformatString: #,0
\t\tdisplayFolder: Core

\tmeasure Margin =
\t\t\tVAR x = [Total Sales]
\t\t\tRETURN x * 0.1

\tcolumn Amount
\t\tdataType: double
\t\tisHidden
\t\tsourceColumn: Amount

\tcolumn 'Product Key'
\t\tdataType: int64
\t\tsourceColumn: ProductKey

\tcolumn Double = Sales[Amount] * 2
\t\tdataType: double
"""
TMDL_PRODUCT = "table Product\n\n\tcolumn 'Product Key'\n\t\tdataType: int64\n\n\tcolumn Name\n\t\tdataType: string\n"
TMDL_CALC = "table Dates\n\n\tcolumn Date\n\t\tdataType: dateTime\n\n\tpartition Dates = calculated\n\t\tmode: import\n\t\tsource =\n\t\t\t\tCALENDARAUTO()\n"
TMDL_RELS = ("relationship 1a\n\tfromColumn: Sales.'Product Key'\n\ttoColumn: Product.'Product Key'\n\n"
             "relationship 2b\n\tisActive: false\n\tcrossFilteringBehavior: bothDirections\n\tfromColumn: Sales.Amount\n\ttoColumn: Product.Name\n")
TMDL_ROLE = "role Managers\n\tmodelPermission: read\n\n\ttablePermission Product = [Name] = \"A\"\n"


class ModelInfoTests(unittest.TestCase):
    def test_demo_counts(self):
        c = demo().counts()
        self.assertEqual((c["tables"], c["measures"], c["relationships"], c["auto_date_tables"]), (9, 10, 11, 1))
        self.assertEqual(c["pages"], 3)

    def test_tmdl_definition(self):
        d = {"definition": {"parts": [part("definition/tables/Sales.tmdl", TMDL_SALES), part("definition/tables/Product.tmdl", TMDL_PRODUCT),
                                      part("definition/tables/Dates.tmdl", TMDL_CALC), part("definition/relationships.tmdl", TMDL_RELS),
                                      part("definition/roles/Managers.tmdl", TMDL_ROLE)]}}
        mi = from_definition(d, "x")
        self.assertEqual(sorted(mi.tables), ["Dates", "Product", "Sales"])
        cols = {c["name"]: c for c in mi.tables["Sales"]["columns"]}
        self.assertTrue(cols["Amount"]["hidden"])
        self.assertEqual(cols["Double"]["expression"], "Sales[Amount] * 2")
        m = {m["name"]: m for m in mi.measures}
        self.assertEqual(m["Total Sales"]["format"], "#,0")
        self.assertEqual(m["Margin"]["expression"], "VAR x = [Total Sales]\nRETURN x * 0.1")
        self.assertEqual(m["Margin"]["format"], "")  # missing format string reads as empty, so the health check flags it
        self.assertEqual(mi.tables["Dates"]["expression"], "CALENDARAUTO()")
        r = mi.relationships
        self.assertEqual((r[0]["from_column"], r[0]["to_column"]), ("Product Key", "Product Key"))
        self.assertFalse(r[1]["active"])
        self.assertEqual(r[1]["cross_filter"], "Both")
        self.assertEqual(mi.rls, [{"role": "Managers", "table": "Product", "filter": '[Name] = "A"'}])
        self.assertIn("definition/tables/Sales.tmdl", mi.source_files)

    def test_tmsl_definition(self):
        bim = {"model": {"tables": [{"name": "T", "columns": [{"name": "A", "dataType": "int64"},
                                                              {"name": "B", "type": "calculated", "expression": ["[A]", "*2"]}],
                                     "measures": [{"name": "M", "expression": "SUM(T[A])", "formatString": "0"}],
                                     "partitions": [{"source": {"type": "m", "expression": ["let", " x = 1", "in x"]}}]}],
                         "relationships": [{"fromTable": "T", "fromColumn": "A", "toTable": "T", "toColumn": "B",
                                            "crossFilteringBehavior": "bothDirections", "isActive": False}]}}
        mi = from_definition({"definition": {"parts": [part("model.bim", json.dumps(bim))]}}, "y")
        self.assertEqual(mi.tables["T"]["columns"][1]["expression"], "[A]\n*2")
        self.assertEqual(mi.partitions["T"], "let\n x = 1\nin x")
        self.assertEqual(mi.relationships[0]["cross_filter"], "Both")

    def test_pbir_report_definition(self):
        d = {"definition": {"parts": [
            part("definition/pages/p1/page.json", json.dumps({"displayName": "Overview"})),
            part("definition/pages/p1/visuals/v1/visual.json", json.dumps(
                {"visual": {"visualType": "card", "query": {"queryState": {"Values": {"projections": [{"queryRef": "Sales.Total"}]}}}}}))]}}
        rep = report_from_definition(d)
        self.assertEqual(rep["pages"], ["Overview"])
        self.assertEqual(rep["visuals"].iloc[0]["Field Query Name"], "Sales.Total")

    def test_diagram_data_hides_auto_dates(self):
        mi = demo()
        names = {t["name"] for t in to_diagram_data(mi)["tables"]}
        self.assertNotIn("LocalDateTable_8a1f", names)
        self.assertIn("LocalDateTable_8a1f", {t["name"] for t in to_diagram_data(mi, include_auto_dates=True)["tables"]})


class DaxRefTests(unittest.TestCase):
    def test_references_ignore_strings_and_comments(self):
        q, bare = references("SUM('My Table'[Amt]) + [Total] // [Ignored]\n + \"[NotARef]\" + T[c]")
        self.assertEqual(q, {("My Table", "Amt"), ("T", "c")})
        self.assertEqual(bare, {"Total"})

    def test_userelationship(self):
        self.assertEqual(userelationship_pairs("CALCULATE([x], USERELATIONSHIP(Sales[Ship], 'Date'[Date]))"),
                         [(("Sales", "Ship"), ("Date", "Date"))])


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.mi = demo()
        self.f = health.run(self.mi)

    def test_expected_rules(self):
        rules = set(self.f["Rule"])
        for r in ["Many-to-many relationship", "Two-way filter", "Auto date/time tables", "Hidden slicer",
                  "No format string", "Division with /", "IFERROR / ISERROR", "Suspect field", "Possibly unused column"]:
            self.assertIn(r, rules)
        # ShipDate's inactive relationship is used by USERELATIONSHIP, so it must not be flagged
        self.assertNotIn("Unused inactive relationship", rules)

    def test_score(self):
        self.assertEqual(health.score(self.f), (53, "D"))
        self.assertEqual(health.score(self.f.iloc[0:0]), (100, "A"))

    def test_hidden_columns_not_unused(self):
        self.mi.tables["Customer"]["columns"][1]["hidden"] = True  # Customer Name
        objs = set(health.run(self.mi)["Object"])
        self.assertNotIn("Customer[Customer Name]", objs)


class PbipTests(unittest.TestCase):
    def setUp(self):
        self.mi = demo()
        self.files = pbip.build_project(self.mi)

    def test_project_structure(self):
        root = "Sales model (demo)"
        for p in [f"{root}.pbip", f"{root}.Report/definition.pbir", f"{root}.SemanticModel/definition.pbism",
                  f"{root}.SemanticModel/definition/model.tmdl", f"{root}.SemanticModel/definition/relationships.tmdl",
                  f"{root}.Report/definition/pages/pages.json", f"{root}.Report/definition/report.json"]:
            self.assertIn(p, self.files)
        self.assertEqual(sum(p.endswith("visual.json") for p in self.files), 8)

    def test_every_file_is_valid(self):
        problems = [(p, m) for p, t in self.files.items() if "BaseThemes" not in p
                    for lvl, m in pbip.check_file(p, t) if lvl != "ok"]
        self.assertEqual(problems, [])

    def test_tmdl_round_trip(self):
        tm = {p.split("/definition/", 1)[1]: t for p, t in self.files.items() if p.endswith(".tmdl")}
        back = from_tmdl(tm, "x")
        c, o = back.counts(), self.mi.counts()
        self.assertEqual((c["tables"], c["columns"], c["measures"], c["relationships"]),
                         (o["tables"], o["columns"], o["measures"], o["relationships"]))
        self.assertEqual(pbip.summarize_tmdl(self.files)[1], [])

    def test_legacy_layout_to_pbir(self):
        cfg = {"name": "abc", "layouts": [{"position": {"x": 1, "y": 2, "z": 0, "width": 300, "height": 200}}],
               "singleVisual": {"visualType": "card", "projections": {"Values": [{"queryRef": "Sum(Sales.Amount)"}]},
                                "prototypeQuery": {"Version": 2, "From": [{"Name": "s", "Entity": "Sales", "Type": 0}],
                                                   "Select": [{"Aggregation": {"Expression": {"Column": {"Expression": {"SourceRef": {"Source": "s"}},
                                                                                                         "Property": "Amount"}}, "Function": 0},
                                                               "Name": "Sum(Sales.Amount)"}]}}}
        layout = {"sections": [{"name": "p1", "displayName": "Page 1", "width": 1280, "height": 720,
                                "visualContainers": [{"id": 7, "config": json.dumps(cfg)}]}]}
        out = pbip.report_from_layout(layout)
        v = json.loads(out["definition/pages/p1/visuals/abc/visual.json"])
        field = v["visual"]["query"]["queryState"]["Values"]["projections"][0]["field"]
        self.assertEqual(field["Aggregation"]["Expression"]["Column"]["Expression"]["SourceRef"], {"Entity": "Sales"})
        self.assertEqual(v["position"]["width"], 300)
        self.assertEqual([lvl for p, t in out.items() if "BaseThemes" not in p for lvl, _ in pbip.check_file(p, t) if lvl != "ok"], [])

    def test_zip_round_trip(self):
        back = pbip.project_from_zip(pbip.to_zip(self.files, "MyProject"))
        self.assertEqual(set(back), set(self.files))

    def test_check_file_reports_bad_json(self):
        self.assertEqual(pbip.check_file("x/visual.json", "{bad")[0][0], "error")
        self.assertEqual(pbip.check_file("t.tmdl", "table T\n  column A")[0][0], "warning")


class FixTests(unittest.TestCase):
    def setUp(self):
        self.mi = demo()
        self.files = pbip.build_project(self.mi, include_auto_dates=True, prefer_tmdl=True)
        self.findings = health.run(self.mi)

    def after_score(self, out):
        tm = {p.split("/definition/", 1)[1]: t for p, t in out.items() if p.endswith(".tmdl")}
        m2 = from_tmdl(tm, "fixed")
        m2.report = self.mi.report
        return health.score(health.run(m2))[0]

    def test_safe_defaults_raise_score(self):
        plan = fixes.plan(self.findings, self.mi)
        safe = [f for f in plan if f.default]
        self.assertTrue(all(f.impact in (fixes.SAFE, fixes.REVIEW) for f in safe))
        out, log = fixes.apply(self.files, safe)
        self.assertTrue(all(l["Result"] == "Done" for l in log), log)
        self.assertGreater(self.after_score(out), 53)
        self.assertEqual([m for p, t in out.items() if "BaseThemes" not in p for lvl, m in pbip.check_file(p, t) if lvl != "ok"], [])

    def test_untouched_files_stay_identical(self):
        plan = [f for f in fixes.plan(self.findings, self.mi) if f.kind == "format"]
        out, _ = fixes.apply(self.files, plan)
        changed = {p for p in out if out[p] != self.files.get(p)}
        self.assertTrue(changed)
        self.assertTrue(all(p.endswith((".tmdl")) for p in changed))
        self.assertIn("formatString: #,0.00", out["Sales model (demo).SemanticModel/definition/tables/Budget.tmdl"])

    def test_two_way_and_auto_dates(self):
        plan = [f for f in fixes.plan(self.findings, self.mi) if f.kind in ("two_way", "auto_dates")]
        out, log = fixes.apply(self.files, plan)
        rels = out["Sales model (demo).SemanticModel/definition/relationships.tmdl"]
        self.assertNotIn("bothDirections", rels)
        self.assertNotIn("LocalDateTable", rels)
        self.assertFalse(any("LocalDateTable" in p for p in out))
        self.assertIn("__PBI_TimeIntelligenceEnabled = 0", out["Sales model (demo).SemanticModel/definition/model.tmdl"])

    def test_unhide_slicer(self):
        plan = [f for f in fixes.plan(self.findings, self.mi) if f.kind == "unhide"]
        out, log = fixes.apply(self.files, plan)
        self.assertEqual(log[0]["Result"], "Done")
        v = next(json.loads(t) for p, t in out.items() if p.endswith("/v3/visual.json"))
        self.assertNotIn("isHidden", v)

    def test_divide_rewrite(self):
        self.assertEqual(fixes.divide_rewrite("[A] / [B]"), "DIVIDE ( [A], [B] )")
        self.assertEqual(fixes.divide_rewrite("IFERROR([A] / [B], 0)"), "DIVIDE ( [A], [B], 0 )")
        self.assertEqual(fixes.divide_rewrite("VAR x = 1 RETURN [A] / x"), "VAR x = 1 RETURN\nDIVIDE ( [A], x )")
        self.assertIsNone(fixes.divide_rewrite("[A] / [B] + 1"))  # not a simple shape: leave it alone

    def test_column_used_by_sort_is_not_removed(self):
        p = "Sales model (demo).SemanticModel/definition/tables/Date.tmdl"
        files = dict(self.files)
        files[p] = files[p].replace("\tcolumn 'Month Name'\n", "\tcolumn 'Month Name'\n\t\tsortByColumn: Month\n")
        ok, msg = fixes.fix_remove_child(files, "Date", "column", "Month")
        self.assertFalse(ok)
        self.assertIn("sorts by it", msg)


class CompareAndDocsTests(unittest.TestCase):
    def test_compare_demo_pair(self):
        a = demo()
        s = compare.summary(compare.compare(a, compare.demo_changed(a))).set_index("Area")
        self.assertEqual(s.loc["Measures"].tolist(), [1, 1, 2])
        self.assertEqual(s.loc["Tables"].tolist(), [1, 0, 0])
        self.assertEqual(s.loc["Pages"].tolist(), [1, 0, 1])

    def test_docs(self):
        mi = demo()
        html = docs.build_html(mi, ["Tables", "Measures", "Relationships"])
        self.assertIn("Sales YoY %", html)
        self.assertNotIn("<script", html)
        self.assertIn("```dax", docs.build_markdown(mi, ["Measures"]))
        self.assertGreater(len(docs.build_excel(mi)), 1000)

    def test_docs_escape_names(self):
        mi = demo()
        mi.measures[0]["name"] = "<b>x</b>"
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", docs.build_html(mi, ["Measures"]))


if __name__ == "__main__":
    unittest.main()
