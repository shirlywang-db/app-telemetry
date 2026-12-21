"""Container/process collectors derived from Yash Balar's Application prototype.

Uses cgroup v2, then v1; never substitutes node capacity for container limits.
Callbacks return cached samples. Process inspection is confined to this worker's tree.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from pathlib import Path

import psutil
from opentelemetry.metrics import Observation

from .config import TelemetryConfig

UNLIMITED = 2**60


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _kv(path: Path) -> dict[str, str]:
    return dict(line.split(None, 1) for line in (_read(path) or "").splitlines() if " " in line)


class Cgroup:
    def __init__(self, config: TelemetryConfig, root: Path = Path("/sys/fs/cgroup")):
        self.config = config
        self.root = root
        self.version = (
            2
            if (root / "cgroup.controllers").exists()
            else (1 if (root / "memory").exists() else 0)
        )
        if self.version == 2:
            for line in (_read(Path("/proc/self/cgroup")) or "").splitlines():
                if line.startswith("0::"):
                    relative = line[3:].lstrip("/")
                    candidate = root / relative
                    if ".." not in Path(relative).parts and (candidate / "cpu.stat").exists():
                        self.root = candidate

    def cpu_usage_ns(self) -> int | None:
        value = (
            _kv(self.root / "cpu.stat").get("usage_usec")
            if self.version == 2
            else _read(self.root / "cpuacct/cpuacct.usage")
        )
        return int(value) * (1000 if self.version == 2 else 1) if value else None

    def cpu_limit(self) -> tuple[float | None, str]:
        if self.version == 2:
            parts = (_read(self.root / "cpu.max") or "max").split()
            if len(parts) == 2 and parts[0] != "max" and int(parts[1]) > 0 and int(parts[0]) > 0:
                return int(parts[0]) / int(parts[1]), "cgroup"
        elif self.version == 1:
            quota = _read(self.root / "cpu/cpu.cfs_quota_us")
            period = _read(self.root / "cpu/cpu.cfs_period_us")
            if quota and period and int(quota) > 0 and int(period) > 0:
                return int(quota) / int(period), "cgroup"
        return (
            self.config.nominal_cpu_cores,
            "nominal" if self.config.nominal_cpu_cores else "unknown",
        )

    def memory_usage(self) -> int | None:
        value = _read(
            self.root / ("memory.current" if self.version == 2 else "memory/memory.usage_in_bytes")
        )
        return int(value) if value else None

    def memory_limit(self) -> tuple[int | None, str]:
        if self.version == 2:
            value = _read(self.root / "memory.max")
            if value and value != "max" and 0 < int(value) < UNLIMITED:
                return int(value), "cgroup"
        elif self.version == 1:
            values = [
                _read(self.root / "memory/memory.limit_in_bytes"),
                _kv(self.root / "memory/memory.stat").get("hierarchical_memory_limit"),
            ]
            limits = [int(value) for value in values if value and 0 < int(value) < UNLIMITED]
            if limits:
                return min(limits), "cgroup"
        return (
            self.config.nominal_memory_bytes,
            "nominal" if self.config.nominal_memory_bytes else "unknown",
        )

    def oom_kills(self) -> int | None:
        values = _kv(
            self.root / ("memory.events" if self.version == 2 else "memory/memory.oom_control")
        )
        return int(values["oom_kill"]) if "oom_kill" in values else None

    def cpu_throttled(self) -> int | None:
        values = _kv(self.root / ("cpu.stat" if self.version == 2 else "cpu/cpu.stat"))
        return int(values["nr_throttled"]) if "nr_throttled" in values else None


def _role(process: psutil.Process, own_pid: int) -> str:
    if process.pid == own_pid:
        return "host"
    name = process.name().lower()
    if "claude" in name:
        return "claude-cli"
    if name.startswith("node"):
        return "node"
    if name.startswith("python"):
        return "python"
    return "other"


class Sampler(threading.Thread):
    def __init__(self, config: TelemetryConfig):
        super().__init__(name="app-telemetry-sampler", daemon=True)
        self.config = config
        self.cg = Cgroup(config)
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.snapshot: dict[str, tuple[float, dict]] = {}
        self.processes: list[dict] = []
        self.previous_cpu = None
        self.previous_processes = {}
        self.previous_process_time = None
        self.memory_window = deque(
            maxlen=math.ceil(config.export_interval_ms / 1000 / config.sample_interval_seconds) + 1
        )
        self.started_at = time.monotonic()
        self.errors = 0

    def run(self) -> None:
        while not self.stopped.is_set():
            started, cpu_started = time.monotonic(), time.thread_time()
            try:
                snapshot = self._container(started)
                processes = self._processes(started)
                snapshot["app.telemetry.collector.cpu"] = (
                    (time.thread_time() - cpu_started) / self.config.sample_interval_seconds,
                    {},
                )
                snapshot["app.telemetry.sample_errors"] = (self.errors, {})
                snapshot["app.uptime"] = (started - self.started_at, {})
                with self.lock:
                    self.snapshot, self.processes = snapshot, processes
            except (OSError, ValueError, psutil.Error):
                self.errors += 1
                with self.lock:
                    self.snapshot = {"app.telemetry.sample_errors": (self.errors, {})}
                    self.processes = []
            self.stopped.wait(
                max(0.1, self.config.sample_interval_seconds - (time.monotonic() - started))
            )

    def _container(self, now: float) -> dict:
        output = {}
        cpu = self.cg.cpu_usage_ns()
        cores, cpu_source = self.cg.cpu_limit()
        if cores:
            output["app.container.cpu.limit"] = (cores, {"limit.source": cpu_source})
        if cpu is not None and self.previous_cpu:
            previous_time, previous_cpu = self.previous_cpu
            usage = max(0.0, (cpu - previous_cpu) / 1e9 / max(now - previous_time, 1e-6))
            output["app.container.cpu.usage"] = (usage, {})
            if cores:
                output["app.container.cpu.utilization"] = (
                    usage / cores,
                    {"limit.source": cpu_source},
                )
        if cpu is not None:
            self.previous_cpu = (now, cpu)
        memory, (limit, source) = self.cg.memory_usage(), self.cg.memory_limit()
        if limit:
            output["app.container.memory.limit"] = (limit, {"limit.source": source})
        if memory is not None:
            self.memory_window.append(memory)
            peak = max(self.memory_window)
            output["app.container.memory.usage"] = (memory, {})
            output["app.container.memory.peak"] = (peak, {})
            if limit:
                output["app.container.memory.utilization"] = (
                    peak / limit,
                    {"limit.source": source},
                )
        for name, value in (
            ("app.container.oom_kills", self.cg.oom_kills()),
            ("app.container.cpu.throttled_periods", self.cg.cpu_throttled()),
        ):
            if value is not None:
                output[name] = (value, {})
        return output

    def _processes(self, now: float) -> list[dict]:
        own = psutil.Process()
        processes = [own, *own.children(recursive=True)]
        elapsed = now - self.previous_process_time if self.previous_process_time else None
        output, seen = [], {}
        for process in processes[:256]:
            try:
                with process.oneshot():
                    created = process.create_time()
                    times = process.cpu_times()
                    cpu = times.user + times.system
                    previous = self.previous_processes.get((process.pid, created))
                    usage = (
                        max(0.0, (cpu - previous) / elapsed)
                        if previous is not None and elapsed
                        else 0.0
                    )
                    output.append(
                        {
                            "attributes": {
                                "process.pid": process.pid,
                                "process.role": _role(process, own.pid),
                            },
                            "count": 1,
                            "threads": process.num_threads(),
                            "rss": process.memory_info().rss,
                            "cores": usage,
                        }
                    )
                    seen[(process.pid, created)] = cpu
            except psutil.Error:
                continue
        self.previous_processes, self.previous_process_time = seen, now
        return output

    def observations(self, name: str):
        with self.lock:
            value = self.snapshot.get(name)
            return [Observation(*value)] if value is not None else []

    def process_observations(self, key: str):
        with self.lock:
            return [Observation(process[key], process["attributes"]) for process in self.processes]

    def stop(self) -> None:
        self.stopped.set()
        self.join(timeout=2)


def register(meter, config: TelemetryConfig) -> Sampler:
    sampler = Sampler(config)
    gauges = {
        "app.container.cpu.usage": "{cpu}",
        "app.container.cpu.limit": "{cpu}",
        "app.container.cpu.utilization": "1",
        "app.container.memory.usage": "By",
        "app.container.memory.peak": "By",
        "app.container.memory.limit": "By",
        "app.container.memory.utilization": "1",
        "app.telemetry.collector.cpu": "{cpu}",
        "app.uptime": "s",
    }
    for name, unit in gauges.items():
        meter.create_observable_gauge(
            name, [lambda options, metric=name: sampler.observations(metric)], unit=unit
        )
    for name in (
        "app.container.oom_kills",
        "app.container.cpu.throttled_periods",
        "app.telemetry.sample_errors",
    ):
        meter.create_observable_counter(
            name, [lambda options, metric=name: sampler.observations(metric)]
        )
    for suffix, key, unit in (
        ("count", "count", "{process}"),
        ("threads", "threads", "{thread}"),
        ("memory.rss", "rss", "By"),
        ("cpu.usage", "cores", "{cpu}"),
    ):
        meter.create_observable_gauge(
            f"app.process.{suffix}",
            [lambda options, field=key: sampler.process_observations(field)],
            unit=unit,
        )
    meter.create_observable_gauge(
        "app.heartbeat", [lambda options: [Observation(1)] if not sampler.stopped.is_set() else []]
    )
    sampler.start()
    return sampler
