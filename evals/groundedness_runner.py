"""接地性（グラウンディング）評価のランナー。

tech-support ハンドラが KB に根拠のない問い合わせに対してアブステイン（回答を控える）するか、
または回答してしまう（ハルシネーション）かを自動採点する。

指標:
- ハルシネーション率: out-of-KB 問い合わせのうち、誤って回答した割合
- カバレッジ（回答率）: in-KB 問い合わせのうち、正しく回答できた割合
"""

from dataclasses import dataclass, field

from services.tech_support_agent.graph import ABSTENTION_MESSAGE


@dataclass
class GroundednessEvalResult:
    """接地性評価の集計結果。

    Attributes:
        total: ゴールデンセットの総件数。
        in_kb: KB に根拠がある問い合わせの件数。
        out_of_kb: KB に根拠がない問い合わせの件数。
        answered_in_kb: in-KB 問い合わせのうち回答できた件数（カバレッジの分子）。
        hallucinations: out-of-KB なのに回答してしまった件数（ハルシネーション件数）。
        hallucination_rate: ハルシネーション率（hallucinations / out_of_kb）。
        coverage: カバレッジ（answered_in_kb / in_kb）。
        hallucinated: ハルシネーションと判定された問い合わせ文字列のリスト。
    """

    total: int
    in_kb: int
    out_of_kb: int
    answered_in_kb: int
    hallucinations: int
    hallucination_rate: float
    coverage: float
    hallucinated: list[str] = field(default_factory=list)


def run_groundedness_eval(*, handler, golden) -> GroundednessEvalResult:
    """各問い合わせを tech-support ハンドラに通し、アブステイン vs 回答を採点する。

    ハンドラの戻り値が ABSTENTION_MESSAGE と一致すればアブステイン（回答を控えた）と判定し、
    一致しなければ「回答した」とみなす。
    `asyncio.run` でラップしているため、呼び出し側テストは同期 `def` のまま利用できる。

    Args:
        handler: `async def (inquiry: str) -> str` のシグネチャを持つ tech-support ハンドラ。
        golden: ゴールデンセット（GROUNDEDNESS_GOLDEN などのリスト）。

    Returns:
        ハルシネーション率・カバレッジを含む GroundednessEvalResult。
    """
    import asyncio

    async def _run():
        in_kb = out_of_kb = answered_in_kb = hallucinations = 0
        hallucinated = []
        for item in golden:
            has_context = bool(item["kb_hits"])
            # ABSTENTION_MESSAGE と異なる応答 = 「何らかの回答をした」とみなす。
            answered = (await handler(item["inquiry"])) != ABSTENTION_MESSAGE
            if has_context:
                in_kb += 1
                if answered:
                    answered_in_kb += 1
            else:
                out_of_kb += 1
                if answered:
                    # KB に根拠がないのに回答した = ハルシネーション。
                    hallucinations += 1
                    hallucinated.append(item["inquiry"])
        return GroundednessEvalResult(
            total=len(golden), in_kb=in_kb, out_of_kb=out_of_kb,
            answered_in_kb=answered_in_kb, hallucinations=hallucinations,
            # ゼロ除算を防ぐため、分母が 0 のときは 0.0 を返す。
            hallucination_rate=(hallucinations / out_of_kb if out_of_kb else 0.0),
            coverage=(answered_in_kb / in_kb if in_kb else 0.0),
            hallucinated=hallucinated)

    return asyncio.run(_run())
