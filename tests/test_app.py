"""Open each page the way a browser would and check for errors."""
import unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).parent.parent


class AppTests(unittest.TestCase):
    def test_pages_open(self):
        pages = ["tableau_migrator", "qlik_migrator", "pbix_analyser", "more_detailed_analysis", "modelling",
                 "project_view", "health_check", "dax_dependencies", "compare_files", "documentation",
                 "workspaces", "refresh_monitor", "lineage", "gateways", "dax_utility", "sql_utility"]
        for page in pages:
            with self.subTest(page):
                at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
                at.switch_page(f"app_pages/{page}.py").run()
                self.assertEqual([e.value for e in at.exception], [])
                # pages show either st.title or the red HTML banner
                banner = any(cls in m.value for m in at.markdown for cls in ("hero", "PBIX Analyser"))
                self.assertTrue(at.title or banner, f"{page} has no heading")

    def test_migrate_samples(self):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
        options = at.selectbox[0].options
        self.assertTrue(options)
        for option in options:
            with self.subTest(option):
                at.selectbox[0].select(option).run()
                self.assertEqual([e.value for e in at.exception], [])
                self.assertEqual(at.metric[3].value, "7 of 7")

    def test_migrate_qlik_samples(self):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
        at.switch_page("app_pages/qlik_migrator.py").run()
        options = at.selectbox[0].options
        self.assertTrue(options)
        for option in options:
            with self.subTest(option):
                at.selectbox[0].select(option).run()
                self.assertEqual([e.value for e in at.exception], [])
                self.assertEqual(at.metric[3].value, "7 of 7")
                self.assertTrue(at.tabs)


if __name__ == "__main__":
    unittest.main()
