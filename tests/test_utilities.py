"""DAX and SQL utilities."""
import unittest

from sqlglot.errors import ParseError

from src.dax_tools import Style, explain_dax, format_dax, split_header
from src.sql_tools import explain_sql, format_sql


class DaxFormatterTests(unittest.TestCase):
    def test_measure_with_variables(self):
        out = format_dax("Sales YoY % = var prev = calculate([Total Sales], sameperiodlastyear('Date'[Date])) "
                         "return divide([Total Sales]-prev, prev)")
        self.assertEqual(out, "Sales YoY % =\n"
                              "    VAR prev = CALCULATE ( [Total Sales], SAMEPERIODLASTYEAR ( 'Date'[Date] ) )\n"
                              "    RETURN\n"
                              "        DIVIDE ( [Total Sales] - prev, prev )")

    def test_long_call_breaks_arguments(self):
        out = format_dax("calculate([Total Sales], filter(all('Date'), 'Date'[Date] <= max('Date'[Date])), "
                         "keepfilters(Product[Colour] in {\"Red\",\"Blue\"}))")
        self.assertTrue(out.startswith("CALCULATE (\n    [Total Sales],\n"))
        self.assertIn('KEEPFILTERS ( Product[Colour] IN { "Red", "Blue" } )', out)
        self.assertTrue(out.endswith("\n)"))

    def test_formatting_is_stable(self):
        src = "Margin = SUMX(FILTER(Sales, Sales[Qty] > 0), Sales[Qty] * (Sales[Price] - RELATED(Product[Cost])))"
        once = format_dax(src)
        self.assertEqual(format_dax(once), once)

    def test_compact_style_and_unary_minus(self):
        self.assertEqual(format_dax("sum(x[a])", Style(space_paren=False)), "SUM(x[a])")
        self.assertEqual(format_dax("-1 * [x]"), "-1 * [x]")

    def test_broken_input_does_not_crash(self):
        self.assertIsInstance(format_dax("SUM(  ((( broken"), str)
        self.assertIsInstance(explain_dax("SUM(  ((( broken"), dict)

    def test_header_split(self):
        self.assertEqual(split_header("Total := SUM(T[a])"), ("Total", "SUM(T[a])"))
        self.assertEqual(split_header("SUM(T[a])")[0], None)
        self.assertEqual(split_header("VAR x = 1 RETURN x")[0], None)


class DaxExplainTests(unittest.TestCase):
    def test_summary_and_refs(self):
        e = explain_dax("YoY = VAR prev = CALCULATE([Total Sales], SAMEPERIODLASTYEAR('Date'[Date])) RETURN DIVIDE([Total Sales] - prev, prev)")
        self.assertIn("SAMEPERIODLASTYEAR", e["summary"])
        self.assertEqual(e["measures"], ["Total Sales"])
        self.assertEqual(e["columns"], [("Date", "Date")])
        self.assertEqual(e["variables"], ["prev"])
        self.assertEqual(e["warnings"], [])

    def test_warnings(self):
        w = " ".join(explain_dax("VAR unused = 1 RETURN IFERROR([A] / [B], 0) & FORMAT([C], \"0%\")")["warnings"])
        for text in ("IFERROR", "/", "never used", "FORMAT"):
            self.assertIn(text, w)


class SqlTests(unittest.TestCase):
    Q = ("with recent as (select * from sales.orders) select top 10 c.region, sum(o.amount) total "
         "from recent o left join dbo.customers c on o.customer_id=c.id where c.name like '%co' "
         "group by c.region having sum(o.amount)>1000 order by total desc")

    def test_format(self):
        out = format_sql("select a,b from t where x=1")
        self.assertEqual(out, "SELECT\n    a,\n    b\nFROM t\nWHERE\n    x = 1")

    def test_convert_dialect(self):
        out = format_sql(self.Q, read="tsql", write="snowflake")
        self.assertIn("LIMIT 10", out)
        self.assertNotIn("TOP 10", out)

    def test_explain_steps_in_run_order(self):
        e = explain_sql(self.Q)[0]
        labels = [s[0] for s in e["steps"]]
        self.assertEqual(labels[:4], ["Prepare", "Read", "Join", "Filter"])
        self.assertLess(labels.index("Filter groups"), labels.index("Return"))
        self.assertEqual(e["ctes"][0]["Name"], "recent")
        self.assertEqual(e["tables"], ["dbo.customers", "sales.orders"])
        self.assertTrue(any("wildcard" in w for w in e["warnings"]))

    def test_warnings(self):
        stmts = explain_sql("delete from t; select id from c where id not in (select x from o); "
                            "select a from x union select a from y; select * from z")
        w = [" ".join(s["warnings"]) for s in stmts]
        self.assertIn("without WHERE", w[0])
        self.assertIn("NOT IN", w[1])
        self.assertIn("UNION ALL", w[2])
        self.assertIn("SELECT *", w[3])

    def test_bad_sql(self):
        with self.assertRaises(ParseError):
            explain_sql("select (1 from")
        self.assertIn("wasn't recognised", explain_sql("selec * frm")[0]["summary"])


if __name__ == "__main__":
    unittest.main()
