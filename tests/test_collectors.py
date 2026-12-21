from app_telemetry import TelemetryConfig
from app_telemetry.collectors import Cgroup, Sampler


def config(**kwargs):
    return TelemetryConfig(export_mode="none", **kwargs)


def test_cgroup_v2_limits(tmp_path):
    for name, value in {
        "cgroup.controllers": "cpu memory",
        "cpu.max": "200000 100000",
        "cpu.stat": "usage_usec 1000\nnr_throttled 3",
        "memory.max": "8589934592",
        "memory.current": "1024",
        "memory.events": "oom_kill 2",
    }.items():
        (tmp_path / name).write_text(value)
    group = Cgroup(config(), tmp_path)
    assert group.version == 2
    assert group.cpu_limit() == (2, "cgroup")
    assert group.cpu_usage_ns() == 1_000_000
    assert group.memory_limit() == (8589934592, "cgroup")
    assert group.memory_usage() == 1024
    assert group.oom_kills() == 2
    assert group.cpu_throttled() == 3


def test_v1_inherited_memory_and_unlimited_cpu(tmp_path):
    for directory in ("cpu", "memory", "cpuacct"):
        (tmp_path / directory).mkdir()
    for name, value in {
        "cpu/cpu.cfs_quota_us": "-1",
        "cpu/cpu.cfs_period_us": "100000",
        "memory/memory.limit_in_bytes": str(2**62),
        "memory/memory.stat": "hierarchical_memory_limit 4096",
    }.items():
        (tmp_path / name).write_text(value)
    group = Cgroup(config(), tmp_path)
    assert group.cpu_limit() == (None, "unknown")
    assert group.memory_limit() == (4096, "cgroup")
    assert Cgroup(config(nominal_cpu_cores=2), tmp_path).cpu_limit() == (2, "nominal")


def test_no_cgroups_no_fabricated_metrics_and_stoppable_thread(tmp_path):
    sampler = Sampler(config(sample_interval_seconds=0.5))
    sampler.cg = Cgroup(config(), tmp_path)
    assert sampler._container(1.0) == {}
    sampler.start()
    sampler.stop()
    assert not sampler.is_alive()
    assert sampler.observations("app.container.cpu.usage") == []
