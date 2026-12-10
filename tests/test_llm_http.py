"""実際のHTTP通信(urllib)の確認。Ollamaに似せた小さなサーバーを立てて試す。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from pdf2rows.llm import LlmError, OllamaClient


@pytest.fixture
def server():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body))
            if body["model"] == "missing":
                status, reply = 404, {"error": "model 'missing' not found"}
            else:
                status, reply = 200, {"message": {"role": "assistant", "content": '{"ok": true}'}}
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", seen
    httpd.shutdown()


def test_real_http_roundtrip(server):
    host, seen = server
    out = OllamaClient("m", host=host).chat([{"role": "user", "content": "日本語"}], {"type": "object"})
    assert out == '{"ok": true}'
    path, body = seen[0]
    assert path == "/api/chat" and body["messages"][0]["content"] == "日本語"


def test_missing_model_gives_pull_hint(server):
    host, _ = server
    with pytest.raises(LlmError) as e:
        OllamaClient("missing", host=host).chat([], {})
    assert "ollama pull missing" in str(e.value)


def test_unreachable_server_gives_start_hint():
    # 実際の通信先に頼ると環境で結果が変わる(Windowsは閉じたポートへの接続が「拒否」でなく「時間切れ」になる)ので、
    # 「接続を拒否された」状況は偽の通信層で再現する
    def refuse(url, payload, timeout):
        raise ConnectionRefusedError("接続が拒否されました")

    with pytest.raises(LlmError) as e:
        OllamaClient("m", transport=refuse).chat([], {})
    assert "ollama serve" in str(e.value)


def test_timeout_also_suggests_checking_that_ollama_is_running():
    # Windowsでは、Ollamaが起動していない場合も接続が「時間切れ」で返ることがある
    def stall(url, payload, timeout):
        raise TimeoutError("timed out")

    with pytest.raises(LlmError) as e:
        OllamaClient("m", transport=stall, timeout=5).chat([], {})
    message = str(e.value)
    assert "--no-think" in message and "ollama serve" in message


def test_an_error_page_that_is_not_json_becomes_an_llm_error_not_a_traceback(monkeypatch):
    import io
    import urllib.error
    import urllib.request

    def bad_gateway(*args, **kwargs):
        raise urllib.error.HTTPError("http://x", 502, "Bad Gateway", {}, io.BytesIO(b"<html>502</html>"))

    monkeypatch.setattr(urllib.request, "urlopen", bad_gateway)
    with pytest.raises(LlmError, match="502"):
        OllamaClient("m").chat([], {"type": "object"})


def test_a_success_reply_that_is_not_json_becomes_an_llm_error(monkeypatch):
    import io
    import urllib.request

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: Reply(b"<html>captive portal</html>"))
    with pytest.raises(LlmError, match="JSON"):
        OllamaClient("m").chat([], {"type": "object"})
