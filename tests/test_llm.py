import pytest

from pdf2rows.llm import LlmError, OllamaClient

SCHEMA = {"type": "object"}


class FakeTransport:
    def __init__(self, reply=None, error=None):
        self.calls = []
        self.reply = reply
        self.error = error

    def __call__(self, url, payload, timeout):
        self.calls.append((url, payload, timeout))
        if self.error:
            raise self.error
        return self.reply


def test_chat_posts_to_ollama_and_returns_message_content():
    transport = FakeTransport({"message": {"role": "assistant", "content": '{"a": 1}'}})
    client = OllamaClient("qwen2.5:7b-instruct", transport=transport)

    out = client.chat([{"role": "user", "content": "hi"}], SCHEMA)

    assert out == '{"a": 1}'
    url, payload, _ = transport.calls[0]
    assert url == "http://localhost:11434/api/chat"
    assert payload["model"] == "qwen2.5:7b-instruct"
    assert payload["messages"] == [{"role": "user", "content": "hi"}]
    assert payload["format"] == SCHEMA  # JSONスキーマで出力形式を固定する
    assert payload["stream"] is False
    assert payload["options"]["temperature"] == 0  # 同じ入力には同じ出力(再現性)


def test_host_can_be_changed_and_trailing_slash_is_ignored():
    transport = FakeTransport({"message": {"content": "{}"}})
    OllamaClient("m", host="http://192.168.0.5:11434/", transport=transport).chat([], SCHEMA)
    assert transport.calls[0][0] == "http://192.168.0.5:11434/api/chat"


def test_connection_failure_explains_what_to_check():
    client = OllamaClient("m", transport=FakeTransport(error=ConnectionRefusedError("refused")))
    with pytest.raises(LlmError) as e:
        client.chat([], SCHEMA)
    assert "ollama serve" in str(e.value)


def test_reply_without_message_is_an_error():
    client = OllamaClient("m", transport=FakeTransport({"error": "model 'm' not found"}))
    with pytest.raises(LlmError) as e:
        client.chat([], SCHEMA)
    assert "not found" in str(e.value)


class TestThinkingModels:
    """qwen3.5 / gemma4 など「考えてから答える」モデルは、考える時間が長すぎて 300 秒で時間切れになった。"""

    def test_think_is_not_sent_unless_requested(self):
        transport = FakeTransport({"message": {"content": "{}"}})
        OllamaClient("m", transport=transport).chat([], SCHEMA)
        assert "think" not in transport.calls[0][1]

    def test_think_false_is_sent_when_requested(self):
        transport = FakeTransport({"message": {"content": "{}"}})
        OllamaClient("m", transport=transport, think=False).chat([], SCHEMA)
        assert transport.calls[0][1]["think"] is False

    def test_model_without_thinking_support_is_retried_without_the_option(self):
        replies = [{"error": '"qwen2.5:14b-instruct" does not support thinking'}, {"message": {"content": "{}"}}]
        calls = []

        def transport(url, payload, timeout):
            calls.append(dict(payload))
            return replies.pop(0)

        assert OllamaClient("m", transport=transport, think=False).chat([], SCHEMA) == "{}"
        assert "think" in calls[0] and "think" not in calls[1]

    def test_timeout_is_configurable_and_defaults_to_ten_minutes(self):
        transport = FakeTransport({"message": {"content": "{}"}})
        OllamaClient("m", transport=transport).chat([], SCHEMA)
        OllamaClient("m", transport=transport, timeout=900).chat([], SCHEMA)
        assert [c[2] for c in transport.calls] == [600, 900]

    def test_timeout_error_says_how_to_extend_it(self):
        client = OllamaClient("m", transport=FakeTransport(error=TimeoutError("timed out")))
        with pytest.raises(LlmError) as e:
            client.chat([], SCHEMA)
        assert "--timeout" in str(e.value) and "--no-think" in str(e.value)


# --- 入力が num_ctx を超えると、Ollamaは先頭(システム指示)を黙って切り捨てる ---
def _long(chars):
    return [{"role": "user", "content": "あ" * chars}]


def test_a_prompt_that_cannot_fit_the_context_gives_a_warning_naming_the_remedy():
    warnings = []
    client = OllamaClient("m", num_ctx=4096, transport=FakeTransport({"message": {"content": "{}"}}), warn=warnings.append)
    client.chat(_long(5000), SCHEMA)
    assert len(warnings) == 1 and "--num-ctx" in warnings[0] and "4096" in warnings[0]


def test_a_short_prompt_gives_no_warning():
    warnings = []
    client = OllamaClient("m", num_ctx=4096, transport=FakeTransport({"message": {"content": "{}"}}), warn=warnings.append)
    client.chat(_long(300), SCHEMA)
    assert warnings == []


def test_ollama_reporting_a_full_context_also_gives_a_warning_even_when_the_estimate_was_small():
    warnings = []
    reply = {"message": {"content": "{}"}, "prompt_eval_count": 4096}
    client = OllamaClient("m", num_ctx=4096, transport=FakeTransport(reply), warn=warnings.append)
    client.chat(_long(300), SCHEMA)
    assert len(warnings) == 1


def test_english_and_code_count_for_less_than_japanese():
    warnings = []
    client = OllamaClient("m", num_ctx=4096, transport=FakeTransport({"message": {"content": "{}"}}), warn=warnings.append)
    client.chat([{"role": "user", "content": "(defun f (x) x) " * 200}], SCHEMA)  # 3200 ASCII文字 ≒ 1300トークン
    assert warnings == []
