"""Run with: python -m unittest discover tests"""
import io
import json
import unittest
import zipfile
from pathlib import Path
from src.migrator.dax import Target, Translator, Unsupported
from src.migrator.package import excel_report, to_zip
from src.migrator.parser import WorkbookError, parse_workbook
from src.migrator.pipeline import migrate
from src.migrator.validate import FAIL, PASS, validate

ROOT = Path(__file__).parent.parent
FEATURES = ROOT / "tests/fixtures/features.twb"
SAMPLES = sorted((ROOT / "samples/tableau/Example_Tableau").glob("*.twb"))


def run(path, **kw):
    return migrate(path.read_bytes(), path.name, **kw)


def field(ds, name):
    if ds == "Parameters":
        return Target("param", "P", "P Value", "num", literal="5")
    kinds = {"Region": "str", "Cust": "str", "Day": "date"}
    return Target("column", "T", name, kinds.get(name, "num"))


def dax(formula):
    return Translator(field, "T").translate(formula)


class DaxTests(unittest.TestCase):
    def test_translations(self):
        cases = {
            "SUM([A])/SUM([B])": "DIVIDE(SUM('T'[A]), SUM('T'[B]))",
            "COUNTD([Cust])": "DISTINCTCOUNTNOBLANK('T'[Cust])",
            "SUM(IF [Region]='EU' THEN [A] END)": "SUMX('T', IF(('T'[Region] == \"EU\"), 'T'[A]))",
            "[Region] + '-' + [Cust]": "(('T'[Region] & \"-\") & 'T'[Cust])",
            "ZN([A])": "COALESCE('T'[A], 0)",
            "FIND([Region], 'x')": "FIND(\"x\", 'T'[Region], 1, 0)",
            "DATEADD('quarter', 2, [Day])": "EDATE('T'[Day], 3 * (2))",
            "[A] + [B] * 2": "('T'[A] + ('T'[B] * 2))",
            "AVG({FIXED [Cust]: SUM([A])})":
                "AVERAGEX(SUMMARIZE('T', 'T'[Cust]), CALCULATE(SUM('T'[A]), ALLEXCEPT('T', 'T'[Cust])))",
        }
        for formula, expected in cases.items():
            with self.subTest(formula):
                self.assertEqual(dax(formula).dax, expected)

    def test_parameter_is_live_in_measures_and_fixed_in_columns(self):
        self.assertIn("[P Value]", dax("SUM(IF [A] > [Parameters].[P] THEN 1 END)").dax)
        column = dax("[A] > [Parameters].[P]")
        self.assertEqual((column.dax, column.status), ("('T'[A] > 5)", "Review"))

    def test_refuses_instead_of_guessing(self):
        for formula in ["RUNNING_SUM(SUM([A]))", "SUM([A]) + [B]", "REGEXP_MATCH([Region], 'x')", "SUM([A]",
                        "SCRIPT_REAL('x', SUM([A]))", "LOOKUP(SUM([A]), -1)", "ISMEMBEROF('x')", "SUM([A], [B])"]:
            with self.subTest(formula), self.assertRaises(Unsupported):
                dax(formula)


class PipelineTests(unittest.TestCase):
    def test_every_layer_passes(self):
        for path in [FEATURES, *SAMPLES]:
            with self.subTest(path.name):
                bad = [(c.name, c.problems) for c in run(path).checks if c.result != PASS]
                self.assertEqual(bad, [])

    def test_feature_workbook(self):
        m = run(FEATURES)
        found = {(f.area, f.item): f for f in m.plan.findings}
        self.assertEqual(found["Calculation", "Profit Ratio"].status, "Automated")
        self.assertEqual(found["Calculation", "Moving Average"].status, "Manual")
        self.assertEqual(found["Calculation", "Uses Moving Average"].status, "Manual")
        self.assertEqual(found["Row-level security", "Is My Row"].status, "Review")
        self.assertNotIn(("Calculation", "Is My Row"), found)
        text = "\n".join(m.files.values())
        self.assertIn('Sql.Database("sql01.example.com", "Retail")', text)
        self.assertIn("tablePermission Orders = ('Orders'[RepEmail] == USERPRINCIPALNAME())", text)
        self.assertIn("fromColumn: Orders.CustomerID\n\ttoColumn: Customers.'CustomerID (Customers)'", text)

    def test_override_replaces_manual_formula(self):
        key = "Sales Model / Moving Average"
        m = run(FEATURES, overrides={key: "SUM('Orders'[Sales]) / 3"})
        status = {f.item: f.status for f in m.plan.findings if f.area == "Calculation"}
        self.assertEqual((status["Moving Average"], status["Uses Moving Average"]), ("Automated", "Automated"))
        broken = run(FEATURES, overrides={key: "SUM('Orders'[Nope])"})
        self.assertIn(FAIL, [c.result for c in broken.checks])

    def test_data_folder(self):
        m = run(next(p for p in SAMPLES if "arms" in p.name), data_folder="D:\\data")
        self.assertIn('expression DataFolder = "D:\\data\\" meta', "\n".join(m.files.values()))

    def test_output_is_repeatable(self):
        self.assertEqual(run(FEATURES).files, run(FEATURES).files)


class ValidationTests(unittest.TestCase):
    """Break good output on purpose: layer 3 must notice."""

    def broken(self, suffix, old, new):
        m = run(FEATURES)
        hits = [p for p, t in m.files.items() if p.endswith(suffix) and old in t]
        self.assertTrue(hits, f"{old} not found")
        m.files[hits[0]] = m.files[hits[0]].replace(old, new, 1)
        return {c.name: c.result for c in validate(m.files, m.plan)}

    def test_detects_damage(self):
        cases = [("visual.json", '"visualType"', '"visualKind"', "Report files match Microsoft's PBIR schemas"),
                 ("visual.json", '"Property": "Profit Ratio"', '"Property": "Gone"', "Visuals only use fields that exist"),
                 ("Orders.tmdl", "'Orders'[Profit]", "'Orders'[Gone]", "DAX refers to real tables, columns and measures"),
                 ("relationships.tmdl", "Orders.CustomerID", "Orders.Gone", "Semantic model (TMDL) is consistent"),
                 ("definition.pbir", "features.SemanticModel", "other.SemanticModel", "Project files link together")]
        for suffix, old, new, check in cases:
            with self.subTest(check):
                self.assertEqual(self.broken(suffix, old, new)[check], FAIL)


class InputTests(unittest.TestCase):
    def test_bad_files(self):
        for name, data in {"a.twb": b"not xml", "b.twb": b"<other/>", "c.twbx": b"not a zip", "d.twb": b"\xff\x00",
                           "e.twb": b'<!DOCTYPE x [<!ENTITY a "b">]><workbook/>'}.items():
            with self.subTest(name), self.assertRaises(WorkbookError):
                parse_workbook(data, name)

    def test_twbx(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("features.twb", FEATURES.read_bytes())
            z.writestr("Data/orders.csv", "a,b")
        wb = parse_workbook(buffer.getvalue(), "features.twbx")
        self.assertEqual((len(wb.worksheets), wb.packaged_files), (2, ["Data/orders.csv"]))

    def test_empty_workbook(self):
        m = migrate(b"<workbook/>", "empty.twb")
        self.assertEqual({c.result for c in m.checks}, {PASS})

    def test_downloads(self):
        m = run(FEATURES)
        with zipfile.ZipFile(io.BytesIO(to_zip({"features": m.files}))) as z:
            self.assertIn("features.pbip", z.namelist())
            json.loads(z.read("features.pbip"))
        self.assertTrue(excel_report([m.plan], {"features": m.checks}).startswith(b"PK"))


if __name__ == "__main__":
    unittest.main()
