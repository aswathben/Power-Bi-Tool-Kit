"""Open each page the way a browser would and check for errors."""
import unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).parent.parent


class AppTests(unittest.TestCase):
    def test_catalogue(self):
        import json
        from io import BytesIO
        from zipfile import ZipFile
        from src.skill_catalogue import SKILLS, skill_archive
        at = AppTest.from_file(str(ROOT / "app.py")).run()
        at.switch_page("app_pages/skills.py").run()
        self.assertEqual(len(at.expander), len(SKILLS))
        notebooks = [skill for skill in SKILLS if skill.page is None]
        self.assertEqual(len(at.get("page_link")), len(SKILLS) - len(notebooks))
        self.assertEqual(len(notebooks), 10)
        for topic in ("PBIR", "PBIP", "TMDL", "Python", "PySpark"):
            at.selectbox[0].set_value(topic).run()
            self.assertFalse(at.exception)
            self.assertEqual(len(at.code), 5)
            if topic in ("Python", "PySpark"):
                self.assertEqual(sum(b.label.endswith("(.ipynb)") for b in at.get("download_button")), 5)
            else:
                self.assertEqual(len(at.get("page_link")), 5)
        for topic, count in [("Data modelling", 9), ("DAX", 9), ("Power Query M", 8)]:
            at.selectbox[0].set_value(topic).run()
            self.assertEqual(len(at.expander), count)
            self.assertFalse(at.exception)
        at.text_input[0].set_value("mcode").run()
        self.assertEqual(len(at.code), 8)
        at.radio[0].set_value("Fabric").run()
        self.assertEqual(at.selectbox[0].options, ["All", "Python", "PySpark"])
        at.text_input[0].set_value("REFRESH").run()
        self.assertEqual(len(at.expander), 1)
        at.text_input[0].set_value("no-such-skill").run()
        self.assertTrue(at.info)
        self.assertFalse(at.exception)
        with ZipFile(BytesIO(skill_archive(SKILLS))) as archive:
            self.assertEqual(len(set(archive.namelist())), len(SKILLS) + len(notebooks))
            for skill in notebooks:
                path = f"{skill.slug}/{skill.slug}.ipynb"
                notebook = json.loads(archive.read(path))
                self.assertEqual(notebook["nbformat"], 4)
                self.assertEqual(notebook["cells"][1]["source"], skill.example)
                compile(skill.example, path, "exec")
            for skill in SKILLS:
                self.assertEqual(archive.read(f"{skill.slug}/SKILL.md").decode(), skill.markdown())

    def test_no_pages_folder(self):
        """A folder named pages/ next to app.py switches Streamlit to its old page mode for the
        first run after a start, which shows a false "Page not found" popup. Pages live in app_pages/."""
        self.assertFalse((Path(__file__).resolve().parents[1] / "pages").exists())

    def test_pages_open(self):
        pages = ["tableau_migrator", "qlik_migrator", "pbix_analyser", "more_detailed_analysis", "modelling", "report_lineage",
                 "project_view", "health_check", "dax_dependencies", "compare_files", "documentation", "dev_toolbox",
                 "workspaces", "refresh_monitor", "lineage", "gateways", "skills", "dax_utility", "sql_utility"]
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
