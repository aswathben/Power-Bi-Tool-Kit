"""Developer toolbox: where used, rename impact, handover gaps, DAX query."""
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

from src import dev_tools as dt
from src import model_info

PAGE = Path(__file__).parent.parent / "app_pages" / "dev_toolbox.py"


def uses_of(mi, key):
    u = dt.usage(mi)
    return set(zip(u[u["Key"] == key]["Used in"], u[u["Key"] == key]["Where"]))


class UsageTests(unittest.TestCase):
    def setUp(self):
        self.mi = model_info.demo()

    def test_measure_used_in_dax_and_visuals(self):
        found = uses_of(self.mi, ("m", "Total Sales"))
        self.assertIn(("Measure", "[Margin %]"), found)
        self.assertTrue(any(u == "Visual" and w.startswith("Overview · ") for u, w in found))

    def test_column_used_in_relationship_and_rls(self):
        self.assertIn(("Relationship", "Sales[OrderDate] → Date[Date]"), uses_of(self.mi, ("c", "Sales", "OrderDate")))
        self.assertIn(("Row-level security", "Region managers · Region"), uses_of(self.mi, ("c", "Region", "Region")))

    def test_comments_and_strings_are_not_references(self):
        self.mi.measures.append({"table": "Sales", "name": "Note", "expression": '"[Total Cost]" // [Orders]\n0',
                                 "format": "", "hidden": False, "folder": "", "description": ""})
        self.assertNotIn(("Measure", "[Note]"), uses_of(self.mi, ("m", "Total Cost")))
        self.assertNotIn(("Measure", "[Note]"), uses_of(self.mi, ("m", "Orders")))

    def test_counts_include_unused(self):
        counts = dt.usage_counts(self.mi).set_index("Object")
        self.assertEqual(len(counts), len(dt.objects(self.mi)))
        self.assertGreater(counts.loc["[Total Sales]", "In DAX"], 3)
        self.assertEqual(counts.loc["Date[Week]", "Total"], 0)


class RenameTests(unittest.TestCase):
    def setUp(self):
        self.mi = model_info.demo()

    def test_preview_rewrites_only_the_target(self):
        p = dt.rename_preview(self.mi, ("m", "Total Sales"), "Revenue").set_index("Where")
        self.assertEqual(p.loc["[Margin %]", "After"], "( [Revenue] - [Total Cost] ) / [Revenue]")
        self.assertEqual(p.loc["[Margin %]", "References"], 2)

    def test_column_rename_keeps_table_and_escapes(self):
        p = dt.rename_preview(self.mi, ("c", "Sales", "SalesAmount"), "Amount ]x")
        self.assertIn("Sales[Amount ]]x]", p.iloc[0]["After"])

    def test_name_clash(self):
        self.assertIn("already exists", dt.name_clash(self.mi, ("m", "Total Sales"), "total cost"))
        self.assertIn("already has a column", dt.name_clash(self.mi, ("c", "Sales", "Cost"), "QUANTITY"))
        self.assertEqual(dt.name_clash(self.mi, ("m", "Total Sales"), "Total Sales"), "That is the current name.")
        self.assertIsNone(dt.name_clash(self.mi, ("m", "Total Sales"), "Revenue"))


class OtherTests(unittest.TestCase):
    def test_handover_lists_missing(self):
        mi = model_info.demo()
        gaps = dt.handover(mi).set_index("Measure")
        self.assertEqual(len(gaps), len(mi.measures))
        self.assertIn("Description", gaps.loc["Total Budget", "Missing"])
        self.assertNotIn("Format string", gaps.loc["Total Budget", "Missing"])

    def test_dax_query(self):
        mi = model_info.demo()
        q = dt.dax_query(mi, "Margin %", [("Date", "Year")])
        self.assertTrue(q.startswith("DEFINE\n    MEASURE 'Sales'[Margin %] =\n        ( [Total Sales]"))
        self.assertIn("SUMMARIZECOLUMNS (\n        'Date'[Year],\n        \"Margin %\", [Margin %]\n    )", q)
        self.assertIn('ROW ( "Total Sales", [Total Sales] )', dt.dax_query(mi, "Total Sales"))


class PageTests(unittest.TestCase):
    def test_page_with_demo(self):
        at = AppTest.from_file(str(PAGE), default_timeout=90)
        at.session_state["dev_src"] = "demo"
        at.run()
        self.assertEqual([e.value for e in at.exception], [])
        self.assertEqual(len(at.tabs), 4)
        at.text_input[0].set_value("Total Cost").run()
        self.assertIn("already exists", at.warning[0].value)
        at.multiselect[0].select(("Date", "Year")).run()
        self.assertIn("SUMMARIZECOLUMNS", at.code[0].value)
        self.assertEqual([e.value for e in at.exception], [])

    def test_page_without_report(self):
        mi = model_info.demo()
        mi.report = None
        at = AppTest.from_file(str(PAGE), default_timeout=90)
        at.session_state["live_model"] = mi
        at.session_state["dev_src"] = "live"
        at.run()
        self.assertEqual([e.value for e in at.exception], [])


if __name__ == "__main__":
    unittest.main()
