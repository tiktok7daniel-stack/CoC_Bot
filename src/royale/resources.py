"""How much memory this PC has left, and how many training battles fit in it."""
import ctypes
import sys

# Measured 2026-12-07 (16 GB, RTX 4060 Laptop): the network that learns and a rival in its process.
NETWORKS_GB, BATTLE_GB, LOW_GB = 2.6, 0.2, 1.0
NETWORK_GB, ROOM_GB = 1.8, 3.0                 # one of them; a rival in a process of its own needs this much free
SIZES = (2, 4, 8, 12, 16)


def free_gb():
    """The memory that is free now, or None where it cannot be read."""
    if sys.platform != "win32":
        return None

    class Status(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ("total", "free", "commit", "commit_free", "virtual", "virtual_free", "more")]
    s = Status(size=ctypes.sizeof(Status))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
        return None
    return min(s.free, s.commit_free) / 2 ** 30


def battles(free=None, spare=LOW_GB):
    """How many battles to train on at once, with `spare` GB left over."""
    free = free_gb() if free is None else free
    if free is None:
        return 8
    fit = (free - NETWORKS_GB - spare) / BATTLE_GB
    return max((n for n in SIZES if n <= fit), default=SIZES[0])
