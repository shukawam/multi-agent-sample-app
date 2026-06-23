"""Toggle seeded failure modes via environment flags (never hard-coded).

A fault named ``misrouting`` is enabled when ``SEED_MISROUTING`` is truthy.
This keeps teaching problems opt-in and observable rather than baked into code.
"""

import asyncio
import os

KNOWN_FAULTS = ["misrouting", "hallucination", "mcp_latency"]
_TRUTHY = {"1", "true", "yes"}


def is_fault_enabled(name: str) -> bool:
    return os.getenv(f"SEED_{name.upper()}", "").strip().lower() in _TRUTHY


def active_faults() -> list[str]:
    return [name for name in KNOWN_FAULTS if is_fault_enabled(name)]


def latency_seconds() -> float:
    """Injected MCP latency in seconds (0 when the fault is off)."""
    if not is_fault_enabled("mcp_latency"):
        return 0.0
    return float(os.getenv("MCP_LATENCY_SECONDS", "2.0"))


async def maybe_inject_latency() -> None:
    """Sleep the configured injected latency when SEED_MCP_LATENCY is on."""
    seconds = latency_seconds()
    if seconds > 0:
        await asyncio.sleep(seconds)
