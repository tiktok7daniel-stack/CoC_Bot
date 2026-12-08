"""A fine monotonic clock for live timing on Windows.

On Windows, Python's ``time.monotonic`` is ``GetTickCount64``: it moves in 15.625 ms steps (measured here:
``time.get_clock_info('monotonic').resolution == 0.015625``). Frame ages, staged-play waits and latency figures
measured with it are wrong by up to one step. ``time.perf_counter`` (QueryPerformanceCounter) has 100 ns steps.

``now()`` is ``perf_counter`` shifted once, at import, onto ``monotonic``'s scale, so a time taken with ``now()``
and one taken with ``time.monotonic()`` by older code still compare to within one coarse step. Use ``now()`` for
anything that is subtracted from another ``now()``.
"""
import time

_SHIFT = time.monotonic() - time.perf_counter()
_SHIFT_NS = time.monotonic_ns() - time.perf_counter_ns()


def now():
    """Seconds, on time.monotonic's scale, with perf_counter's resolution."""
    return time.perf_counter() + _SHIFT


def now_ns():
    """Nanoseconds, on time.monotonic_ns's scale, with perf_counter's resolution."""
    return time.perf_counter_ns() + _SHIFT_NS


def resolution():
    """The step of the clock now() reads, in seconds."""
    return time.get_clock_info("perf_counter").resolution
