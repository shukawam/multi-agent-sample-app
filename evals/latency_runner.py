"""レイテンシ評価のランナー。

各問い合わせのエンドツーエンド処理時間を計測し、レイテンシ予算（budget_s）超過件数を集計する。
p95 レイテンシや最大レイテンシも記録するため、外れ値の検出に使える。
"""

import time
from dataclasses import dataclass, field


@dataclass
class LatencyEvalResult:
    """レイテンシ評価の集計結果。

    Attributes:
        total: 計測した問い合わせの総件数。
        budget_s: レイテンシ予算（秒）。この値を超えると breach 扱い。
        breaches: 予算超過した件数。
        max_s: 計測した中の最大レイテンシ（秒）。
        p95_s: 95 パーセンタイルのレイテンシ（秒）。
        slow: 予算超過した問い合わせと実測秒数のリスト。
    """

    total: int
    budget_s: float
    breaches: int
    max_s: float
    p95_s: float
    slow: list[dict] = field(default_factory=list)


def _percentile(values: list[float], pct: float) -> float:
    """ソート済みリストから pct パーセンタイル値を返す。

    統計ライブラリに依存せず、評価ハーネスを軽量に保つためのシンプルな実装。
    """
    if not values:
        return 0.0
    ordered = sorted(values)
    # インデックスが範囲外にならないよう min でクリップする。
    idx = min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))
    return ordered[idx]


def run_latency_eval(*, handler, golden, budget_s) -> LatencyEvalResult:
    """各問い合わせをハンドラに通して処理時間を計測し、レイテンシ予算超過件数を算出する。

    `time.monotonic` を使うことでシステム時刻の変更やスリープの影響を受けにくくしている。
    `asyncio.run` でラップしているため、呼び出し側テストは同期 `def` のまま利用できる。

    Args:
        handler: `async def (inquiry: str) -> str` のシグネチャを持つ tech-support ハンドラ。
        golden: 計測対象の問い合わせリスト（LATENCY_GOLDEN 等）。
        budget_s: レイテンシ予算（秒）。

    Returns:
        予算超過件数・p95・最大レイテンシを含む LatencyEvalResult。
    """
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
                # 予算超過した問い合わせを記録する（CLI の SLOW 出力に使われる）。
                slow.append({"inquiry": inquiry, "seconds": round(elapsed, 3)})
        return LatencyEvalResult(
            total=len(golden), budget_s=budget_s, breaches=len(slow),
            max_s=(max(durations) if durations else 0.0),
            p95_s=_percentile(durations, 95), slow=slow)

    return asyncio.run(_run())
