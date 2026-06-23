from services._shared import faults


def test_is_fault_enabled_default_off(monkeypatch):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    assert faults.is_fault_enabled("misrouting") is False


def test_is_fault_enabled_truthy_values(monkeypatch):
    for val in ("1", "true", "TRUE", "yes"):
        monkeypatch.setenv("SEED_MISROUTING", val)
        assert faults.is_fault_enabled("misrouting") is True


def test_is_fault_enabled_falsey(monkeypatch):
    monkeypatch.setenv("SEED_MISROUTING", "0")
    assert faults.is_fault_enabled("misrouting") is False


def test_active_faults_lists_enabled(monkeypatch):
    monkeypatch.setenv("SEED_MISROUTING", "true")
    assert "misrouting" in faults.active_faults()


import time


def test_latency_seconds_zero_when_disabled(monkeypatch):
    monkeypatch.delenv("SEED_MCP_LATENCY", raising=False)
    assert faults.latency_seconds() == 0.0


def test_latency_seconds_reads_env(monkeypatch):
    monkeypatch.setenv("SEED_MCP_LATENCY", "true")
    monkeypatch.setenv("MCP_LATENCY_SECONDS", "0.5")
    assert faults.latency_seconds() == 0.5


async def test_maybe_inject_latency_sleeps_when_enabled(monkeypatch):
    monkeypatch.setenv("SEED_MCP_LATENCY", "true")
    monkeypatch.setenv("MCP_LATENCY_SECONDS", "0.05")
    start = time.monotonic()
    await faults.maybe_inject_latency()
    assert time.monotonic() - start >= 0.05


async def test_maybe_inject_latency_noop_when_disabled(monkeypatch):
    monkeypatch.delenv("SEED_MCP_LATENCY", raising=False)
    start = time.monotonic()
    await faults.maybe_inject_latency()
    assert time.monotonic() - start < 0.02
