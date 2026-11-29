"""Per-process CPU and memory while a generate-all run is in this process (M2).

    with ProcSampler(interval=0.2) as ps:
        ... run ...
    ps.summary()

A thread samples, every ``interval`` seconds: this process (the main process) and every child
process (the T5_WORKERS workers; spawned children appear as they start), with cumulative CPU
seconds (user + system) and RSS; the whole machine's CPU % (4 logical CPUs); and the Docker
Desktop VM (``vmmem``: the Postgres container and the rest of the VM). A process's CPU is its
last sample minus its first (a worker's CPU after its last sample, during shutdown, is lost:
at most one interval). Windows only reports the VM's CPU as one process, so "Postgres" here
is the whole VM (bb-t5-throwaway is the only container running in the idle profile).
"""

from __future__ import annotations

import threading
import time
from typing import Any

import psutil

LOGICAL = psutil.cpu_count(logical=True) or 4


def _vm() -> psutil.Process | None:
    for p in psutil.process_iter(["name"]):
        if (p.info.get("name") or "").lower().startswith("vmmem"):
            return p
    return None


def _cpu(p: psutil.Process) -> float:
    t = p.cpu_times()
    return t.user + t.system


class ProcSampler:
    def __init__(self, interval: float = 0.2) -> None:
        self.interval = interval
        self.main = psutil.Process()
        self.vm = _vm()
        self.first: dict[int, tuple[float, float]] = {}  # pid -> (t, cpu)
        self.last: dict[int, tuple[float, float]] = {}
        self.rss_peak: dict[int, float] = {}
        self.role: dict[int, str] = {}
        self.total_rss_peak = 0.0
        self.sys_pct: list[float] = []
        self.vm_first = self.vm_last = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self) -> ProcSampler:
        psutil.cpu_percent(interval=None)
        self.t0 = time.time()
        self._sample()
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._stop.set()
        self._thread.join()
        self._sample()
        self.t1 = time.time()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self._sample()
            self.sys_pct.append(psutil.cpu_percent(interval=None))

    def _sample(self) -> None:
        now = time.time()
        procs = [(self.main, "main")]
        try:
            procs += [(c, "worker") for c in self.main.children(recursive=True)]
        except psutil.Error:
            pass
        total = 0.0
        for p, role in procs:
            try:
                cpu, rss = _cpu(p), p.memory_info().rss / 2**20
            except psutil.Error:
                continue
            self.first.setdefault(p.pid, (now, cpu))
            self.last[p.pid] = (now, cpu)
            self.rss_peak[p.pid] = max(self.rss_peak.get(p.pid, 0.0), rss)
            self.role[p.pid] = role
            total += rss
        self.total_rss_peak = max(self.total_rss_peak, total)
        if self.vm is not None:
            try:
                v = (now, _cpu(self.vm))
                self.vm_first = self.vm_first or v
                self.vm_last = v
            except psutil.Error:
                self.vm = None

    def summary(self) -> dict[str, Any]:
        wall = self.t1 - self.t0
        procs = []
        for pid, (t0, c0) in self.first.items():
            t1, c1 = self.last[pid]
            procs.append({"pid": pid, "role": self.role[pid], "cpu_s": round(c1 - c0, 3),
                          "alive_s": round(t1 - t0, 3),
                          "peak_rss_mb": round(self.rss_peak[pid], 1)})
        python_cpu = sum(p["cpu_s"] for p in procs)
        sys_mean = sum(self.sys_pct) / len(self.sys_pct) if self.sys_pct else None
        machine = sys_mean / 100 * LOGICAL * wall if sys_mean is not None else None
        vm_cpu = (self.vm_last[1] - self.vm_first[1]) if self.vm_first and self.vm_last else None
        workers = [p for p in procs if p["role"] == "worker"]
        return {
            "wall_s": round(wall, 3), "interval_s": self.interval, "logical_cpus": LOGICAL,
            "processes": procs,
            "main_cpu_s": round(sum(p["cpu_s"] for p in procs if p["role"] == "main"), 3),
            "workers_cpu_s": round(sum(p["cpu_s"] for p in workers), 3),
            "python_cpu_s": round(python_cpu, 3),
            "vm_cpu_s": round(vm_cpu, 3) if vm_cpu is not None else None,
            "machine_cpu_mean_pct": round(sys_mean, 1) if sys_mean is not None else None,
            "machine_core_s": round(machine, 3) if machine is not None else None,
            "other_core_s": (round(machine - python_cpu - (vm_cpu or 0.0), 3)
                             if machine is not None else None),
            "peak_rss_main_mb": max((p["peak_rss_mb"] for p in procs if p["role"] == "main"),
                                    default=None),
            "peak_rss_worker_mb": max((p["peak_rss_mb"] for p in workers), default=None),
            "peak_rss_total_mb": round(self.total_rss_peak, 1),
        }
