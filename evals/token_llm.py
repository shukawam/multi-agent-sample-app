"""コスト評価（eval）用のトークン記録 LLM クライアント。

実際の LLM API を呼ばずに、プロンプト長からトークン数を推定して記録する。
"""

from evals.tokens import estimate_tokens
from services._shared.llm import LLMResponse


class RecordingTokenLLMClient:
    """プロンプト長から入力トークン数を推定し、ログに記録する決定的 LLM クライアント。

    ネットワーク呼び出しを行わないため、コスト評価をプロバイダキーなしで実行できる。
    SEED_COST_BLOAT フォルトによってプロンプトが膨張した場合に input_tokens_log の値が増え、
    トークン予算超過として検出される仕組みになっている。

    Attributes:
        input_tokens_log: 各 `chat` 呼び出しで推定した入力トークン数の記録。
            コスト評価ランナーがこのリストを参照してトークン予算超過を判定する。
    """

    def __init__(self):
        self.input_tokens_log: list[int] = []

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        # prompt 長（文字数）から入力トークン数を概算して記録する。
        # SEED_COST_BLOAT が有効だとプロンプトが膨張し、この値が大きくなる。
        tokens = estimate_tokens(prompt)
        self.input_tokens_log.append(tokens)
        # output_tokens は固定値 5 で統一し、コスト評価の焦点を入力トークンのみに絞る。
        return LLMResponse(text="answer", model=model, input_tokens=tokens,
                           output_tokens=5, finish_reason="stop")
