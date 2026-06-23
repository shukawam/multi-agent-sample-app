"""Toggle seeded failure modes via environment flags (never hard-coded).

A fault named ``misrouting`` is enabled when ``SEED_MISROUTING`` is truthy.
This keeps teaching problems opt-in and observable rather than baked into code.
"""

import asyncio
import os

KNOWN_FAULTS = ["misrouting", "hallucination", "mcp_latency", "cost_bloat"]
_TRUTHY = {"1", "true", "yes"}


def is_fault_enabled(name: str) -> bool:
    return os.getenv(f"SEED_{name.upper()}", "").strip().lower() in _TRUTHY


def active_faults() -> list[str]:
    return [name for name in KNOWN_FAULTS if is_fault_enabled(name)]


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def latency_seconds() -> float:
    """Injected MCP latency in seconds (0 when the fault is off)."""
    if not is_fault_enabled("mcp_latency"):
        return 0.0
    return _env_float("MCP_LATENCY_SECONDS", 2.0)


def maybe_bloat_context(context: str) -> str:
    """Pad the prompt context with redundant text when SEED_COST_BLOAT is on.

    Simulates an agent that wastefully stuffs the prompt, inflating input tokens
    (visible on gen_ai.usage.input_tokens and Kong ai_llm_tokens_total).
    """
    if not is_fault_enabled("cost_bloat"):
        return context
    repeat = _env_int("COST_BLOAT_REPEAT", 20)
    boilerplate = (
        "Additional reference material (verbose, largely irrelevant to the question). "
    )
    return (context + "\n" + boilerplate) * max(1, repeat)


async def maybe_inject_latency() -> None:
    """Sleep the configured injected latency when SEED_MCP_LATENCY is on."""
    seconds = latency_seconds()
    if seconds > 0:
        await asyncio.sleep(seconds)
