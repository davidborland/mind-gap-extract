"""Tests for scripts/extract.py: the local schema check, per-paper error
handling, run resumption and settings pinning, and both API providers
against a mock HTTP server (request shape, streaming, usage, request id)."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import extract
from helpers import SCHEMA, SYSTEM, output, paper, study

GOOD = output("Yes", [study(1, total_participants=("24", "24 participants"))])


# --- validate / load_prompt ---------------------------------------------------------------

def test_prompt_loads_and_good_output_validates():
    assert "$schema" not in SCHEMA and "title" not in SCHEMA
    assert len(extract.load_prompt("extract_v1")[2]) == 16
    assert extract.validate(GOOD, SCHEMA) == []
    assert extract.validate(output("No"), SCHEMA) == []


@pytest.mark.parametrize("mutate, expected", [
    (lambda o: o.pop("paper_total"), "$: missing paper_total"),
    (lambda o: o.update(extra=1), "$: unexpected extra"),
    (lambda o: o["has_user_study"].update(value="Maybe"), "$.has_user_study.value: 'Maybe' not in"),
    (lambda o: o["studies"][0].update(study_number="1"), "$.studies[0].study_number: expected integer"),
    (lambda o: o["studies"][0].update(study_number=True), "$.studies[0].study_number: expected integer"),
    (lambda o: o.update(paper_total="none"), "$.paper_total: matches no anyOf branch"),
    (lambda o: o["studies"][0]["total_participants"].update(quotes=[3]),
     "$.studies[0].total_participants.quotes[0]: expected string"),
])
def test_validate_errors(mutate, expected):
    o = json.loads(json.dumps(GOOD))
    mutate(o)
    errors = extract.validate(o, SCHEMA)
    assert any(e.startswith(expected) for e in errors), errors


# --- run_one ----------------------------------------------------------------------------------

class Fake:
    """A provider returning canned results (or raising) per article number."""
    name = "fake"

    def __init__(self, results):
        self.results, self.calls = results, []

    def call(self, system, out_schema, user):
        an = user.split("\n", 1)[0].removeprefix("Article number: ")
        self.calls.append(an)
        r = self.results[an]
        if isinstance(r, Exception):
            raise r
        return {"raw_text": r if isinstance(r, str) else json.dumps(r), "stop_reason": "end_turn",
                "served_by": "fake", "usage": {"input_tokens": 100, "output_tokens": 10}, "request_id": "r1"}


@pytest.fixture
def texts(tmp_path, monkeypatch):
    d = tmp_path / "text"
    d.mkdir()
    for an in ("1001", "1002", "1003"):
        (d / f"{an}.txt").write_text(f"# Paper {an}\n\n24 participants took part.\n", encoding="utf-8")
    monkeypatch.setattr(extract.papers, "TEXT", d)
    return d


def test_user_message(texts):
    assert extract.user_message("1001").startswith("Article number: 1001\n\n# Paper 1001")


@pytest.mark.parametrize("result, status, error", [
    (GOOD, "ok", None),
    ({"studies": []}, "invalid", None),
    ("{not json", "error", "JSONDecodeError"),
    (RuntimeError("boom"), "error", "RuntimeError: boom"),
])
def test_run_one(texts, result, status, error):
    rec = extract.run_one(Fake({"1001": result}), "1001", SYSTEM, SCHEMA, {"run": "r"})
    assert rec["status"] == status and rec["run"] == "r" and "seconds" in rec
    if status == "ok":
        assert rec["output"] == GOOD and rec["schema_errors"] == []
    if status == "invalid":
        assert rec["schema_errors"]
    if error:
        assert rec["error"].startswith(error) and rec["output"] is None


@pytest.mark.parametrize("stop", ["max_tokens", "refusal", "length", "content_filter"])
def test_run_one_bad_stop_reason(texts, stop):
    class Stopped(Fake):
        def call(self, *a):
            return dict(super().call(*a), stop_reason=stop)
    rec = extract.run_one(Stopped({"1001": GOOD}), "1001", SYSTEM, SCHEMA, {})
    assert rec["status"] == "error" and rec["error"] == f"RuntimeError: stopped: {stop}"
    assert rec["raw_text"]                      # kept for inspection


# --- main(): selection, resume, settings pinning ----------------------------------------------------

@pytest.fixture
def env(tmp_path, monkeypatch, texts):
    monkeypatch.setattr(extract, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(extract.papers, "load_papers",
                        lambda: [paper("1001"), paper("1002"), paper("1003", period="2015-2019")])
    fake = Fake({"1001": GOOD, "1002": GOOD, "1003": RuntimeError("timeout")})
    monkeypatch.setitem(extract.PROVIDERS, "fake", lambda *a: fake)

    def main(*args):
        monkeypatch.setattr(sys, "argv", ["extract.py", "--run", "r", "--provider", "fake",
                                          "--model", "m", "--no-assemble", *args])
        extract.main()
        return fake
    return main


def test_main_runs_then_resumes(env, tmp_path):
    fake = env("--all", "--workers", "2")
    assert sorted(fake.calls) == ["1001", "1002", "1003"]
    resp = tmp_path / "runs" / "r" / "responses"
    assert json.loads((resp / "1003.json").read_text())["status"] == "error"
    run = json.loads((tmp_path / "runs" / "r" / "run.json").read_text())
    assert run["provider"] == "fake" and run["model"] == "m" and run["prompt_sha"]

    fake.calls.clear()
    fake.results["1003"] = GOOD
    env("--all")
    assert fake.calls == ["1003"]                       # only the failed paper retried
    assert json.loads((resp / "1003.json").read_text())["status"] == "ok"


def test_main_refuses_changed_settings(env):
    env("--articles", "1001")
    with pytest.raises(SystemExit, match="different settings"):
        env("--articles", "1001", "--effort", "high")


def test_main_refuses_edited_prompt(env, monkeypatch):
    env("--articles", "1001")
    monkeypatch.setattr(extract, "load_prompt", lambda v: (SYSTEM + " edited", SCHEMA, "0" * 16))
    with pytest.raises(SystemExit, match="prompt_sha"):
        env("--articles", "1001")


def test_main_selection(env):
    assert env("--period", "2015-2019").calls == ["1003"]


def test_main_dry_run_makes_no_calls(env, tmp_path, capsys):
    assert env("--all", "--dry-run").calls == []
    assert not (tmp_path / "runs" / "r").exists()
    assert "user message for 1001" in capsys.readouterr().out


def test_select_rejects_unknown_and_missing_text(env, texts):
    with pytest.raises(SystemExit, match="not in the dataset"):
        env("--articles", "1001,42")
    (texts / "1002.txt").unlink()
    with pytest.raises(SystemExit, match="no data/text"):
        env("--articles", "1002")


# --- providers against a mock HTTP server ---------------------------------------------------------------

class MockServer:
    def __init__(self, respond):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                status, headers, payload = respond(body)
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def no_proxy(monkeypatch):
    for v in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")


def sse(text, stop="end_turn"):
    events = [
        ("message_start", {"type": "message_start", "message": {
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-test",
            "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 1200, "output_tokens": 1, "cache_read_input_tokens": 2800,
                      "cache_creation_input_tokens": 0}}}),
        ("content_block_start", {"type": "content_block_start", "index": 0,
                                 "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                 "delta": {"type": "text_delta", "text": text[:20]}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                 "delta": {"type": "text_delta", "text": text[20:]}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                           "usage": {"output_tokens": 345}}),
        ("message_stop", {"type": "message_stop"}),
    ]
    return "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in events).encode()


def test_foundry_claude(monkeypatch, no_proxy, texts):
    server = MockServer(lambda body: (200, {"Content-Type": "text/event-stream", "request-id": "req_abc"},
                                      sse(json.dumps(GOOD))))
    try:
        monkeypatch.setenv("AZURE_FOUNDRY_API_KEY", "k")
        monkeypatch.setenv("AZURE_FOUNDRY_BASE_URL", server.url)
        provider = extract.FoundryClaude("claude-dep", "high", None)
        rec = extract.run_one(provider, "1001", SYSTEM, SCHEMA, {})
    finally:
        server.close()
    assert rec["status"] == "ok", rec.get("error")
    assert rec["request_id"] == "req_abc" and rec["served_by"] == "claude-test"
    assert rec["usage"]["output_tokens"] == 345 and rec["usage"]["cache_read_input_tokens"] == 2800
    req = server.requests[0]
    assert req["path"].endswith("/messages")
    body = req["body"]
    assert body["model"] == "claude-dep" and body["stream"] is True
    assert body["system"] == [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}]
    assert body["messages"][0]["content"].startswith("Article number: 1001")
    assert body["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}, "effort": "high"}
    assert body["max_tokens"] == extract.MAX_TOKENS


def test_foundry_claude_max_tokens(monkeypatch, no_proxy, texts):
    server = MockServer(lambda body: (200, {"Content-Type": "text/event-stream"},
                                      sse('{"study_inventory": "trunc', stop="max_tokens")))
    try:
        monkeypatch.setenv("AZURE_FOUNDRY_API_KEY", "k")
        monkeypatch.setenv("AZURE_FOUNDRY_BASE_URL", server.url)
        rec = extract.run_one(extract.FoundryClaude("m", None, None), "1001", SYSTEM, SCHEMA, {})
    finally:
        server.close()
    assert rec["status"] == "error" and rec["error"] == "RuntimeError: stopped: max_tokens"
    assert "effort" not in server.requests[0]["body"]["output_config"]


def test_azure_openai(monkeypatch, no_proxy, texts):
    def respond(body):
        payload = {"id": "chatcmpl-1", "object": "chat.completion", "created": 0, "model": "gpt-test",
                   "choices": [{"index": 0, "finish_reason": "stop",
                                "message": {"role": "assistant", "content": json.dumps(GOOD)}}],
                   "usage": {"prompt_tokens": 4000, "completion_tokens": 300, "total_tokens": 4300}}
        return 200, {"Content-Type": "application/json"}, json.dumps(payload).encode()

    server = MockServer(respond)
    try:
        monkeypatch.setenv("AZURE_OPENAI_API_KEY", "k")
        monkeypatch.setenv("AZURE_OPENAI_BASE_URL", server.url + "/openai/v1/")
        rec = extract.run_one(extract.AzureOpenAI("gpt-dep", "medium", None), "1001", SYSTEM, SCHEMA, {})
    finally:
        server.close()
    assert rec["status"] == "ok", rec.get("error")
    assert rec["request_id"] == "chatcmpl-1" and rec["usage"]["prompt_tokens"] == 4000
    req = server.requests[0]
    assert req["path"] == "/openai/v1/chat/completions"
    body = req["body"]
    assert body["model"] == "gpt-dep" and body["reasoning_effort"] == "medium"
    assert body["messages"][0] == {"role": "system", "content": SYSTEM}
    assert body["response_format"]["json_schema"] == {"name": "extraction", "schema": SCHEMA, "strict": True}


def test_azure_openai_rejects_fallback():
    with pytest.raises(SystemExit):
        extract.AzureOpenAI("m", None, "other")
