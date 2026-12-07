"""royale.abi.deep_path (Phase E): the fast path never waits; stale, failed, cancelled and late work is never used."""
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from royale.abi import deep_path as dp  # noqa: E402


def snap(rev, battle="b1"):
    return SimpleNamespace(battle_id=battle, revision=rev)


def wait_until(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.002)
    return False


class WorkerKill(BaseException):
    pass


def slow(ms):
    def job(state, token):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            token.check()
            time.sleep(0.001)
        return ("value", state.revision)
    return job


class DeepPathTest(unittest.TestCase):
    def setUp(self):
        self.threads = threading.active_count()

    def tearDown(self):
        self.assertTrue(wait_until(lambda: threading.active_count() <= self.threads), "a worker thread was left")

    def test_fast_path_never_waits(self):
        with dp.DeepPath(slow(200), budget=dp.Budget(start_ms=500)) as path:
            worst = 0.0
            for rev in range(1, 200):
                t = time.perf_counter()
                path.submit(snap(rev))
                path.result_for(snap(rev))
                worst = max(worst, time.perf_counter() - t)
            self.assertLess(worst * 1000, 5.0)

    def test_newest_snapshot_only_and_bounded(self):
        with dp.DeepPath(slow(30), budget=dp.Budget(start_ms=500)) as path:
            for rev in range(1, 101):
                path.submit(snap(rev))
            self.assertTrue(wait_until(lambda: path.result_for(snap(100))[0] is not None))
            self.assertEqual(path.result_for(snap(100))[0], ("value", 100))
            self.assertGreater(path.stats["superseded"], 90)
            self.assertLessEqual(path.stats["completed"], 5)

    def test_stale_results_are_refused_with_the_reason(self):
        with dp.DeepPath(slow(1), max_lag=1, max_age_s=0.2) as path:
            path.submit(snap(5))
            self.assertTrue(wait_until(lambda: path.result_for(snap(5))[0] is not None))
            self.assertIsNotNone(path.result_for(snap(6))[0])                    # one revision behind: allowed
            self.assertEqual(path.result_for(snap(7))[1], dp.STALE_REVISION)
            self.assertEqual(path.result_for(snap(4))[1], dp.STALE_REVISION)      # from the future
            self.assertEqual(path.result_for(snap(5, "b2"))[1], dp.STALE_BATTLE)
            path.set_model("model-2")
            self.assertEqual(path.result_for(snap(5))[1], dp.STALE_MODEL)
        with dp.DeepPath(slow(1), max_age_s=0.05) as path:
            path.submit(snap(1))
            self.assertTrue(wait_until(lambda: path.stats["completed"] == 1))
            time.sleep(0.08)
            self.assertEqual(path.result_for(snap(1))[1], dp.EXPIRED)

    def test_new_battle_cancels_the_job_in_hand(self):
        with dp.DeepPath(slow(2000), budget=dp.Budget(start_ms=5000, max_ms=5000)) as path:
            path.submit(snap(1, "old"))
            self.assertTrue(wait_until(lambda: path._running is not None))
            path.submit(snap(1, "new"))
            self.assertTrue(wait_until(lambda: path.stats["cancelled"] == 1))
            self.assertTrue(wait_until(lambda: path.result_for(snap(1, "new"))[0] is not None, 4.0))

    def test_deadline_stops_the_job_and_late_work_is_not_used(self):
        budget = dp.Budget(start_ms=50, min_ms=10)
        with dp.DeepPath(slow(1000), budget=budget) as path:
            path.submit(snap(1))
            self.assertTrue(wait_until(lambda: path.stats["cancelled"] == 1))
            self.assertEqual(path.result_for(snap(1))[1], dp.NONE)
            self.assertLess(budget.now_ms, 50)                                    # it ran late: smaller budget

        def ignores_the_clock(state, token):                                     # a job that never checks
            time.sleep(0.08)
            return "late"
        with dp.DeepPath(ignores_the_clock, budget=dp.Budget(start_ms=20, min_ms=10)) as path:
            path.submit(snap(1))
            self.assertTrue(wait_until(lambda: path.stats["late"] == 1))
            self.assertEqual(path.result_for(snap(1))[1], dp.NONE)

    def test_failed_job_is_recorded_and_the_path_goes_on(self):
        calls = []

        def job(state, token):
            calls.append(state.revision)
            if state.revision == 1:
                raise ValueError("simulator fault")
            return "ok"
        with dp.DeepPath(job) as path:
            path.submit(snap(1))
            self.assertTrue(wait_until(lambda: path.stats["failed"] == 1))
            self.assertEqual(path.result_for(snap(1))[1], dp.FAILED)
            path.submit(snap(2))
            self.assertTrue(wait_until(lambda: path.result_for(snap(2))[0] == "ok"))

    def test_worker_crash_restarts_then_gives_up(self):
        def job(state, token):
            raise WorkerKill()
        path = dp.DeepPath(job, restarts=2)
        for rev in range(1, 4):
            path.submit(snap(rev))
            self.assertTrue(wait_until(lambda: path.stats["worker_crashes"] >= rev))
        self.assertTrue(wait_until(lambda: not path.healthy))
        self.assertFalse(path.submit(snap(9)))
        self.assertEqual(path.result_for(snap(9))[1], dp.NONE)
        self.assertTrue(path.close())

    def test_close_cancels_and_ends_the_worker(self):
        path = dp.DeepPath(slow(5000), budget=dp.Budget(start_ms=10000, max_ms=10000))
        path.submit(snap(1))
        self.assertTrue(wait_until(lambda: path._running is not None))
        t = time.monotonic()
        self.assertTrue(path.close(timeout=1.0))
        self.assertLess(time.monotonic() - t, 0.5)
        self.assertFalse(path.submit(snap(2)))

    def test_budget_gives_way_to_a_slow_fast_path_and_grows_back(self):
        b = dp.Budget(start_ms=100, min_ms=40, max_ms=200, fast_limit_ms=150)
        for _ in range(20):
            b.fast(180)
        self.assertEqual(b.after(10, late=False), 75)
        b._fast.clear()
        for _ in range(20):
            b.fast(100)
        self.assertAlmostEqual(b.after(10, late=False), 82.5)
        for _ in range(50):
            b.after(1, late=False)
        self.assertEqual(b.now_ms, 200)

    def test_stress_many_submits_from_two_threads(self):
        with dp.DeepPath(slow(2), budget=dp.Budget(start_ms=50)) as path:
            def feed(battle):
                for rev in range(1, 1500):
                    path.submit(snap(rev, battle))
                    path.result_for(snap(rev, battle))
            threads = [threading.Thread(target=feed, args=(b,)) for b in ("x", "y")]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            s = path.stats
            self.assertEqual(s["submitted"], 2 * 1499)
            done = s["completed"] + s["cancelled"] + s["failed"] + s["late"]
            self.assertLessEqual(done + s["superseded"], s["submitted"])
            self.assertTrue(path.healthy)
            self.assertEqual(s["worker_crashes"], 0)


if __name__ == "__main__":
    unittest.main()
