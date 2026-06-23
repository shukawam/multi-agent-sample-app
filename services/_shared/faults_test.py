import time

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


def test_maybe_bloat_context_noop_when_disabled(monkeypatch):
    monkeypatch.delenv("SEED_COST_BLOAT", raising=False)
    assert faults.maybe_bloat_context("ctx") == "ctx"


def test_maybe_bloat_context_inflates_when_enabled(monkeypatch):
    monkeypatch.setenv("SEED_COST_BLOAT", "true")
    monkeypatch.setenv("COST_BLOAT_REPEAT", "10")
    out = faults.maybe_bloat_context("ctx")
    assert len(out) > 10 * len("ctx")


def test_env_float_falls_back_on_non_numeric(monkeypatch):
    monkeypatch.setenv("MCP_LATENCY_SECONDS", "abc")
    monkeypatch.setenv("SEED_MCP_LATENCY", "true")
    assert faults.latency_seconds() == 2.0  # default, not a crash


def test_env_int_falls_back_on_non_numeric(monkeypatch):
    monkeypatch.setenv("COST_BLOAT_REPEAT", "xyz")
    assert faults._env_int("COST_BLOAT_REPEAT", 20) == 20
