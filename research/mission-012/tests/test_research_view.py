"""Mission 020 smoke tests for research_cli.py: builds the view from the published results (real code, no mocks)
and checks the integrity rules: every MEASURED item is linked, idle cost is not labelled agent performance,
ownership is never inferred from a hash, and a changed model turns an item STALE."""
import json, shutil, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import research_cli as research


class ResearchViewTest(unittest.TestCase):
    def setUp(self):
        self.V = research.build(HERE / "results")
        self.items = [e for s in self.V["sections"].values() for e in s]

    def test_all_sections_present(self):
        self.assertEqual(set(self.V["sections"]), {"model_inventory", "recorded_image_eval", "state_representation",
                                                   "policy_board", "simulators", "reproducibility"})

    def test_measured_items_are_linked(self):
        self.assertTrue(self.V["linkage_ok"])
        for e in self.items:
            if e["status"] == "MEASURED" and e["name"] != "provenance manifest":
                self.assertIn("experiment", e, e["name"]); self.assertTrue(e["experiment"]["script_sha256_current"], e["name"])
                self.assertIn("result_file", e, e["name"]); self.assertIn("environment", e, e["name"])

    def test_statuses_are_from_the_fixed_set(self):
        for e in self.items: self.assertIn(e["status"], {"MEASURED", "STALE", "MISSING", "BLOCKED"})
        for e in self.items:
            if e["status"] in ("BLOCKED", "MISSING") and "value" not in e: self.assertTrue(e.get("reason"), e["name"])

    def test_idle_latency_is_not_agent_performance(self):
        idle = [e for e in self.items if "IDLE" in e["name"]]
        if idle: self.assertIn("must not be read as active-agent", idle[0]["note"])
        agent = [e for e in self.items if e["name"].startswith("active-agent")][0]
        self.assertEqual(agent["status"], "BLOCKED"); self.assertNotIn("value", agent)

    def test_no_ownership_inferred_from_hash(self):
        txt = json.dumps(self.V).lower()
        self.assertNotIn("user's own", txt); self.assertNotIn("users own", txt)
        user = [e for e in self.items if e["name"].startswith("user fine-tuned detector (")][0]
        self.assertIn("does not establish", user["reason"].lower())

    def test_published_policy_metrics_not_measured(self):
        for e in self.items:
            if "published_metrics" in e["name"]: self.assertEqual(e["status"], "BLOCKED")

    def test_provenance_is_explicit(self):
        txt = json.dumps(self.V)
        self.assertNotIn("inputs verified unchanged", txt)
        for e in self.items:
            if "experiment" in e:
                ex = e["experiment"]; self.assertIn("script_sha256_recorded_at_execution", ex)
                if ex["script_unchanged_since_execution"] is not True: self.assertIn("script at execution time", e["provenance"]["unverified"])
            if e["status"] == "MEASURED": self.assertTrue(e["provenance"]["unverified"], e["name"])

    def test_functional_is_not_quality(self):
        q = [e["name"] for e in self.items if e["evidence_class"] == "quality_measured"]
        self.assertEqual(q, ["cloud cr_detector_v8 on Yogurt v2 test"])
        for e in self.items:
            if "published_metrics" in e["name"]: self.assertEqual(e["evidence_class"], "author_reported")

    def test_membership_uncertainty_preserved(self):
        b = [e for e in self.items if e["name"] == "training membership: board.onnx"][0]
        self.assertEqual(b["status"], "BLOCKED"); self.assertIn("ONLY IF", b["reason"])

    def test_changed_model_becomes_stale(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        m = json.loads((HERE / "results/mission006_results.json").read_text())
        m["experiments"]["E2_policy_functional"]["sha256"] = "0" * 64
        (d / "m006.json").write_text(json.dumps(m))
        e = [x for x in research.build(d)["sections"]["policy_board"] if x["name"] == "E2_policy_functional"][0]
        self.assertEqual(e["status"], "STALE")

    def test_cli_view_writes_files(self):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        self.assertEqual(research.main(["view", "--out", str(d)]), 0)
        self.assertTrue((d / "research_view.json").is_file()); self.assertIn("| **MEASURED** |", (d / "research_view.md").read_text())


if __name__ == "__main__":
    unittest.main()
