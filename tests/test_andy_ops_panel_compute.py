"""Synthetic, offline tests of the live COMPUTE projection."""
from pathlib import Path
import sys
import os
import importlib.util
import unittest
from unittest.mock import patch

PANEL = Path(__file__).resolve().parents[1] / "ops/provisioning/andy-ops-panel"
sys.path.insert(0, str(PANEL))
try:
    spec = importlib.util.spec_from_file_location("compute_panel_test", PANEL / "server.py")
    assert spec is not None and spec.loader is not None
    panel = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(panel)
finally:
    sys.path.remove(str(PANEL))

SNAPSHOT = """__IDENTITY__
00000000-0000-4000-8000-000000000001
__PROC__
cpu 100 0 20 200 0 0 0 0
cpu0 50 0 10 100 0 0 0 0
cpu1 50 0 10 100 0 0 0 0
__MEM__
MemTotal: 8192000 kB
MemAvailable: 6144000 kB
__TEMP__
coretemp|temp1_input|Package id 0|42000
__TASK__
"""

class ComputeTest(unittest.TestCase):
    def setUp(self):
        panel._cpu_prev.clear()
        if hasattr(panel, "_last_sample_at"):
            panel._last_sample_at.clear()

    def test_independent_nodes_and_measured_capacity(self):
        self.assertEqual(list(panel.NODES), ["agt", "ci01", "ci02", "ci03", "ci04"])
        with patch.object(panel, "_run_snapshot", return_value=SNAPSHOT):
            node = panel._sample_node("ci01", dict(panel.NODES["ci01"], host="synthetic-ci01"))
        self.assertTrue(node["reachable"])
        self.assertEqual(node["logical_cpus"], 2)
        self.assertEqual(node["memory_total_bytes"], 8192000 * 1024)
        self.assertEqual(node["memory_available_bytes"], 6144000 * 1024)
        self.assertEqual(node["temperature_c"], 42)
        self.assertIsNone(node["cpu_percent"])
        self.assertIsNotNone(node["sampled_at"])
        self.assertNotIn("host", node)
        self.assertNotIn("certified", node)

    def test_ci04_unconfigured_never_probes_local(self):
        with patch.object(panel, "_run_snapshot") as run:
            node = panel._sample_node("ci04", {"label":"CI04","role":"KVM Virtualized Worker","host":""})
        run.assert_not_called()
        self.assertFalse(node["reachable"])
        self.assertEqual(node["state"], "UNKNOWN")
        self.assertIsNone(node["sampled_at"])
        self.assertIsNone(node["memory_total_bytes"])

    def test_ci01_unconfigured_is_unknown_without_ssh(self):
        if not os.environ.get("ANDY_OPS_CI01_HOST"):
            self.assertEqual(panel.NODES["ci01"]["host"], "")
        with patch.object(panel, "_run_snapshot") as run:
            node = panel._sample_node("ci01", dict(panel.NODES["ci01"], host=""))
        run.assert_not_called()
        self.assertEqual(node["state"], "UNKNOWN")
        self.assertIsNone(node["logical_cpus"])

    def test_identical_alias_is_rejected(self):
        cfg = {"label": "CI04", "role": "KVM Virtualized Worker", "host": panel.NODES["ci03"]["host"]}
        with patch.object(panel, "_run_snapshot") as run:
            result = panel._sample_node("ci04", cfg)
        run.assert_not_called()
        self.assertEqual(result["state"], "UNKNOWN")

    def test_failed_probe_clears_measurements_but_keeps_last_timestamp(self):
        cfg = {"label":"CI04","role":"KVM Virtualized Worker","host":"synthetic-ci04"}
        with patch.object(panel, "_run_snapshot", return_value=SNAPSHOT):
            good = panel._sample_node("ci04", cfg)
        with patch.object(panel, "_run_snapshot", side_effect=RuntimeError("private address")):
            bad = panel._sample_node("ci04", cfg)
        self.assertEqual(bad["state"], "OFFLINE")
        self.assertIsNone(bad["cpu_percent"])
        self.assertIsNone(bad["logical_cpus"])
        self.assertIsNone(bad["temperature_c"])
        self.assertIsNone(bad["task"])
        self.assertEqual(bad["sampled_at"], good["sampled_at"])
        self.assertNotIn("private address", repr(bad))
        self.assertNotIn("ci04", panel._cpu_prev)

    def test_ci04_dispatch_uses_observed_receipt(self):
        result = panel._dispatch_worker_details(Path("/nonexistent"), {
            "selected_worker":"ci04", "workers":{"ci04":{"status":"PASS"},"ci03":{"status":"PASS"}}
        })
        self.assertEqual(result["selected_worker"], "ci04")
        self.assertEqual(set(result["workers"]), {"ci03","ci04"})

    def test_duplicate_observed_boot_identity_quarantines_both_aliases(self):
        cfg1 = {"label":"CI03", "role":"worker", "host":"alias-one"}
        cfg2 = {"label":"CI04", "role":"worker", "host":"alias-two"}
        with patch.object(panel, "_run_snapshot", return_value=SNAPSHOT):
            nodes = [panel._sample_node("ci03", cfg1), panel._sample_node("ci04", cfg2)]
        result = panel._reconcile_node_identities(nodes)
        self.assertTrue(all(n["state"] == "UNKNOWN" and not n["reachable"] for n in result))
        self.assertTrue(all("_boot_identity" not in n for n in result))

    def test_distinct_identities_are_not_published_and_missing_identity_is_unknown(self):
        cfg = {"label":"CI04", "role":"worker", "host":"alias-two"}
        with patch.object(panel, "_run_snapshot", return_value=SNAPSHOT):
            good = panel._sample_node("ci01", dict(panel.NODES["ci01"], host="synthetic-ci01"))
        with patch.object(panel, "_run_snapshot", return_value=SNAPSHOT.replace("000000000001","000000000002")):
            good2 = panel._sample_node("ci04", cfg)
        result = panel._reconcile_node_identities([good,good2])
        self.assertTrue(all(n["reachable"] and "_boot_identity" not in n for n in result))
        with patch.object(panel, "_run_snapshot", return_value=SNAPSHOT.replace("00000000-0000-4000-8000-000000000001","")):
            self.assertEqual(panel._sample_node("ci04", cfg)["state"],"UNKNOWN")

    def test_dispatch_does_not_merge_different_suites(self):
        task = {"sha":"a"*40,"repository":"attention-router","suite":"python","elapsed_seconds":10}
        other = dict(task, suite="transport", elapsed_seconds=200)
        self.assertIsNone(panel._dispatch([{"id":"ci01","task":task},{"id":"ci04","task":other}], []))
        self.assertIsNone(panel._dispatch([{"id":"ci01","task":task},{"id":"ci04","task":task}], []))

    def test_malformed_memory_is_unknown(self):
        self.assertEqual(panel._memory(["MemTotal: 0 kB", "MemAvailable: 100 kB"]), (None, None))

if __name__ == "__main__":
    unittest.main()
