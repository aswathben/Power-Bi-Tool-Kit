"""Run with: python -m unittest discover tests"""
import io
import json
import unittest
import zipfile
import zlib
from pathlib import Path
from src.migrator.dax import Unsupported
from src.migrator.validate import FAIL, PASS
from src.qlik.expr import DaxTranslator, Target, expand
from src.qlik.pipeline import migrate_qlik
from src.qlik.reader import QlikApp, QlikError, read_app
from src.qlik.qvd import QvdError, read_columns, read_header, to_parquet
from src.qlik.script import read_script
from tests.qvd_writer import write_qvd

ROOT = Path(__file__).parent.parent
SAMPLE = ROOT / "samples/qlik/Sales Analysis"


def zip_folder(folder, skip=()):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for p in folder.rglob("*"):
            if p.is_file() and not any(s in p.as_posix() for s in skip):
                z.write(p, f"{folder.name}/{p.relative_to(folder).as_posix()}")
    return buffer.getvalue()


def zip_files(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buffer.getvalue()


TABLES = {"Sales": ("Orders", "num"), "Qty": ("Orders", "num"), "Region": ("Customers", "str"),
          "Year": ("Calendar", "num"), "Customer": ("Customers", "str"), "Cost": ("Products", "num"),
          "Name": ("Customers", "str"), "OrderDate": ("Orders", "date")}


def resolve(name):
    if name == "Total Sales":
        return Target("measure", "Orders", "Total Sales")
    if name not in TABLES:
        raise Unsupported(f"field '{name}'")
    table, kind = TABLES[name]
    return Target("column", table, name, kind)


def dax(text):
    return DaxTranslator(resolve).translate(text)


class QlikDaxTests(unittest.TestCase):
    def test_translations(self):
        cases = {
            "Sum(Sales)": "SUM('Orders'[Sales])",
            "=Sum(Sales)/Count(DISTINCT Customer)": "DIVIDE(SUM('Orders'[Sales]), DISTINCTCOUNTNOBLANK('Customers'[Customer]))",
            "Sum(Sales*Qty)": "SUMX('Orders', ('Orders'[Sales] * 'Orders'[Qty]))",
            "Sum({<Region={'East','West'}>} Sales)": "CALCULATE(SUM('Orders'[Sales]), 'Customers'[Region] IN {\"East\", \"West\"})",
            "Sum({<Year={2024}, Region=>} Sales)": "CALCULATE(SUM('Orders'[Sales]), 'Calendar'[Year] = 2024, REMOVEFILTERS('Customers'[Region]))",
            "Sum({1<Year={\">=2020<=2022\"}>} Sales)": "CALCULATE(SUM('Orders'[Sales]), REMOVEFILTERS(), 'Calendar'[Year] >= 2020 && 'Calendar'[Year] <= 2022)",
            "Sum({<Region-={'East'}>} Sales)": "CALCULATE(SUM('Orders'[Sales]), KEEPFILTERS(NOT ('Customers'[Region] = \"East\")))",
            "Avg(Aggr(Sum(Sales), Customer))": "AVERAGEX(VALUES('Customers'[Customer]), CALCULATE(SUM('Orders'[Sales])))",
            "If(Sum(Sales) > 100, 'High', 'Low')": "IF((SUM('Orders'[Sales]) > 100), \"High\", \"Low\")",
            "Alt(Sum(Sales), 0)": "COALESCE(SUM('Orders'[Sales]), 0)",
            "[Total Sales] * 2": "([Total Sales] * 2)",
            "Concat(DISTINCT Region, ', ')": "CONCATENATEX(VALUES('Customers'[Region]), 'Customers'[Region], \", \")",
            "Sum({<Name={\"*Ltd*\"}>} Sales)": "CALCULATE(SUM('Orders'[Sales]), CONTAINSSTRING('Customers'[Name], \"Ltd\"))",
        }
        for formula, expected in cases.items():
            with self.subTest(formula):
                self.assertEqual(dax(formula).dax, expected)

    def test_total_and_dollar_need_review(self):
        res = dax("Sum(Sales) / Sum(TOTAL Sales)")
        self.assertEqual(res.status, "Review")
        self.assertIn("ALLSELECTED()", res.dax)
        res = dax("Sum({<Year={$(=Max(Year))}>} Sales)")
        self.assertTrue(res.dax.startswith("VAR __value1 = CALCULATE(MAX('Calendar'[Year]), ALLSELECTED())"))

    def test_number_format_is_kept(self):
        self.assertEqual(dax("Num(Sum(Sales), '#,##0.00')").format, "#,##0.00")

    def test_variables_expand(self):
        self.assertEqual(expand("Sum({<Year={$(vY)}>} $(vF(Sales)))", {"vY": "2024", "vF": "Sum($1)"}),
                         "Sum({<Year={2024}>} Sum(Sales))")
        with self.assertRaises(Unsupported):
            expand("$(vMissing)", {})

    def test_refuses_instead_of_guessing(self):
        for formula in ["RangeSum(Above(Sum(Sales), 0, 3))", "Sum(Sales*Cost)", "Rank(Sum(Sales))",
                        "Sum({BM01} Sales)", "Sum({<Region+={'East'}>} Sales)", "Sum(Sales", "Sum(Sum(Sales))",
                        "Sum({<Region=P(Name)>} Sales)", "Mode(Region)", "Sum({$<Region={'A'}>*<Year={1}>} Sales)"]:
            with self.subTest(formula), self.assertRaises(Unsupported):
                dax(formula)


class QlikScriptTests(unittest.TestCase):
    def script(self, text, **kw):
        return read_script(QlikApp("Test", script=text, **kw))

    def test_inline_and_where(self):
        out = self.script("""
SET vMin = 2;
T: LOAD * INLINE [
Id, Name
1, A
2, B
3, C
] WHERE Id >= $(vMin);
""")
        t = out.tables[0]
        self.assertEqual((t.name, t.columns, t.unique), ("T", ["Id", "Name"], {"Id", "Name"}))
        self.assertIn("Table.SelectRows", t.text())
        self.assertIn("([Id]) >= (2)", t.text())

    def test_preceding_load_concatenate_and_rename(self):
        out = self.script("""
LIB CONNECT TO 'Warehouse';
Sales:
LOAD *, Amount * 2 as Double;
SQL SELECT Id, Amount FROM dbo.Sales;
Concatenate (Sales) LOAD Id, Amount, 0 as Double INLINE [
Id, Amount
9, 1
];
RENAME FIELD Amount TO Value;
""", connections={"Warehouse": {"connectionstring": "Provider=MSOLEDBSQL;Data Source=sql01;Initial Catalog=DW", "type": "OLEDB"}})
        t = out.tables[0]
        self.assertEqual(t.columns, ["Id", "Value", "Double"])
        text = t.text()
        self.assertIn('Sql.Database("sql01", "DW", [Query="SELECT Id, Amount FROM dbo.Sales"])', text)
        self.assertIn("Table.Combine", text)
        self.assertIn('{"Amount", "Value"}', text)

    def test_unsupported_statements_are_reported(self):
        out = self.script("""
Section Access;
LOAD * INLINE [
ACCESS, USERID
ADMIN, A
];
Section Application;
T: Crosstable(Month, Sales) LOAD * FROM [lib://Data/x.csv] (txt, embedded labels);
FOR i = 1 to 3
NEXT i
""")
        self.assertIn("Section Access", out.section_access)
        self.assertEqual([t.name for t in out.security()], ["Section Access"])
        self.assertTrue(any(f[2] == "Manual" and "CROSSTABLE" in f[4] for f in out.findings))
        self.assertTrue(any(f[1].startswith("FOR") for f in out.findings))
        self.assertEqual(out.live(), [])

    def test_qvd_becomes_empty_manual_table(self):
        out = self.script("Hist: LOAD Id, Amount FROM [lib://Data/hist.qvd] (qvd);")
        t = out.tables[0]
        self.assertTrue(t.empty)
        self.assertEqual(t.status, "Manual")


class QlikPipelineTests(unittest.TestCase):
    def test_sample_passes_all_checks(self):
        m = migrate_qlik(zip_folder(SAMPLE), "Sales Analysis.zip")
        self.assertEqual([c.name for c in m.checks if c.result == FAIL], [])
        self.assertEqual(m.plan.source_tool, "Qlik Sense")
        statuses = {f.status for f in m.plan.findings}
        self.assertEqual(statuses, {"Automated", "Review", "Manual"})
        files = m.files
        model = "Sales Analysis.SemanticModel/definition/"
        self.assertIn("relationship", files[model + "relationships.tmdl"])
        self.assertIn("CALENDAR(MIN('Orders'[OrderDate])", files[model + "tables/MasterCalendar.tmdl"])
        self.assertIn("hierarchy Calendar", files[model + "tables/MasterCalendar.tmdl"])
        orders = files[model + "tables/Orders.tmdl"]
        # Types are set before the WHERE clause and arithmetic run
        self.assertLess(orders.index("Typed source"), orders.index("Filtered rows"))
        self.assertIn("measure 'Gross Margin' = BLANK()", orders)

    def test_output_is_repeatable(self):
        data = zip_folder(SAMPLE)
        self.assertEqual(migrate_qlik(data, "a.zip").files, migrate_qlik(data, "a.zip").files)

    def test_without_data_files_still_valid(self):
        m = migrate_qlik(zip_folder(SAMPLE, skip=("/data/",)), "Sales Analysis.zip")
        self.assertEqual([c.name for c in m.checks if c.result == FAIL], [])

    def test_override_replaces_placeholder(self):
        key = "Master measure / Gross Margin"
        m = migrate_qlik(zip_folder(SAMPLE), "s.zip", overrides={key: "[Total Sales] - 1"})
        f = next(f for f in m.plan.findings if f.key == key)
        self.assertEqual(f.status, "Automated")
        self.assertIn("[Gross Margin] = [Total Sales] - 1", f.result)
        self.assertTrue(all(c.result != FAIL for c in m.checks))

    def test_script_only(self):
        m = migrate_qlik((SAMPLE / "script.qvs").read_bytes(), "script.qvs")
        self.assertTrue(all(c.result != FAIL for c in m.checks), [c.problems for c in m.checks])
        self.assertTrue(any(t.name == "Orders" for t in m.plan.model.tables))

    def test_qvf_script_is_recovered(self):
        script = json.dumps({"qScript": "T:\nLOAD * INLINE [\nA, B\n1, x\n];"}).encode() + b"\x00"
        blob = b"\xff\xff\x01\x00" + b"\x00" * 60 + zlib.compress(script) + b"\x00" * 10 + \
            zlib.compress(json.dumps({"qTitle": "From QVF"}).encode() + b"\x00")
        app = read_app(blob, "x.qvf")
        self.assertEqual((app.name, app.kind), ("From QVF", "qvf"))
        m = migrate_qlik(blob, "x.qvf")
        self.assertTrue(all(c.result != FAIL for c in m.checks))
        with self.assertRaises(QlikError):
            read_app(b"not a qvf", "y.qvf")

    def test_corectl_layout(self):
        files = {
            "app/corectl.yml": "script: script.qvs\n",
            "app/script.qvs": "Data:\nLOAD * INLINE [\nabcs, xyz, numbers\na, x, 1\nb, y, 2\n];",
            "app/measures.json": json.dumps([{"qInfo": {"qId": "m1", "qType": "measure"},
                                              "qMeasure": {"title": "Sum of numbers", "qDef": "Sum(numbers)"}}]),
            "app/dimensions.json": json.dumps([{"qInfo": {"qId": "d1", "qType": "dimension"}, "qDim": {"qFieldDefs": ["abcs"]}}]),
            "app/objects.json": json.dumps([{"qInfo": {"qId": "s1", "qType": "sheet"}, "qMetaDef": {"title": "Sheet 1"},
                                             "cells": [{"name": "c1", "col": 0, "row": 0, "colspan": 24, "rowspan": 12}],
                                             "qChildren": [{"qProperty": {"qInfo": {"qId": "c1", "qType": "barchart"},
                                                                          "visualization": "barchart", "qHyperCubeDef": {
                                                 "qDimensions": [{"qLibraryId": "d1"}], "qMeasures": [{"qLibraryId": "m1"}]}}}]}]),
        }
        m = migrate_qlik(zip_files(files), "app.zip")
        self.assertTrue(all(c.result == PASS for c in m.checks), [c.problems for c in m.checks])
        visual = next(v for p in m.plan.pages for v in p.visuals)
        self.assertEqual(visual.type, "columnChart")
        self.assertEqual([r.name for r in visual.roles["Y"]], ["Sum of numbers"])

    def test_synthetic_key_and_loop_are_flagged(self):
        script = """
A: LOAD * INLINE [
K1, K2, X
1, 1, 1
];
B: LOAD * INLINE [
K1, K2, Y
1, 1, 2
];
C: LOAD * INLINE [
P, Q
1, 2
];
D: LOAD * INLINE [
P, R
1, 3
];
E: LOAD * INLINE [
Q, R
2, 3
];
"""
        m = migrate_qlik(script.encode(), "loops.qvs")
        rel = [f for f in m.plan.findings if f.area == "Relationship"]
        self.assertTrue(any("synthetic key" in f.note for f in rel))
        self.assertTrue(any("loop" in f.note for f in rel))
        self.assertTrue(all(c.result != FAIL for c in m.checks))

    def test_bad_inputs(self):
        for data, name in [(b"hello", "x.zip"), (b"", "x.pbix"), (zip_files({"readme.md": "x"}), "x.zip")]:
            with self.subTest(name), self.assertRaises(QlikError):
                read_app(data, name)


class QvdTests(unittest.TestCase):
    def test_round_trip_with_nulls_and_types(self):
        from datetime import date
        cols = {"Id": [1, 2, 3, 4], "Name": ["a", None, "c", "a"], "When": [date(2024, 1, 1), date(2024, 2, 29), None, date(2023, 12, 31)],
                "Price": [1.5, 2.25, 1.5, None], "Constant": ["x", "x", "x", "x"]}
        data = write_qvd("T", cols)
        out, header = read_columns(data)
        self.assertEqual(header.columns, list(cols))
        self.assertEqual([f.kind for f in header.fields], ["num", "str", "date", "num", "str"])
        self.assertEqual(header.unique, {"Id"})
        self.assertEqual(list(out["Name"]), ["a", None, "c", "a"])
        self.assertEqual(list(out["Price"]), [1.5, 2.25, 1.5, None])
        self.assertEqual(list(out["Constant"]), ["x"] * 4)
        import pyarrow.parquet as pq
        table = pq.read_table(io.BytesIO(to_parquet(data)[0]))
        self.assertEqual(table.column("When").to_pylist(), [date(2024, 1, 1), date(2024, 2, 29), None, date(2023, 12, 31)])
        self.assertEqual(str(table.schema.field("Price").type), "double")

    def test_damaged_files_are_refused(self):
        data = write_qvd("T", {"A": list(range(100))})
        for bad in [b"hello", data[:-50], data.replace(b"<NoOfSymbols>100", b"<NoOfSymbols>101")]:
            with self.subTest(len(bad)), self.assertRaises(QvdError):
                read_columns(bad)

    def test_script_reads_shipped_qvd(self):
        qvd = write_qvd("Hist", {"Id": [1, 2], "Amount": [10.0, 20.5]})
        out = read_script(QlikApp("T", script="Hist: LOAD * FROM [lib://Data/hist.qvd] (qvd);", data_files={"hist.qvd": qvd}))
        t = out.tables[0]
        self.assertFalse(t.empty)
        self.assertEqual((t.columns, t.kinds), (["Id", "Amount"], {"Id": "num", "Amount": "num"}))
        self.assertIn('Parquet.Document(File.Contents(DataFolder & "hist.parquet"))', t.text())
        self.assertIn("hist.parquet", out.converted)

    def test_separately_uploaded_qvd_is_used(self):
        qvd = (SAMPLE / "data" / "OrdersArchive.qvd").read_bytes()
        m = migrate_qlik((SAMPLE / "script.qvs").read_bytes(), "script.qvs", extra_files=[("OrdersArchive.qvd", qvd)])
        self.assertIn("Converted data/OrdersArchive.parquet", m.files)
        self.assertIsInstance(m.files["Converted data/OrdersArchive.parquet"], bytes)
        self.assertTrue(all(c.result != FAIL for c in m.checks))


class SectionAccessTests(unittest.TestCase):
    def test_sample_roles(self):
        m = migrate_qlik(zip_folder(SAMPLE), "Sales Analysis.zip")
        roles = {r.name: r for r in m.plan.model.roles}
        self.assertEqual(set(roles), {"Section access", "Group Sales Americas", "Group Sales APAC"})
        dynamic = roles["Section access"]
        self.assertIn("USERPRINCIPALNAME()", dynamic.dax)
        self.assertEqual([t for t, _ in dynamic.extra], ["Targets"])
        self.assertIn("'Targets'[Region] IN __values1", dynamic.extra[0][1])
        self.assertEqual(roles["Group Sales APAC"].dax, "'Targets'[Region] IN {\"Asia Pacific\"}")
        files = m.files
        text = files["Sales Analysis.SemanticModel/definition/roles/Section access.tmdl"]
        self.assertIn("tablePermission Targets =", text)
        hidden = files["Sales Analysis.SemanticModel/definition/tables/Section Access.tmdl"]
        self.assertIn("isHidden", hidden)
        self.assertNotIn("Section Access", files["Sales Analysis.SemanticModel/definition/relationships.tmdl"])
        self.assertTrue(all(c.result == PASS for c in m.checks if c.name.startswith("DAX")))

    def test_problems_are_reported(self):
        script = """Section Access;
LOAD * INLINE [
ACCESS, NTNAME, COUNTRY, OMIT
USER, CORP\\ANN, FR, Salary
];
Section Application;
Data: LOAD * INLINE [
Region, Sales
EU, 1
];
"""
        m = migrate_qlik(script.encode(), "x.qvs")
        sec = [f for f in m.plan.findings if f.area == "Security"]
        self.assertEqual(len(sec), 1)
        self.assertEqual(sec[0].status, "Manual")
        self.assertIn("'COUNTRY' has no matching field", sec[0].note)
        self.assertEqual(m.plan.model.roles, [])


if __name__ == "__main__":
    unittest.main()
