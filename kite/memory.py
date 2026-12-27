"""Measure resident CPU memory and private commit. GPU figures are adapter-wide."""

import ctypes as c
from ctypes import wintypes as w
import os


class Counters(c.Structure):
    _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [
        (i, c.c_size_t) for i in ("peak_ws", "ws", "pp", "p", "pnp", "np", "pf", "peak_pf", "private")
    ]


kernel = c.windll.kernel32
kernel.OpenProcess.restype = w.HANDLE


def memory_mb(*pids):
    """Return total working set and private commit in MiB, ignoring processes already gone."""
    resident = commit = 0
    for pid in set(pids or (os.getpid(),)):
        if not pid:
            continue
        handle = kernel.OpenProcess(0x1000 | 0x10, False, pid)
        if not handle:
            continue
        try:
            rec = Counters()
            rec.cb = c.sizeof(rec)
            if c.windll.psapi.GetProcessMemoryInfo(w.HANDLE(handle), c.byref(rec), rec.cb):
                resident += rec.ws
                commit += rec.private
        finally:
            kernel.CloseHandle(w.HANDLE(handle))
    return round(resident / 1048576, 1), round(commit / 1048576, 1)
