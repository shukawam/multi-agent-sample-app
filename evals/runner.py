"""ルーティング評価（eval）のランナー。

ゴールデンセットの各問い合わせを分類器に通し、ルーティング正解率を算出する。
`asyncio.run` を使って同期 API として公開しているため、呼び出し側（テストコード含む）は
同期 `def` のまま利用できる。
"""

from dataclasses import dataclass, field


@dataclass
class RoutingEvalResult:
    """ルーティング評価の集計結果。

    Attributes:
        total: ゴールデンセットの総件数。
        correct: 正しくルーティングされた件数。
        accuracy: 正解率（correct / total）。
        mismatches: 誤ルーティングの詳細リスト（問い合わせ・期待値・実際の値）。
    """

    total: int
    correct: int
    accuracy: float
    mismatches: list[dict] = field(default_factory=list)


def run_routing_eval(*, classifier, golden) -> RoutingEvalResult:
    """ゴールデンセットの各問い合わせを非同期分類器に通してルーティング正解率を算出する。

    classifier は `async def (inquiry: str) -> str` のシグネチャを持つ callable。
    内部の `_run` コルーチンを `asyncio.run` でラップすることで、
    呼び出し側テストを同期 `def` のまま保てる（`pytest-asyncio` が不要）。

    Args:
        classifier: 問い合わせを受け取ってルートキーを返す非同期分類器。
        golden: ゴールデンセット（ROUTING_GOLDEN などのリスト）。

    Returns:
        正解率・誤ルーティング詳細を含む RoutingEvalResult。
    """
    import asyncio

    async def _run():
        correct = 0
        mismatches = []
        for item in golden:
            actual = await classifier(item["inquiry"])
            if actual == item["expected_route"]:
                correct += 1
            else:
                # 誤ルーティングは問い合わせ・期待値・実際の値をセットで記録する。
                mismatches.append({"inquiry": item["inquiry"],
                                   "expected": item["expected_route"], "actual": actual})
        total = len(golden)
        # total が 0 のときのゼロ除算を防ぐ。
        accuracy = correct / total if total else 0.0
        return RoutingEvalResult(total=total, correct=correct,
                                 accuracy=accuracy, mismatches=mismatches)

    return asyncio.run(_run())
