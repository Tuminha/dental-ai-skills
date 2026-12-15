"""Stand-ins for the API client, used by the offline tests only. Nothing here makes a network call."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace

OPUS = "claude-opus-5-5"
FABLE = "claude-fable-5-2"


class StatusError(Exception):
    """Looks like an API error that came back with an HTTP status."""

    def __init__(self, status_code, retry_after=None):
        super().__init__(f"status {status_code}")
        self.status_code = status_code
        self.response = SimpleNamespace(headers={"retry-after": str(retry_after)} if retry_after else {})


def text_block(text):
    return SimpleNamespace(type="text", text=text)


def thinking_block():
    return SimpleNamespace(type="thinking", thinking="", signature="sig")


def tool_use(tool_id, name, **tool_input):
    return SimpleNamespace(type="server_tool_use", id=tool_id, name=name, input=tool_input)


def bash_result(tool_id, stdout="", stderr="", return_code=0):
    content = SimpleNamespace(type="bash_code_execution_result", stdout=stdout, stderr=stderr,
                              return_code=return_code, content=[])
    return SimpleNamespace(type="bash_code_execution_tool_result", tool_use_id=tool_id, content=content)


def view_result(tool_id, file_text):
    content = SimpleNamespace(type="text_editor_code_execution_view_result", content=file_text, file_type="text")
    return SimpleNamespace(type="text_editor_code_execution_tool_result", tool_use_id=tool_id, content=content)


def tool_error(tool_id, error_code):
    content = SimpleNamespace(type="bash_code_execution_tool_result_error", error_code=error_code)
    return SimpleNamespace(type="bash_code_execution_tool_result", tool_use_id=tool_id, content=content)


def fake_message(text="hello", *, blocks=None, input_tokens=1000, output_tokens=500, stop_reason="end_turn",
                 model=OPUS, container=None, cache_write=0, cache_read=0):
    usage = SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                            cache_creation_input_tokens=cache_write, cache_read_input_tokens=cache_read,
                            cache_creation=SimpleNamespace(ephemeral_5m_input_tokens=cache_write,
                                                           ephemeral_1h_input_tokens=0))
    content = blocks if blocks is not None else [thinking_block(), text_block(text)]
    return SimpleNamespace(content=content, usage=usage, stop_reason=stop_reason, model=model, _request_id="req_test",
                           container=SimpleNamespace(id=container) if container else None)


class FakeStream:
    def __init__(self, outcome, fails_at_start=False, hangs=False):
        self.outcome, self.fails_at_start, self.hangs = outcome, fails_at_start, hangs
        self.released = threading.Event()

    def __enter__(self):
        if self.fails_at_start:
            raise self.outcome
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        if self.hangs:
            self.released.wait(10)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome

    def close(self):
        self.released.set()


class _Messages:
    def __init__(self, owner, route):
        self.owner, self.route = owner, route

    def stream(self, **kwargs):
        return self.owner._stream(self.route, kwargs)

    def count_tokens(self, **kwargs):
        return self.owner._count(kwargs)


class FakeClient:
    """Stands in for anthropic.Anthropic(). Give a list of outcomes, or a responder(request).

    `requests` keeps every request that was sent, `routes` says for each whether it went to the
    normal messages API ("stable") or to the beta one ("beta").
    """

    def __init__(self, outcomes=None, responder=None, counted_tokens=1000):
        self.outcomes, self.responder, self.counted_tokens = list(outcomes or []), responder, counted_tokens
        self.requests, self.routes, self.counted, self.count_failures = [], [], [], []
        self.lock = threading.Lock()
        self.messages = _Messages(self, "stable")
        self.beta = SimpleNamespace(messages=_Messages(self, "beta"))

    def _count(self, kwargs):
        self.counted.append(kwargs)
        if self.count_failures:
            raise self.count_failures.pop(0)
        return SimpleNamespace(input_tokens=self.counted_tokens)

    def _stream(self, route, kwargs):
        with self.lock:
            self.requests.append(kwargs)
            self.routes.append(route)
            outcome = self.responder(kwargs) if self.responder else self.outcomes.pop(0)
        return outcome if isinstance(outcome, FakeStream) else FakeStream(outcome)


def request_for(model=OPUS, max_tokens=1000):
    return {"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": "hi"}]}


def read_lines(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
