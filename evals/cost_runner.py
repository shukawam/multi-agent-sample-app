"""コスト評価のランナー。

各問い合わせのプロンプト入力トークン数を RecordingTokenLLMClient から読み取り、
トークン予算（token_budget）超過件数を集計する。
p95 や最大トークン数も記録するため、外れ値の検出に使える。
"""

import asyncio
from dataclasses import dataclass, field


@dataclass
class CostEvalResult:
    """コスト評価の集計結果。

    Attributes:
        total: ゴールデンセットの総件数。
        token_budget: 入力トークン予算。この値を超えると breach 扱い。
        breaches: 予算超過した件数。
        max_tokens: 計測した中の最大入力トークン数。
        p95_tokens: 95 パーセンタイルの入力トークン数。
        expensive: 予算超過した問い合わせと実際のトークン数のリスト。
    """

    total: int
    token_budget: int
    breaches: int
    max_tokens: int
    p95_tokens: int
    expensive: list[dict] = field(default_factory=list)


def _percentile(values, pct):
    """ソート済みリストから pct パーセンタイル値を返す（整数版）。"""
    if not values:
        return 0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))
    return ordered[idx]


def run_cost_eval(*, handler, golden, token_budget, token_log) -> CostEvalResult:
    """各問い合わせをハンドラに通し、記録された入力トークン数からトークン予算超過件数を算出する。

    token_log は RecordingTokenLLMClient.input_tokens_log を渡すことで、
    `chat` が呼ばれるたびに記録されたトークン数を参照できる。
    実行前に token_log をクリアして前回の結果が混入しないようにしている。

    Args:
        handler: `async def (inquiry: str) -> str` のシグネチャを持つ tech-support ハンドラ。
        golden: コスト計測対象の問い合わせリスト（COST_GOLDEN 等）。
        token_budget: 入力トークン予算。
        token_log: RecordingTokenLLMClient.input_tokens_log（呼び出し後に値が詰まるリスト）。

    Returns:
        予算超過件数・p95・最大トークン数を含む CostEvalResult。
    """
    # 前回の評価結果が残らないようにリストをクリアしてから実行する。
    token_log.clear()

    async def _run():
        for inquiry in golden:
            await handler(inquiry)

    asyncio.run(_run())
    tokens = list(token_log)
    # golden と tokens の長さが一致しない場合に備えて min でクリップする。
    expensive = [{"inquiry": golden[i], "tokens": tokens[i]}
                 for i in range(min(len(golden), len(tokens))) if tokens[i] > token_budget]
    return CostEvalResult(
        total=len(golden), token_budget=token_budget, breaches=len(expensive),
        max_tokens=(max(tokens) if tokens else 0),
        p95_tokens=_percentile(tokens, 95), expensive=expensive)
