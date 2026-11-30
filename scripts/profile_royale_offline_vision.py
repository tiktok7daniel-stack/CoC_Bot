"""Profile the Royale vision pipeline on saved frames without an emulator."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys
import hashlib
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


# percentiles need enough samples: below these counts p95 / p99 are just the largest values seen
MIN_SAMPLES = {"p50": 1, "p95": 20, "p99": 100}
DETECTOR_SOURCES = ("large-current-frame", "fast-current-frame", "combined-current-frame")


def percentiles(values):
    """Nearest-rank p50/p95/p99 of a list of numbers (None when empty)."""
    values = sorted(values)
    if not values:
        return {"n": 0, "p50": None, "p95": None, "p99": None}
    out = {"n": len(values)}
    for q in (50, 95, 99):
        out[f"p{q}"] = values[max(0, math.ceil(q / 100 * len(values)) - 1)]
    return out


class DetectorProbe:
    """Thread-safe accounting of real large/fast detector calls (strong_eyes.detect), profiler-local.

    The phase ("warmup" / "measure") is captured when a call STARTS, so a warm-up call that finishes during the
    measurement is still counted as warm-up. A call that raises is "failed", not a successful inference. Calls
    still running when the profiler stops are reported as "incomplete" (never silently dropped)."""

    def __init__(self, clock=time.perf_counter):
        self.phase = "warmup"
        self.calls = []                  # dicts: phase, ok (True/False/None while running), ms
        self._lock = threading.Condition()
        self._clock = clock

    def wrap(self, fn):
        def counted(*a, **k):
            with self._lock:
                rec = {"phase": self.phase, "ok": None, "ms": None}
                self.calls.append(rec)
            t0 = self._clock()
            ok = False
            try:
                result = fn(*a, **k)
                ok = True
                return result
            finally:
                with self._lock:
                    rec["ok"], rec["ms"] = ok, round((self._clock() - t0) * 1000, 1)
                    self._lock.notify_all()
        return counted

    def outstanding(self):
        with self._lock:
            return sum(1 for c in self.calls if c["ok"] is None)

    def wait_idle(self, timeout_s):
        """Wait (bounded) until no call is running; returns the number still running."""
        deadline = time.monotonic() + timeout_s
        with self._lock:
            while any(c["ok"] is None for c in self.calls):
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._lock.wait(left)
            return sum(1 for c in self.calls if c["ok"] is None)

    def report(self):
        with self._lock:
            calls = [dict(c) for c in self.calls]
        measured = [c for c in calls if c["phase"] == "measure"]
        ok = [c["ms"] for c in measured if c["ok"] is True]
        out = {
            "status": "MEASURED" if ok else "NOT MEASURED",
            "warmup_calls": sum(1 for c in calls if c["phase"] == "warmup"),
            "measured_calls": len(measured),
            "successful_calls": len(ok),
            "failed_calls": sum(1 for c in measured if c["ok"] is False),
            "incomplete_calls": sum(1 for c in measured if c["ok"] is None),
            "incomplete_warmup_calls": sum(1 for c in calls if c["phase"] == "warmup" and c["ok"] is None),
            "latency_ms_successful": percentiles(ok),
            "warnings": [f"detector: {len(ok)} successful calls < {need}, {q} is not meaningful"
                         for q, need in MIN_SAMPLES.items() if 0 < len(ok) < need],
        }
        if out["incomplete_calls"] or out["incomplete_warmup_calls"]:
            out["warnings"].append("detector: calls still running at the end were not timed (reported as incomplete)")
        return out


def summarize(samples, budget_ms=None):
    """Per-stage percentiles overall and per vision source, with the sample counts and warnings.

    A sample is {"source": ..., "<stage>_ms": ...}. The large/fast detector runs on a cadence: samples whose
    source is not a detector source did not run it, so `big_ms` is also summarised over detector runs only."""
    stages = sorted({k for row in samples for k in row if k.endswith("_ms")})
    by_source = {}
    for row in samples:
        by_source.setdefault(row["source"], []).append(row)
    # a look used the big/fast detector's result for this very frame (the synchronous path); other looks either
    # had it running in the background (async, result belongs to another frame) or had no detector at all
    sync_rows = [r for r in samples if r.get("detector_mode", "sync" if r["source"] in DETECTOR_SOURCES else None) == "sync"]
    modes = Counter(r.get("detector_mode", "unknown") for r in samples)
    report = {
        "samples": len(samples),
        # looks whose detector RESULT belongs to that very frame — not a count of detector executions
        "sync_result_samples": len(sync_rows),
        "async_or_skipped_samples": modes.get("async-or-skipped", 0),
        "unavailable_detector_samples": modes.get("unavailable", 0),
        "detector_modes": dict(sorted(modes.items())),
        "stages_ms": {f: percentiles([r[f] for r in samples if f in r]) for f in stages},
        "stages_ms_by_source": {src: {f: percentiles([r[f] for r in rows if f in r]) for f in stages}
                                for src, rows in sorted(by_source.items())},
        "big_ms_sync_result_samples": percentiles([r["big_ms"] for r in sync_rows if "big_ms" in r]),
        "warnings": [],
    }
    for scope, rows in [("all", samples)] + sorted(by_source.items()):
        for q, need in MIN_SAMPLES.items():
            if 0 < len(rows) < need:
                report["warnings"].append(f"{scope}: {len(rows)} samples < {need}, {q} is not meaningful")
    if budget_ms is not None:
        total = report["stages_ms"].get("total_ms", {})
        report["budget_p95_ms"] = budget_ms
        if total.get("n", 0) < MIN_SAMPLES["p95"]:
            report["budget_verdict"] = "INSUFFICIENT SAMPLES"     # no PASS/FAIL from a p95 that is just the max
            report["budget_met"] = None
        else:
            report["budget_met"] = total["p95"] <= budget_ms
            report["budget_verdict"] = "PASS" if report["budget_met"] else "FAIL"
    return report


def sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest()
    except OSError:
        return None


def session_info(sess):
    """The providers a session was CONFIGURED with (onnxruntime may still place single operators on a fallback
    provider). Not execution evidence: that is the detector probe's call accounting."""
    if sess is None:
        return {"kind": None, "providers": None, "status": "NO SESSION"}
    try:
        providers = sess.get_providers()
    except Exception:
        providers = None
    return {"kind": getattr(sess, "kind", None), "providers": providers, "status": "SESSION"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frames", type=Path, nargs="+")
    parser.add_argument("--small-only", action="store_true")
    parser.add_argument("--passes", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--budget-ms", type=float, default=None,
                        help="optional p95 budget for total_ms; when omitted no pass/fail is reported")
    parser.add_argument("--drain-s", type=float, default=10.0,
                        help="max seconds to wait for background detector calls to finish before reporting")
    args = parser.parse_args()
    if args.passes < 1:
        parser.error("passes must be positive")

    import numpy as np
    from PIL import Image
    import trt_engine
    accelerated = trt_engine.activate()
    from royale.eyes import Eyes
    from royale import strong_eyes
    from royale.unit_tracker import UnitTracker

    # every real call of the large/fast detector (the sync path and the background thread both call
    # strong_eyes.detect) is counted by the probe; the call and its result are unchanged
    probe = DetectorProbe()
    real_detect = strong_eyes.detect
    strong_eyes.detect = probe.wrap(real_detect)

    def mode():
        if not (strong_eyes.ready() or strong_eyes.fast_ready()):
            return "unavailable"
        return "sync" if strong_eyes.same_moment() else "async-or-skipped"

    try:
        frames = []
        for path in args.frames:
            with Image.open(path) as image:
                frames.append(np.array(image.convert("RGB")))
        # Use only locally available weights. Never start a download from a benchmark.
        if args.small_only:
            strong_eyes.ready = strong_eyes.fast_ready = lambda: False
        elif strong_eyes.ONNX.is_file() and strong_eyes.NAMES.is_file():
            strong_eyes.ensure()
        # Keep benchmark auto-calibration away from the application's arena settings.
        with tempfile.TemporaryDirectory(prefix="royale-vision-") as calibration:
            strong_eyes.CALIB = Path(calibration) / "arena.json"
            eyes = Eyes()
            warmup = []
            for frame in frames:
                observation = eyes.look(frame)
                warmup.append({"source": observation["vision_source"], "detector_mode": mode(), **observation["vision_timing"]})
            probe.phase = "measure"
            samples = []
            for _ in range(args.passes):
                eyes.tracker = UnitTracker()
                eyes._side_cache.clear()
                for frame in frames:
                    observation = eyes.look(frame)
                    samples.append({"source": observation["vision_source"], "detector_mode": mode(), **observation["vision_timing"]})
            # bounded wait for background calls to finish; whatever still runs is reported as incomplete
            probe.wait_idle(args.drain_s)
    finally:
        strong_eyes.detect = real_detect

    session = strong_eyes._S.get("sess")
    units_sess = getattr(getattr(eyes, "units", None), "sess", None)
    import onnxruntime
    models = {"large": strong_eyes.ONNX, "large_classes": strong_eyes.NAMES, "fast": strong_eyes.FAST,
              "fast_classes": strong_eyes.FAST_NAMES,
              "units": Path(getattr(getattr(eyes, "units", None), "model_path", "") or ""),
              "side": ROOT / "assets" / "royale" / "models" / "side.onnx"}
    report = {
        "scope": "saved RGB image to observation; excludes capture, game inputs and decision",
        "small_only": args.small_only, "frame_count": len(frames), "passes": args.passes,
        "input_resolutions": dict(Counter(f"{f.shape[1]}x{f.shape[0]}" for f in frames)),
        "runtime_accelerated": accelerated,
        "available_providers": onnxruntime.get_available_providers(),
        "configured_providers": {"large": session_info(session), "units": session_info(units_sess)},
        "models": {k: {"path": str(p), "sha256": sha256(p) if p.is_file() else None,
                       "status": "PRESENT" if p.is_file() else "MISSING"} for k, p in models.items()},
        "vision_sources": dict(Counter(row["source"] for row in samples)),
        "warmup": summarize(warmup),
        **summarize(samples, args.budget_ms),
        "detector_calls": probe.report(),
        "measurements": samples,
    }
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "measurements"}))


if __name__ == "__main__":
    main()
