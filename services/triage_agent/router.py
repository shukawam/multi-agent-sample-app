"""triage エージェントの意図分類とルーティングロジック。

役割: ユーザーの問い合わせ文を LLM で分類し、適切な下流エージェント
（tech / billing / returns）へ A2A で委譲する。

仕込み問題:
- SEED_MISROUTING=true にすると劣化プロンプト（_MISROUTING_SYSTEM）を使い、
  意図分類の精度を意図的に落とす。誤ルーティングは support.fault="misrouting"
  属性と support.route 属性で Tempo 上から観測できる。
"""

from collections.abc import Awaitable, Callable

from services._shared.a2a_client import AgentClient
from services._shared.faults import is_fault_enabled
from services._shared.llm import LLMClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("triage-agent")

# 正常系プロンプト: ルートキーを正確に列挙し、トピックを考慮して分類させる。
_GOOD_SYSTEM = ("Classify the support request into exactly one route key from: {routes}. "
                "Consider the topic carefully. Reply with only the route key, nothing else.")

# 仕込み問題（誤ルーティング）用プロンプト: 曖昧な指示で最初のルートに偏らせる。
# SEED_MISROUTING=true で有効化され、分類精度が意図的に低下する。
# どのルートに飛んだかは support.route 属性で追跡できる。
_MISROUTING_SYSTEM = ("Pick one of: {routes}. Reply with only one word. "
                      "If unsure, just say the first one.")


def build_classifier(*, llm: LLMClient, model: str,
                     routes: list[str]) -> Callable[[str], Awaitable[str]]:
    """意図分類クロージャを構築して返す。

    Args:
        llm: LLM クライアント（Kong AI Gateway 経由）。
        model: 使用するモデル名（例: "gpt-4o-mini"）。
        routes: ルーティング先のキー一覧（例: ["tech", "billing", "returns"]）。

    Returns:
        テキストを受け取りルートキーを返す非同期関数。

    Note:
        lower_to_key で大文字小文字を正規化しているのは、LLM が "Tech" や "TECH"
        のように返してもマッチさせるため（case-insensitive ルート照合）。
        LLM の返答がどのキーにも一致しない場合は routes[0] をデフォルトとして使う。
    """
    # LLM の出力を小文字に正規化してルートキーに逆引きするマップ。
    # 例: {"tech": "tech", "billing": "billing", "returns": "returns"}
    lower_to_key = {r.lower(): r for r in routes}
    # マッチしない場合のフォールバック（先頭のルートキー）。
    default_key = routes[0]
    routes_str = ", ".join(routes)

    async def classify(text: str) -> str:
        """テキストを LLM に渡して分類し、ルートキーを返す。"""
        # フォルトが有効なら劣化プロンプトに切り替える。
        template = _MISROUTING_SYSTEM if is_fault_enabled("misrouting") else _GOOD_SYSTEM
        system = template.format(routes=routes_str)
        resp = await llm.chat(model=model, system=system, prompt=text)
        # strip().lower() で前後の空白と大文字小文字を正規化してからマッチ。
        return lower_to_key.get(resp.text.strip().lower(), default_key)

    return classify


def build_handler(*, llm: LLMClient, model: str,
                  downstreams: dict[str, AgentClient]) -> Callable[[str], Awaitable[str]]:
    """triage ハンドラクロージャを構築して返す。

    Args:
        llm: LLM クライアント。
        model: 分類に使うモデル名。
        downstreams: ルートキー → 下流エージェントの AgentClient マップ。

    Returns:
        問い合わせテキストを受け取り、下流エージェントの回答を返す非同期関数。
    """
    classify = build_classifier(llm=llm, model=model, routes=list(downstreams))

    async def handler(text: str) -> str:
        """問い合わせを分類し、適切な下流エージェントへ委譲する。

        "invoke_agent triage-agent" スパンの中に、LLM 分類呼び出しスパン（llm.chat）と
        下流エージェントへの A2A 呼び出しスパン（downstreams[route].ask）が子として並ぶ。
        これにより Tempo 上で「分類→委譲」の流れを1トレースで追跡できる。
        """
        with _tracer.start_as_current_span("invoke_agent triage-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "triage-agent")
            # 誤ルーティングフォルトが有効な場合は support.fault 属性を付与。
            # Grafana でこの属性をフィルタすることで問題の発生を検知できる。
            if is_fault_enabled("misrouting"):
                span.set_attribute(A.SUPPORT_FAULT, "misrouting")
            route = await classify(text)
            # 実際にどのルートを選んだかを support.route 属性として記録。
            # 正常時と誤ルーティング時の分布比較に使う。
            span.set_attribute(A.SUPPORT_ROUTE, route)
            # 選択したルートの下流エージェントへ A2A で委譲する。
            # traceparent ヘッダにより同一トレースIDが伝播し、下流スパンが子になる。
            return await downstreams[route].ask(text)
    return handler
