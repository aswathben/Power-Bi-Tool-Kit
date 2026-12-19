"""One uploaded PBIX must reach every page, and Clear all must remove it everywhere."""
import json
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock
from zipfile import ZipFile

from streamlit.testing.v1 import AppTest

from src import model_info
from src.shared_files import BATCH, COMPARE, MAIN

ROOT = Path(__file__).parent.parent
# project_view goes last: AppTest can't leave it, because its file list labels read session state outside a run.
PAGES = ["pbix_analyser", "more_detailed_analysis", "modelling", "report_lineage", "health_check", "dax_dependencies",
         "compare_files", "documentation", "dax_utility", "dev_toolbox", "project_view"]


def pbix(page="Overview"):
    """A report-only PBIX: enough for the report readers, the model reader is replaced below."""
    buf = BytesIO()
    layout = {"id": 0, "config": "{}", "sections": [{"name": "s1", "displayName": page, "visualContainers": []}]}
    with ZipFile(buf, "w") as z:
        z.writestr("Report/Layout", json.dumps(layout).encode("utf-16-le"))
    return buf.getvalue()


def fake_model(data, name):
    mi = model_info.demo()
    mi.name, mi.source = name, "pbix"
    return mi


class SharedFileTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch("src.model_info.from_pbix", fake_model)
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch("src.model_source.from_pbix", fake_model)
        patch.start()
        self.addCleanup(patch.stop)
        self.at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()

    def open(self, name):
        self.at.switch_page(f"app_pages/{name}.py").run()
        self.assertEqual([e.value for e in self.at.exception], [], name)

    def shows(self, name):
        return any(name in m.value and ":material/description:" in m.value for m in self.at.markdown)

    def upload(self, name):
        self.at.file_uploader[0].set_value((name, pbix(), "application/octet-stream")).run()
        self.assertEqual([e.value for e in self.at.exception], [])

    def test_upload_reaches_every_page(self):
        self.open("pbix_analyser")
        self.upload("Sales.pbix")
        for name in PAGES:
            self.open(name)
            self.assertTrue(self.shows("Sales.pbix"), name)

    def test_clear_all_empties_every_page(self):
        self.open("health_check")
        self.upload("Sales.pbix")
        self.at.button(key=f"{MAIN}_clear").click().run()
        for name in PAGES:
            self.open(name)
            self.assertFalse(self.shows("Sales.pbix"), name)
            self.assertTrue(self.at.file_uploader, name)

    def test_second_file_replaces_first_after_clear(self):
        self.open("health_check")
        self.upload("Old.pbix")
        self.at.button(key=f"{MAIN}_clear").click().run()
        self.assertEqual([e.value for e in self.at.exception], [])
        self.assertNotIn("hc_proj", self.at.session_state)
        self.upload("New.pbix")
        self.open("documentation")
        self.assertTrue(self.shows("New.pbix"))
        self.assertFalse(self.shows("Old.pbix"))

    def test_clear_keeps_sign_in_live_model_and_pasted_files(self):
        self.at.session_state["fab_connected"] = True
        self.at.session_state["live_model"] = model_info.demo()
        self.at.session_state["pv_custom"] = {"a.tmdl": "table A"}
        self.at.session_state["fix_base"] = {"x": "y"}
        self.at.session_state[COMPARE] = [("B.pbix", pbix())]
        self.at.session_state[MAIN] = [("A.pbix", pbix())]
        self.at.session_state["model_default"] = "upload"
        self.open("modelling")
        self.assertTrue(self.shows("A.pbix"))  # the upload wins over the older live model
        self.at.button(key=f"{MAIN}_clear").click().run()
        for key in ("fab_connected", "live_model", "pv_custom"):
            self.assertIn(key, self.at.session_state)
        for key in (MAIN, COMPARE, "fix_base"):
            self.assertNotIn(key, self.at.session_state)

    def test_batch_files_are_shared_and_removable(self):
        self.at.session_state[BATCH] = [("A.pbix", pbix()), ("B.pbix", pbix("Two"))]
        self.open("pbix_analyser")
        self.at.radio[0].set_value("Multi-File Analysis").run()
        self.assertTrue(any("2 file(s)" in m.value for m in self.at.markdown))
        self.open("more_detailed_analysis")
        self.at.sidebar.radio[0].set_value("📚 Multiple Files Comparison").run()
        self.assertEqual([e.value for e in self.at.exception], [])
        self.at.button(key=f"{BATCH}_remove_0").click().run()
        self.assertEqual([n for n, _ in self.at.session_state[BATCH]], ["B.pbix"])
        self.at.button(key=f"{BATCH}_clear").click().run()
        self.assertNotIn(BATCH, self.at.session_state)


if __name__ == "__main__":
    unittest.main()
