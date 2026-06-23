from dataclasses import dataclass, field


@dataclass
class RoutingEvalResult:
    total: int
    correct: int
    accuracy: float
    mismatches: list[dict] = field(default_factory=list)


def run_routing_eval(*, classifier, golden) -> RoutingEvalResult:
    """Run each golden inquiry through the async classifier; score routing accuracy."""
    import asyncio

    async def _run():
        correct = 0
        mismatches = []
        for item in golden:
            actual = await classifier(item["inquiry"])
            if actual == item["expected_route"]:
                correct += 1
            else:
                mismatches.append({"inquiry": item["inquiry"],
                                   "expected": item["expected_route"], "actual": actual})
        total = len(golden)
        accuracy = correct / total if total else 0.0
        return RoutingEvalResult(total=total, correct=correct,
                                 accuracy=accuracy, mismatches=mismatches)

    return asyncio.run(_run())
