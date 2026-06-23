import time
from dataclasses import dataclass, field


@dataclass
class LatencyEvalResult:
    total: int
    budget_s: float
    breaches: int
    max_s: float
    p95_s: float
    slow: list[dict] = field(default_factory=list)


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))
    return ordered[idx]


def run_latency_eval(*, handler, golden, budget_s) -> LatencyEvalResult:
    """Time each inquiry through the handler; count latency-budget breaches."""
    import asyncio

    async def _run():
        durations = []
        slow = []
        for inquiry in golden:
            start = time.monotonic()
            await handler(inquiry)
            elapsed = time.monotonic() - start
            durations.append(elapsed)
            if elapsed > budget_s:
                slow.append({"inquiry": inquiry, "seconds": round(elapsed, 3)})
        return LatencyEvalResult(
            total=len(golden), budget_s=budget_s, breaches=len(slow),
            max_s=(max(durations) if durations else 0.0),
            p95_s=_percentile(durations, 95), slow=slow)

    return asyncio.run(_run())
