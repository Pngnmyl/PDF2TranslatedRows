"""ローカルLLM(Ollama)への問い合わせ。HTTPの送受信は transport に切り出してあり、テストでは差し替える。"""
import json
import sys
import urllib.error
import urllib.request
from typing import Callable

DEFAULT_HOST = "http://localhost:11434"

# 1リクエストの待ち時間(秒)。「考えてから答える」モデルや、VRAMに載りきらない大きなモデルは1行に数分かかる
DEFAULT_TIMEOUT = 600

# 入力が長いコードでも収まる程度。GTX 1660 SUPER (VRAM 6GB) では、これ以上増やすとVRAMを圧迫する
DEFAULT_NUM_CTX = 4096


# トークン数の見積もり(概算)。日本語は1文字がほぼ1トークン、英字・記号・コードは3文字で1トークン弱
_TOKENS_PER_ASCII_CHAR = 0.4
# 見積もりがこの割合を超えたら、収まらない恐れがあるとして知らせる
_CONTEXT_WARN_RATIO = 0.9


def estimate_tokens(messages: list[dict]) -> int:
    text = "".join(m.get("content", "") for m in messages)
    ascii_chars = sum(1 for ch in text if ch.isascii())
    return round(ascii_chars * _TOKENS_PER_ASCII_CHAR + (len(text) - ascii_chars))


def _warn_to_stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


class LlmError(RuntimeError):
    """LLMとの通信そのものの失敗(モデル未取得、Ollama未起動など)。内容の不良とは区別する。"""


Transport = Callable[[str, dict, float], dict]


def _http_transport(url: str, payload: dict, timeout: float) -> dict:
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
        try:
            return json.loads(body)
        except ValueError:  # 接続先がOllamaではない(認証画面・プロキシのHTMLなど)
            raise LlmError(f"{url} の返事がJSONではありません。OllamaのURLが正しいか確かめてください: "
                           f"{body[:200].decode('utf-8', 'replace')}") from None
    except urllib.error.HTTPError as e:
        # 404(モデル未取得)などは本文に {"error": ...} が入っているので、それを呼び出し側に見せる
        body = e.read()
        try:
            return json.loads(body or b"{}")
        except ValueError:  # プロキシなどが返したHTML。JSONではないので、そのまま原因として伝える
            raise LlmError(f"OllamaがHTTP {e.code} を返しました: {body[:200].decode('utf-8', 'replace')}") from e


class OllamaClient:
    def __init__(self, model: str, host: str = DEFAULT_HOST, transport: Transport | None = None,
                 timeout: float = DEFAULT_TIMEOUT, num_ctx: int = DEFAULT_NUM_CTX, think: bool | None = None,
                 warn: Callable[[str], None] = _warn_to_stderr):
        self.model = model
        self.host = host.rstrip("/")
        self._transport = transport or _http_transport
        self.timeout = timeout
        self.num_ctx = num_ctx
        # None: 指定しない(モデルの既定に従う)。False: 「考える」段階を省く(qwen3.5・gemma4 など向け)
        self.think = think
        self._warn = warn

    def chat(self, messages: list[dict], schema: dict) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "format": schema,  # JSONスキーマを渡すと、その形に沿った出力だけが生成される
            "options": {"temperature": 0, "num_ctx": self.num_ctx},
            "keep_alive": "30m",  # 行ごとにモデルを読み直さない
        }
        if self.think is not None:
            payload["think"] = self.think
        reply = self._post(payload)

        # 「考える」機能を持たないモデルに think を送ると断られるので、外して一度だけやり直す
        if "message" not in reply and "think" in payload and "thinking" in str(reply.get("error", "")):
            del payload["think"]
            reply = self._post(payload)

        self._warn_if_context_overflows(messages, reply)
        if "message" not in reply:
            detail = reply.get("error", reply)
            hint = f"\nモデルが未取得なら `ollama pull {self.model}` を実行してください。" if "not found" in str(detail) else ""
            raise LlmError(f"Ollamaがエラーを返しました: {detail}{hint}")
        return reply["message"]["content"]

    def _warn_if_context_overflows(self, messages: list[dict], reply: dict) -> None:
        """入力が num_ctx を超えると、Ollamaは先頭(指示とお手本)を黙って切り捨てて続ける。気づけるよう知らせる。

        見積もり(送る前)と、Ollamaが数えた入力トークン数(返答後)のどちらかが危ないときに1回だけ知らせる。
        """
        evaluated = reply.get("prompt_eval_count") or 0
        if estimate_tokens(messages) <= self.num_ctx * _CONTEXT_WARN_RATIO and evaluated < self.num_ctx * 0.98:
            return
        self._warn(
            f"注意: 入力が長く、num_ctx({self.num_ctx}) に収まらない恐れがあります。収まらないと、Ollamaは先頭の指示を黙って切り捨て、"
            f"訳が崩れます。--num-ctx {self.num_ctx * 2} を付けて再実行してください(VRAMを多く使います)。")

    def _post(self, payload: dict) -> dict:
        try:
            return self._transport(f"{self.host}/api/chat", payload, self.timeout)
        except OSError as e:
            if isinstance(e, TimeoutError) or "timed out" in str(e):
                raise LlmError(
                    f"Ollamaの応答が {self.timeout:.0f} 秒以内に返りませんでした({self.model})。\n"
                    "「考えてから答える」モデル(qwen3.5・gemma4 など)なら --no-think を付けてください。\n"
                    "大きなモデルで単に遅いだけなら、--timeout 1200 のように待ち時間を延ばしてください。\n"
                    "どちらでもなければ、Ollamaが起動していない可能性があります(`ollama serve` またはアプリを起動)。"
                ) from e
            raise LlmError(
                f"Ollama({self.host})に接続できません: {e}\n"
                "Ollamaを起動してください(ターミナルで `ollama serve`、またはアプリを起動)。"
            ) from e
