"""Toggle seeded failure modes via environment flags (never hard-coded).

A fault named ``misrouting`` is enabled when ``SEED_MISROUTING`` is truthy.
This keeps teaching problems opt-in and observable rather than baked into code.
"""

import os

KNOWN_FAULTS = ["misrouting", "hallucination"]
_TRUTHY = {"1", "true", "yes"}


def is_fault_enabled(name: str) -> bool:
    return os.getenv(f"SEED_{name.upper()}", "").strip().lower() in _TRUTHY


def active_faults() -> list[str]:
    return [name for name in KNOWN_FAULTS if is_fault_enabled(name)]
