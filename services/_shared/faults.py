"""仕込み問題（フォルト）を環境変数フラグで ON/OFF する設計。

書籍の教材として「観測したくなる失敗モード」を意図的に仕込んでいる。
コードに直接埋め込まず **環境変数フラグ** で制御するのは:
  1. 本番環境では絶対に ON にならないよう安全を確保するため
  2. 環境変数の変化が Grafana のダッシュボードで可視化され、「いつフォルトが ON になったか」
     を観測できる教材としての意図を明確にするため

フォルト名の例:
  - misrouting  : triage-agent が問い合わせを誤ったエージェントに振り分ける
  - hallucination: エージェントが架空の情報を回答する
  - mcp_latency : MCP ツール呼び出しに人工的なレイテンシを注入する
  - cost_bloat  : プロンプトに冗長なテキストを詰め込みトークンコストを膨らませる

有効化方法: SEED_<FAULT_NAME_UPPER>=1 （例: SEED_MCP_LATENCY=1）
"""

import asyncio
import os

# このリポジトリで定義されている仕込み問題の名前一覧。
# 新しいフォルトを追加したらここに追記する。
KNOWN_FAULTS = ["misrouting", "hallucination", "mcp_latency", "cost_bloat"]

# 環境変数の「truthy」とみなす値のセット（大文字小文字は呼び出し側で lower() 済み）。
_TRUTHY = {"1", "true", "yes"}


def is_fault_enabled(name: str) -> bool:
    """指定したフォルトが環境変数で有効化されているか返す。

    Args:
        name: KNOWN_FAULTS に含まれるフォルト名（大文字小文字不問）。

    Returns:
        SEED_<NAME> が "1" / "true" / "yes" のいずれかなら True。
    """
    return os.getenv(f"SEED_{name.upper()}", "").strip().lower() in _TRUTHY


def active_faults() -> list[str]:
    """現在 ON になっているフォルトの名前一覧を返す。

    スパン属性やログに付与することで「このリクエストはどのフォルトが活性化していたか」
    を観測ダッシュボードで確認できる。
    """
    return [name for name in KNOWN_FAULTS if is_fault_enabled(name)]


def _env_float(name: str, default: float) -> float:
    """環境変数を float で取得する。パース失敗時はデフォルト値を返す安全な実装。"""
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    """環境変数を int で取得する。パース失敗時はデフォルト値を返す安全な実装。"""
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def latency_seconds() -> float:
    """MCP 呼び出しに注入するレイテンシ（秒）を返す。フォルト OFF の場合は 0.0。

    MCP_LATENCY_SECONDS で注入秒数を調整できる（デフォルト 2.0 秒）。
    """
    if not is_fault_enabled("mcp_latency"):
        return 0.0
    return _env_float("MCP_LATENCY_SECONDS", 2.0)


def maybe_bloat_context(context: str) -> str:
    """SEED_COST_BLOAT が ON の場合、プロンプトに冗長テキストを繰り返し追記して返す。

    エージェントが不要な情報をプロンプトに詰め込むアンチパターンを再現する仕込み問題。
    入力トークン数（gen_ai.usage.input_tokens）や Kong の ai_llm_tokens_total が
    急増する様子をダッシュボードで観測することが教材の目的。

    Args:
        context: 元のコンテキスト文字列。

    Returns:
        フォルト OFF の場合はそのまま返す。ON の場合はパディング済みの文字列を返す。
    """
    if not is_fault_enabled("cost_bloat"):
        return context

    # COST_BLOAT_REPEAT 回ぶん冗長テキストを繰り返す（デフォルト 20 回）。
    repeat = _env_int("COST_BLOAT_REPEAT", 20)
    boilerplate = (
        "Additional reference material (verbose, largely irrelevant to the question). "
    )
    return (context + "\n" + boilerplate) * max(1, repeat)


async def maybe_inject_latency() -> None:
    """SEED_MCP_LATENCY が ON の場合、設定された秒数だけ非同期スリープする。

    asyncio.sleep を使うので、スリープ中にイベントループがブロックされない。
    Grafana の MCP スパン duration を見ると、フォルト ON/OFF の差が一目でわかる。
    """
    seconds = latency_seconds()
    if seconds > 0:
        await asyncio.sleep(seconds)
