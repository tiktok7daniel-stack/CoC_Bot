"""Regression tests for the offline vision profiler's report (Mission 005B): no hard-coded target, sample counts,
detector runs vs cadence skips, per-source percentiles, small-sample warnings, optional budget."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "profile_royale_offline_vision.py"
_spec = importlib.util.spec_from_file_location("profile_royale_offline_vision", SCRIPT)
prof = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(prof)


def _rows(source, total, big, n):
    return [{"source": source, "total_ms": total + i, "big_ms": big, "prep_ms": 1.0} for i in range(n)]


class ProfileSummaryTests(unittest.TestCase):
    def test_no_hard_coded_target(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("4.5", text)
        report = prof.summarize(_rows("small-current-frame", 10, 0.0, 5))
        self.assertNotIn("budget_met", report)
        self.assertNotIn("vision_target_met", report)

    def test_counts_and_detector_runs_vs_skips(self):
        samples = _rows("small-current-frame", 100, 0.0, 9) + _rows("large-current-frame", 230, 130.0, 1)
        r = prof.summarize(samples)
        self.assertEqual((r["samples"], r["sync_result_samples"]), (10, 1))
        # big_ms over synchronous-result looks only: the 9 others (0 ms) must not hide the real 130 ms look
        self.assertEqual(r["big_ms_sync_result_samples"]["p50"], 130.0)
        self.assertEqual(r["big_ms_sync_result_samples"]["n"], 1)

    def test_percentiles_per_source(self):
        samples = _rows("small-current-frame", 100, 0.0, 30) + _rows("large-current-frame", 200, 90.0, 30)
        r = prof.summarize(samples)
        small = r["stages_ms_by_source"]["small-current-frame"]["total_ms"]
        large = r["stages_ms_by_source"]["large-current-frame"]["total_ms"]
        self.assertEqual((small["n"], large["n"]), (30, 30))
        self.assertLess(small["p95"], 200)            # not mixed with the large-detector looks
        self.assertGreaterEqual(large["p50"], 200)

    def test_small_sample_warnings(self):
        r = prof.summarize(_rows("small-current-frame", 10, 0.0, 10))
        self.assertTrue(any("p95" in w for w in r["warnings"]))
        self.assertTrue(any("p99" in w for w in r["warnings"]))
        r = prof.summarize(_rows("small-current-frame", 10, 0.0, 150))
        self.assertEqual(r["warnings"], [])

    def test_optional_budget(self):
        r = prof.summarize(_rows("small-current-frame", 10, 0.0, 40), budget_ms=100.0)
        self.assertEqual(r["budget_p95_ms"], 100.0)
        self.assertTrue(r["budget_met"])
        self.assertEqual(r["budget_verdict"], "PASS")
        r = prof.summarize(_rows("small-current-frame", 150, 0.0, 40), budget_ms=100.0)
        self.assertFalse(r["budget_met"])
        self.assertEqual(r["budget_verdict"], "FAIL")

    def test_budget_needs_enough_samples(self):
        r = prof.summarize(_rows("small-current-frame", 500, 0.0, 10), budget_ms=100.0)
        self.assertEqual(r["budget_verdict"], "INSUFFICIENT SAMPLES")
        self.assertIsNone(r["budget_met"])

    def test_nearest_rank_percentiles_and_empty(self):
        self.assertEqual(prof.percentiles([]), {"n": 0, "p50": None, "p95": None, "p99": None})
        p = prof.percentiles(list(range(1, 101)))
        self.assertEqual((p["p50"], p["p95"], p["p99"]), (50, 95, 99))

    def test_checksum(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"abc")
        try:
            self.assertEqual(prof.sha256(f.name),
                             "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        finally:
            Path(f.name).unlink()
        self.assertIsNone(prof.sha256("/nonexistent/model.onnx"))

    def test_zero_measured_calls_is_not_measured(self):
        probe = prof.DetectorProbe()
        probe.wrap(lambda: 1)()                       # warm-up only
        r = probe.report()
        self.assertEqual((r["status"], r["measured_calls"], r["warmup_calls"]), ("NOT MEASURED", 0, 1))
        self.assertIsNone(r["latency_ms_successful"]["p95"])

    def test_warmup_call_finishing_during_measurement_stays_warmup(self):
        import threading
        probe = prof.DetectorProbe()
        started, release = threading.Event(), threading.Event()

        def slow():
            started.set()
            release.wait(5)
        t = threading.Thread(target=probe.wrap(slow))
        t.start()
        started.wait(5)
        probe.phase = "measure"                       # measurement begins while the warm-up call is running
        release.set()
        t.join(5)
        r = probe.report()
        self.assertEqual((r["warmup_calls"], r["measured_calls"], r["successful_calls"]), (1, 0, 0))
        self.assertEqual(r["status"], "NOT MEASURED")

    def test_failed_calls_are_not_successful(self):
        probe = prof.DetectorProbe()
        probe.phase = "measure"
        wrapped = probe.wrap(lambda: (_ for _ in ()).throw(RuntimeError("onnx failed")))
        with self.assertRaises(RuntimeError):         # the error still reaches the caller unchanged
            wrapped()
        probe.wrap(lambda: 1)()
        r = probe.report()
        self.assertEqual((r["measured_calls"], r["successful_calls"], r["failed_calls"]), (2, 1, 1))
        self.assertEqual(r["latency_ms_successful"]["n"], 1)

    def test_incomplete_background_call_is_reported(self):
        import threading
        probe = prof.DetectorProbe()
        probe.phase = "measure"
        release = threading.Event()
        t = threading.Thread(target=probe.wrap(lambda: release.wait(5)))
        t.start()
        left = probe.wait_idle(0.2)                   # bounded wait expires while the call still runs
        r = probe.report()
        self.assertEqual(left, 1)
        self.assertEqual((r["incomplete_calls"], r["successful_calls"]), (1, 0))
        self.assertTrue(any("incomplete" in w for w in r["warnings"]))
        release.set()
        t.join(5)
        self.assertEqual(probe.wait_idle(1.0), 0)
        self.assertEqual(probe.report()["successful_calls"], 1)

    def test_sync_samples_are_not_detector_executions(self):
        samples = [{"source": "small-current-frame", "detector_mode": "async-or-skipped", "total_ms": 100, "big_ms": 0.4},
                   {"source": "large-current-frame", "detector_mode": "sync", "total_ms": 230, "big_ms": 130.0},
                   {"source": "small-current-frame", "detector_mode": "unavailable", "total_ms": 90, "big_ms": 0.0}]
        r = prof.summarize(samples)
        self.assertEqual((r["sync_result_samples"], r["async_or_skipped_samples"], r["unavailable_detector_samples"]),
                         (1, 1, 1))
        self.assertNotIn("detector_runs", r)

    def test_session_info_distinguishes_missing_session(self):
        self.assertEqual(prof.session_info(None)["status"], "NO SESSION")

        class Sess:
            kind = "dml"
            def get_providers(self):
                return ["DmlExecutionProvider", "CPUExecutionProvider"]
        info = prof.session_info(Sess())
        self.assertEqual((info["status"], info["kind"], info["providers"][0]), ("SESSION", "dml", "DmlExecutionProvider"))


if __name__ == "__main__":
    unittest.main()
