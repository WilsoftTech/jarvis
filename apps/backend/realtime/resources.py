"""Windows resource sampling for this process and its descendants. Reads counters only."""

import asyncio
import ctypes
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass, field

_QUERY = 0x1000 | 0x0010  # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ
_SNAPSHOT = 0x00000002  # TH32CS_SNAPPROCESS


class _Entry(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("usage", wintypes.DWORD),
        ("pid", wintypes.DWORD),
        ("heap", ctypes.c_size_t),
        ("module", wintypes.DWORD),
        ("threads", wintypes.DWORD),
        ("parent", wintypes.DWORD),
        ("priority", ctypes.c_long),
        ("flags", wintypes.DWORD),
        ("name", ctypes.c_wchar * 260),
    ]


class _Memory(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("faults", wintypes.DWORD),
        ("peak", ctypes.c_size_t),
        ("working", ctypes.c_size_t),
        *((name, ctypes.c_size_t) for name in ("qpp", "qp", "qpn", "qn", "page", "peakpage")),
    ]


def _kernel():
    if sys.platform != "win32":
        raise OSError("Resource sampling requires Windows")
    return ctypes.WinDLL("kernel32", use_last_error=True)


def _created(kernel, pid: int) -> int | None:
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        times = [ctypes.c_ulonglong() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *map(ctypes.byref, times)):
            return None
        return times[0].value
    finally:
        kernel.CloseHandle(handle)


def descendants(root: int) -> set[int]:
    """Process IDs below root. A child must start after its parent, because stale parent IDs
    of unrelated processes can match a reused ID."""
    kernel = _kernel()
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = kernel.CreateToolhelp32Snapshot(_SNAPSHOT, 0)
    if snapshot in (None, wintypes.HANDLE(-1).value):
        raise OSError("Process snapshot unavailable")
    parents: dict[int, int] = {}
    try:
        entry = _Entry(size=ctypes.sizeof(_Entry))
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            parents[entry.pid] = entry.parent
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    kernel.OpenProcess.restype = wintypes.HANDLE
    started = {root: _created(kernel, root)}
    found: set[int] = set()
    frontier = {root}
    while frontier:
        nearby = {
            pid: parent
            for pid, parent in parents.items()
            if parent in frontier and pid not in found and pid != root
        }
        frontier = set()
        for pid, parent in nearby.items():
            started[pid] = _created(kernel, pid)
            if None not in (started[pid], started[parent]) and started[pid] >= started[parent]:
                frontier.add(pid)
        found |= frontier
    return found


def usage(pid: int) -> tuple[int, float] | None:
    """Working set bytes and CPU seconds, or None if the process is gone or inaccessible."""
    kernel = _kernel()
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(_QUERY, False, pid)
    if not handle:
        return None
    try:
        memory = _Memory(size=ctypes.sizeof(_Memory))
        times = [ctypes.c_ulonglong() for _ in range(4)]
        if not kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(memory), memory.size):
            return None
        if not kernel.GetProcessTimes(handle, *map(ctypes.byref, times)):
            return None
        return memory.working, (times[2].value + times[3].value) / 10_000_000
    finally:
        kernel.CloseHandle(handle)


@dataclass
class Sampler:
    """Peak combined working set and observed CPU time. Short-lived children may be missed."""

    interval: float = 0.1
    peak_bytes: int = 0
    peak_children: int = 0
    cpu: dict[int, float] = field(default_factory=dict)

    def sample(self) -> int:
        root = os.getpid()
        children = descendants(root)
        total = 0
        for pid in {root} | children:
            reading = usage(pid)
            if reading:
                total += reading[0]
                self.cpu[pid] = max(self.cpu.get(pid, 0.0), reading[1])
        self.peak_bytes = max(self.peak_bytes, total)
        self.peak_children = max(self.peak_children, len(children))
        return len(children)

    async def run(self) -> None:
        while True:
            self.sample()
            await asyncio.sleep(self.interval)

    def summary(self) -> dict:
        return {
            "peak_working_set_mib": round(self.peak_bytes / 2**20, 1),
            "peak_child_processes": self.peak_children,
            "observed_cpu_s": round(sum(self.cpu.values()), 2),
        }
