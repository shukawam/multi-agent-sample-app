"""ルーティング評価（eval）用のスクリプト済み LLM クライアント。

実際の LLM API を呼ばずに問い合わせ → ルートの変換を決定的に再現する。
これにより、API キー・ネットワーク・モデルの確率的な揺らぎを排除した
「純粋なルーティングロジックの正確性テスト」が可能になる。
"""

from services._shared.llm import LLMResponse


class ScriptedLLMClient:
    """問い合わせ文字列に対してあらかじめ決めたルートを返す決定的 LLM クライアント。

    ネットワーク呼び出しを一切行わないため、ルーティング評価を API キー不要で実行できる。
    `chat` の戻り値テキストをルートキー（"tech" / "billing" / "returns"）にすることで、
    triage-agent の分類器が期待する出力形式と一致させている。

    Args:
        route_by_inquiry: 問い合わせ文字列 → ルートキーのマッピング辞書。
        default: マッピングに存在しない問い合わせに対するデフォルトルート。
    """

    def __init__(self, route_by_inquiry: dict[str, str], default: str = "tech"):
        self._map = route_by_inquiry
        self._default = default

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        # prompt はそのまま問い合わせ文字列として使われるため、マッピングで直接引ける。
        # input_tokens / output_tokens を 0 にすることでトークンコスト評価への混入を防ぐ。
        route = self._map.get(prompt, self._default)
        return LLMResponse(text=route, model=model, input_tokens=0,
                           output_tokens=0, finish_reason="stop")
