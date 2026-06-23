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
