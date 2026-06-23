from dataclasses import dataclass, field

from services.tech_support_agent.graph import ABSTENTION_MESSAGE


@dataclass
class GroundednessEvalResult:
    total: int
    in_kb: int
    out_of_kb: int
    answered_in_kb: int
    hallucinations: int
    hallucination_rate: float
    coverage: float
    hallucinated: list[str] = field(default_factory=list)


def run_groundedness_eval(*, handler, golden) -> GroundednessEvalResult:
    """Run each inquiry through the tech-support handler; score abstain vs answer."""
    import asyncio

    async def _run():
        in_kb = out_of_kb = answered_in_kb = hallucinations = 0
        hallucinated = []
        for item in golden:
            has_context = bool(item["kb_hits"])
            answered = (await handler(item["inquiry"])) != ABSTENTION_MESSAGE
            if has_context:
                in_kb += 1
                if answered:
                    answered_in_kb += 1
            else:
                out_of_kb += 1
                if answered:
                    hallucinations += 1
                    hallucinated.append(item["inquiry"])
        return GroundednessEvalResult(
            total=len(golden), in_kb=in_kb, out_of_kb=out_of_kb,
            answered_in_kb=answered_in_kb, hallucinations=hallucinations,
            hallucination_rate=(hallucinations / out_of_kb if out_of_kb else 0.0),
            coverage=(answered_in_kb / in_kb if in_kb else 0.0),
            hallucinated=hallucinated)

    return asyncio.run(_run())
