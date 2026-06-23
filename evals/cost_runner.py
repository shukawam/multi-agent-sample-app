import asyncio
from dataclasses import dataclass, field


@dataclass
class CostEvalResult:
    total: int
    token_budget: int
    breaches: int
    max_tokens: int
    p95_tokens: int
    expensive: list[dict] = field(default_factory=list)


def _percentile(values, pct):
    if not values:
        return 0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))
    return ordered[idx]


def run_cost_eval(*, handler, golden, token_budget, token_log) -> CostEvalResult:
    """Run each inquiry through the handler; read the recorded input tokens and
    count budget breaches. token_log is the RecordingTokenLLMClient's list."""
    token_log.clear()

    async def _run():
        for inquiry in golden:
            await handler(inquiry)

    asyncio.run(_run())
    tokens = list(token_log)
    expensive = [{"inquiry": golden[i], "tokens": tokens[i]}
                 for i in range(min(len(golden), len(tokens))) if tokens[i] > token_budget]
    return CostEvalResult(
        total=len(golden), token_budget=token_budget, breaches=len(expensive),
        max_tokens=(max(tokens) if tokens else 0),
        p95_tokens=_percentile(tokens, 95), expensive=expensive)
