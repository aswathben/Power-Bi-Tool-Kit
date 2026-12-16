"""Open the newer pages with the demo model and with a fake Fabric tenant."""
import base64
import json
import types
import unittest
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

import src.fabric_client as fc

PAGES = Path(__file__).parent.parent / "app_pages"


def page(name, **state):
    at = AppTest.from_file(str(PAGES / f"{name}.py"), default_timeout=90)
    for k, v in state.items():
        at.session_state[k] = v
    return at


def errors(at):
    return [e.value for e in at.exception]


class DemoPageTests(unittest.TestCase):
    def test_analysis_pages_with_demo(self):
        for name, key in [("health_check", "hc"), ("dax_dependencies", "dd"), ("documentation", "doc"), ("modelling", "mdl")]:
            with self.subTest(name):
                at = page(name, **{f"{key}_src": "demo"}).run()
                self.assertEqual(errors(at), [])

    def test_compare_demo_pair(self):
        at = page("compare_files").run()
        at.toggle[0].set_value(True).run()
        self.assertEqual(errors(at), [])
        self.assertTrue(at.code)  # measure diffs

    def test_health_dashboard(self):
        at = page("health_check").run()
        self.assertEqual(errors(at), [])
        self.assertFalse(at.metric)
        at = page("health_check", hc_src="demo").run()
        self.assertEqual(errors(at), [])
        self.assertEqual(at.metric[0].value, "53 / 100")
        at.toggle(key="hc_details").set_value(False).run()
        self.assertEqual(errors(at), [])
        self.assertFalse(at.multiselect)
        self.assertIn("Export Report", [b.label for b in at.get("download_button")])

    def test_passed_rules_exclude_skipped_and_failed(self):
        from src import health, model_info
        model = model_info.demo()
        model.report = None
        findings = health.run(model)
        passed = set(findings.attrs["passed"])
        self.assertIn("Empty measure", passed)
        self.assertTrue(passed.isdisjoint(findings["Rule"]))
        self.assertTrue(passed.isdisjoint({"Possibly unused column", "Possibly unused measure",
                                          "Hidden slicer", "Busy page"}))

    def test_health_fix_preview(self):
        at = page("health_check", hc_src="demo").run()
        next(b for b in at.button if b.label.startswith("Preview")).click().run()
        self.assertEqual(errors(at), [])
        res = at.session_state["hc_fix_result"]
        self.assertTrue(res["log"])
        self.assertTrue(all(l["Result"] == "Done" for l in res["log"]))
        self.assertTrue(any("53 → " in m.value for m in at.markdown))

    def test_project_view_demo_and_fixed(self):
        at = page("project_view", pv_src="demo").run()
        self.assertEqual(errors(at), [])
        base = at.session_state["pv_base"]
        sales = next(p for p in base if p.endswith("/tables/Sales.tmdl"))
        fixed = page("project_view", pv_src="fixed", fix_base=base, fix_edits={sales: base[sales] + "\n/// edited\n"},
                     fix_deleted=[], fix_sig="fix:test").run()
        self.assertEqual(errors(fixed), [])
        self.assertEqual(list(fixed.session_state["pv_edits"]), [sales])
        self.assertTrue(any("edited" in c.value for c in fixed.code))  # diff in the Changes tab

    def test_utilities(self):
        for name in ("dax_utility", "sql_utility"):
            with self.subTest(name):
                at = page(name).run()
                self.assertEqual(errors(at), [])
                self.assertTrue(at.code)


def _b64(s):
    return base64.b64encode(s.encode()).decode()


BIM = {"model": {"tables": [{"name": "Sales", "columns": [{"name": "Amt", "dataType": "double"}, {"name": "PK", "dataType": "int64"}],
                             "measures": [{"name": "Total", "expression": "SUM(Sales[Amt])"}]},
                            {"name": "Product", "columns": [{"name": "PK", "dataType": "int64"}]}],
                 "relationships": [{"name": "r", "fromTable": "Sales", "fromColumn": "PK", "toTable": "Product", "toColumn": "PK"}]}}
W = "w1"
REST = {f"/groups/{W}/reports": {"value": [{"id": "r1", "name": "Sales report", "datasetId": "m1"}]},
        f"/groups/{W}/datasets": {"value": [{"id": "m1", "name": "Sales model"}]},
        f"/groups/{W}/dataflows": {"value": [{"objectId": "f1", "name": "Customers flow"}]},
        f"/groups/{W}/datasets/upstreamDataflows": {"value": [{"dataflowObjectId": "f1", "datasetObjectId": "m1"}]},
        f"/groups/{W}/datasets/m1/datasources": {"value": [{"datasourceType": "Sql", "connectionDetails": {"server": "srv", "database": "db"}, "gatewayId": "g1"}]},
        f"/groups/{W}/dataflows/f1/datasources": {"value": [{"datasourceType": "SharePointList", "connectionDetails": {"url": "https://sp"}}]},
        f"/groups/{W}/reports/r1": {"id": "r1", "datasetId": "m1"}}


class LivePageTests(unittest.TestCase):
    """The live pages, with pyfabricops swapped for canned responses (no network, no sign-in)."""

    @classmethod
    def setUpClass(cls):
        import pyfabricops.api.api as api
        cls._pf, cls._api = fc.pf, api.api_request
        fc.pf = types.SimpleNamespace(
            list_workspaces=lambda: pd.DataFrame([{"id": W, "displayName": "Sales PRD", "type": "Workspace"}]),
            list_capacities=lambda: None,
            list_items=lambda w: pd.DataFrame([{"id": "m1", "displayName": "Sales model", "type": "SemanticModel"},
                                               {"id": "r1", "displayName": "Sales report", "type": "Report"}]),
            list_workspace_role_assignments=lambda w: pd.DataFrame([{"principal_displayName": "Ana", "principal_type": "User", "role": "Admin"}]),
            get_semantic_model_refreshes=lambda w, m, top=15: pd.DataFrame([{"status": "Failed", "refreshType": "Scheduled",
                                                                            "startTime": "2026-12-12T08:00:00Z", "endTime": "2026-12-12T08:09:00Z"}]),
            get_semantic_model_definition=lambda w, m: {"definition": {"parts": [{"path": "model.bim", "payload": _b64(json.dumps(BIM))}]}},
            get_report_definition=lambda w, r: {"definition": {"parts": [
                {"path": "definition/pages/p1/page.json", "payload": _b64(json.dumps({"displayName": "Overview"}))},
                {"path": "definition/pages/p1/visuals/v1/visual.json", "payload": _b64(json.dumps(
                    {"visual": {"visualType": "card", "query": {"queryState": {"Values": {"projections": [{"queryRef": "Sales.Total"}]}}}}}))}]}},
            list_gateways=lambda: pd.DataFrame([{"id": "g1", "displayName": "Office GW", "type": "OnPremises"}]),
            list_connections=lambda: pd.DataFrame([{"id": "c1", "displayName": "SQL prod", "connectivityType": "OnPremisesGateway",
                                                    "gatewayId": "g1", "connectionDetails_type": "SQL"}]),
            clear_token_cache=lambda: None)
        api.api_request = lambda endpoint, **k: REST.get(endpoint)

    @classmethod
    def tearDownClass(cls):
        import pyfabricops.api.api as api
        fc.pf, api.api_request = cls._pf, cls._api

    def signed_in(self, name):
        return page(name, fab_connected=True, fab_method="browser", fab_method_label="test", fab_auth_key=name)

    def test_not_signed_in(self):
        for name in ("refresh_monitor", "lineage", "gateways"):
            with self.subTest(name):
                self.assertEqual(errors(page(name).run()), [])

    def test_workspaces_analyse_model_and_report(self):
        at = self.signed_in("workspaces").run()
        self.assertEqual(errors(at), [])
        at.button(key="fab_analyse_model").click().run()
        self.assertEqual(errors(at), [])
        live = at.session_state["live_model"]
        self.assertEqual(live.counts()["measures"], 1)
        at.button(key="fab_analyse_report").click().run()
        self.assertEqual(errors(at), [])
        self.assertIsNotNone(at.session_state["live_model"].report)  # report linked to its model

    def test_refresh_monitor(self):
        at = self.signed_in("refresh_monitor").run()
        at.button[0].click().run()
        self.assertEqual(errors(at), [])
        row = at.session_state["rm_result"].iloc[0]
        self.assertEqual((row["Last status"], row["Duration (min)"]), ("Failed", 9.0))

    def test_lineage_and_gateways(self):
        for name in ("lineage", "gateways"):
            with self.subTest(name):
                self.assertEqual(errors(self.signed_in(name).run()), [])


if __name__ == "__main__":
    unittest.main()
