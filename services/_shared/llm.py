"""LLM 呼び出しの共通インタフェースと 3 種類の実装（Fake / Anthropic / Gateway）。

LLMClient は Protocol（構造的サブタイピング）で定義するため、
テストでは FakeLLMClient を差し込み、本番では AnthropicLLMClient か
GatewayLLMClient を使う、という差し替えが型安全にできる。

各実装は `chat()` 呼び出し時に:
  - "chat <model>" スパンを開始して gen_ai.* 属性を付与する（スパン = トレースの1単位）
  - gen_ai.client.token.usage / gen_ai.client.operation.duration ヒストグラムを記録する
    （メトリクス = 集計して時系列で見る数値）
  - OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true の場合のみ
    プロンプト内容と応答内容をスパン属性に添付する（既定 OFF の理由: 個人情報保護）
"""

import json
import os
import time
from dataclasses import dataclass
from typing import Protocol

from services._shared.obs import attributes as A
from services._shared.obs.telemetry import capture_content_enabled, get_meter, get_tracer

# モジュールレベルで Tracer / Meter を初期化する。
# get_tracer/get_meter は init_telemetry() 後に呼ばれることが前提。
_tracer = get_tracer("llm")
_meter = get_meter("llm")

# ─── メトリクス定義 ────────────────────────────────────────────────────────────────
# ヒストグラム: LLM が消費したトークン数の分布。GEN_AI_TOKEN_TYPE 属性で入出力を区別する。
_token_usage = _meter.create_histogram(
    A.METRIC_GEN_AI_CLIENT_TOKEN_USAGE, unit="{token}",
    description="Number of tokens used in the GenAI request/response")

# ヒストグラム: LLM 呼び出し（API リクエスト～レスポンス受信）の所要時間分布。単位は秒。
_op_duration = _meter.create_histogram(
    A.METRIC_GEN_AI_CLIENT_OPERATION_DURATION, unit="s",
    description="GenAI client operation duration")


@dataclass
class LLMResponse:
    """LLM からの応答を保持するデータクラス。"""

    text: str          # 生成されたテキスト
    model: str         # 実際に応答したモデル ID（リクエスト値と異なる場合がある）
    input_tokens: int  # 入力トークン数
    output_tokens: int # 出力トークン数
    finish_reason: str # 終了理由（例: "stop", "max_tokens"）


def _record_genai_metrics(*, provider: str, model: str, resp: "LLMResponse", duration_s: float):
    """gen_ai.* メトリクスを記録する内部ヘルパ。

    operation_duration と token_usage（input/output それぞれ）を記録する。
    属性セットは OTel GenAI 規約に従い、provider / model / operation_name を含める。
    """
    base = {
        A.GEN_AI_OPERATION_NAME: "chat",
        A.GEN_AI_PROVIDER_NAME: provider,
        A.GEN_AI_REQUEST_MODEL: model,
    }
    _op_duration.record(duration_s, base)
    # input / output を同じヒストグラムに "gen_ai.token.type" ラベルで区別して記録する。
    _token_usage.record(resp.input_tokens, {**base, A.GEN_AI_TOKEN_TYPE: "input"})
    _token_usage.record(resp.output_tokens, {**base, A.GEN_AI_TOKEN_TYPE: "output"})


def _set_genai_attrs(span, *, provider, model, system, prompt, resp: "LLMResponse"):
    """現在のスパンに gen_ai.* 属性を設定する内部ヘルパ。

    スパン属性はトレースに紐付く個別リクエストの詳細情報（メトリクスとは別物）。
    メッセージ内容（プロンプト・応答）は opt-in のみ添付する。
    """
    span.set_attribute(A.GEN_AI_OPERATION_NAME, "chat")
    span.set_attribute(A.GEN_AI_PROVIDER_NAME, provider)
    span.set_attribute(A.GEN_AI_REQUEST_MODEL, model)
    span.set_attribute(A.GEN_AI_RESPONSE_MODEL, resp.model)
    span.set_attribute(A.GEN_AI_RESPONSE_FINISH_REASONS, [resp.finish_reason])
    span.set_attribute(A.GEN_AI_USAGE_INPUT_TOKENS, resp.input_tokens)
    span.set_attribute(A.GEN_AI_USAGE_OUTPUT_TOKENS, resp.output_tokens)

    # 内容キャプチャは個人情報・機密情報を含む可能性があるため既定 OFF。
    # OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true で有効化する。
    if capture_content_enabled():
        span.set_attribute(A.GEN_AI_INPUT_MESSAGES, json.dumps(
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}]))
        span.set_attribute(A.GEN_AI_OUTPUT_MESSAGES, json.dumps(
            [{"role": "assistant", "content": resp.text}]))


class LLMClient(Protocol):
    """LLM クライアントの共通インタフェース（構造的サブタイピング）。

    FakeLLMClient / AnthropicLLMClient / GatewayLLMClient はすべてこのシグネチャを満たす。
    Protocol を使うことで継承なしに型安全な差し替えが可能になる。
    """

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse: ...


class FakeLLMClient:
    """テスト用の LLM クライアント。固定の返答を即座に返す。

    実際の LLM を呼び出さないため、テストが高速・安定・無料になる。
    スパン/メトリクスは本番と同じコードパスで記録するので計装のテストにも使える。
    """

    def __init__(self, reply: str, input_tokens: int = 10, output_tokens: int = 5,
                 finish_reason: str = "stop"):
        self._reply = reply
        self._in = input_tokens
        self._out = output_tokens
        self._fin = finish_reason

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        start = time.monotonic()
        with _tracer.start_as_current_span(f"chat {model}") as span:
            resp = LLMResponse(self._reply, model, self._in, self._out, self._fin)
            _set_genai_attrs(span, provider="fake", model=model, system=system,
                             prompt=prompt, resp=resp)
            _record_genai_metrics(provider="fake", model=model, resp=resp,
                                  duration_s=time.monotonic() - start)
            return resp


class AnthropicLLMClient:
    """Anthropic SDK を直接使う LLM クライアント（Kong ゲートウェイを経由しない）。

    ゲートウェイを挟まないため、Kong 側のメトリクスには記録されないが
    OTel スパンにはトークン使用量などが記録される。
    """

    def __init__(self, client=None, max_tokens: int = 512):
        import anthropic
        self._client = client or anthropic.AsyncAnthropic()
        self._max_tokens = max_tokens

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        start = time.monotonic()
        with _tracer.start_as_current_span(f"chat {model}") as span:
            msg = await self._client.messages.create(
                model=model, max_tokens=self._max_tokens, system=system,
                messages=[{"role": "user", "content": prompt}])
            resp = LLMResponse(
                text=msg.content[0].text, model=msg.model,
                input_tokens=msg.usage.input_tokens, output_tokens=msg.usage.output_tokens,
                finish_reason=msg.stop_reason or "stop")
            _set_genai_attrs(span, provider="anthropic", model=model, system=system,
                             prompt=prompt, resp=resp)
            _record_genai_metrics(provider="anthropic", model=model, resp=resp,
                                  duration_s=time.monotonic() - start)
            return resp


class GatewayLLMClient:
    """Kong AI Gateway 経由で LLM を呼び出すクライアント（OpenAI 互換 API）。

    Kong AI Gateway が実際のプロバイダキーを注入するため、`api_key` はダミー値で構わない。
    ゲートウェイルートの設定で Anthropic / OpenAI を切り替えられるため、
    `provider` 引数で「どのプロバイダを使っているか」を OTel 属性に伝える必要がある。

    Args:
        base_url: Kong AI Gateway の OpenAI 互換エンドポイント URL。
        provider: 下流プロバイダ名（例: "anthropic", "openai"）。gen_ai.provider.name に使用。
        api_key: ゲートウェイがキーを管理するため実質未使用。デフォルト "unused"。
        client: テスト用の AsyncOpenAI インスタンス差し込み口。
        max_tokens: 生成する最大トークン数。
    """

    def __init__(self, base_url: str, provider: str, api_key: str = "unused", client=None,
                 max_tokens: int = 512):
        self._provider = provider
        self._max_tokens = max_tokens
        if client is not None:
            self._client = client
        else:
            from openai import AsyncOpenAI
            self._client = AsyncOpenAI(base_url=base_url, api_key=api_key)

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        start = time.monotonic()
        with _tracer.start_as_current_span(f"chat {model}") as span:
            # max_tokens は OpenAI では省略可だが Anthropic では必須。
            # ゲートウェイがそのまま転送するため、両プロバイダで動くよう常に指定する。
            completion = await self._client.chat.completions.create(
                model=model,
                max_tokens=self._max_tokens,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            )
            choice = completion.choices[0]
            resp = LLMResponse(
                text=choice.message.content or "",
                model=completion.model,
                input_tokens=completion.usage.prompt_tokens,
                output_tokens=completion.usage.completion_tokens,
                finish_reason=choice.finish_reason or "stop",
            )
            _set_genai_attrs(span, provider=self._provider, model=model,
                             system=system, prompt=prompt, resp=resp)
            _record_genai_metrics(provider=self._provider, model=model, resp=resp,
                                  duration_s=time.monotonic() - start)
            return resp


def gateway_llm_from_env() -> GatewayLLMClient:
    """環境変数 LLM_GATEWAY_URL と LLM_PROVIDER から GatewayLLMClient を生成する。

    両変数が未設定の場合は KeyError で起動時に失敗する（意図的なフェイルファスト）。
    """
    return GatewayLLMClient(
        base_url=os.environ["LLM_GATEWAY_URL"],
        provider=os.environ["LLM_PROVIDER"],
    )
