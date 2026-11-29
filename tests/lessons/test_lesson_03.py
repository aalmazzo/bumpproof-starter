"""Lesson 03 acceptance test: pick the repository lines for the prompt, keep secrets out, and cache the prefix.

It runs offline. The SDK talks to a fake transport that answers each call with the next file from
tests/fixtures/lesson_03/. Those files are hand-made in the shape of the Messages API response (anthropic SDK
2.12.0 types), not recorded: cache_write.json reports 1180 tokens written to the cache and none read,
cache_read.json the reverse. tests/fixtures/lesson_03/sample_repo/ is the repository the context is built from.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest

from bumpproof import context, explain, llm
from bumpproof.config import Prices
from bumpproof.scan import Finding, parse_pip_audit

pytestmark = pytest.mark.lesson(3, builds=["llm", "cost", "context", "explain"])

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
REPO = FIXTURES / "lesson_03" / "sample_repo"
SENTINEL = "SENTINEL-4f9a1c7e-not-a-real-secret"
HAIKU = Prices(input_per_mtok=0.10, output_per_mtok=0.50, cache_write_per_mtok=0.125, cache_read_per_mtok=0.01)
FINDINGS = parse_pip_audit(json.loads((FIXTURES / "scan" / "pip_audit.json").read_text(encoding="utf-8")))
PIN = "requirements.txt:1: jinja2==3.1.2"
FIRST_USE = 'src/app/page_01.py:1: """Page 01 of the sample web app: renders one HTML view with jinja2."""'


class FakeApi:
    """Stands in for the network: records each request and answers with the next body in order."""

    def __init__(self, *bodies: str) -> None:
        self.bodies = list(bodies)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        body = self.bodies[len(self.requests)]
        self.requests.append(request)
        return httpx2.Response(200, text=body, headers={"content-type": "application/json"})

    def sent(self, n: int) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[n].content)
        return body


def fixture(name: str) -> str:
    return (FIXTURES / "lesson_03" / name).read_text(encoding="utf-8")


def call(fake: FakeApi, ctx: context.RepoContext, finding: Finding = FINDINGS[0]) -> Any:
    client = llm.create_client(http_client=httpx2.Client(transport=httpx2.MockTransport(fake)))
    return explain.explain(client, "claude-haiku-5-5", HAIKU, ctx, finding)


@pytest.fixture(autouse=True)
def endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_API_KEY", "test-key")
    monkeypatch.delenv("BUMPPROOF_BASE_URL", raising=False)


def test_env_is_refused_and_its_value_never_reaches_a_request() -> None:
    ctx = context.build_context(REPO, "jinja2")
    assert ctx.refused == [".env"]
    assert SENTINEL not in context.render_repo(ctx)
    fake = FakeApi(fixture("cache_write.json"))
    call(fake, ctx)
    assert SENTINEL not in fake.requests[0].content.decode("utf-8")


def test_the_pin_line_comes_first_and_usage_lines_follow_in_path_order() -> None:
    lines = context.build_context(REPO, "jinja2").lines
    assert lines[0] == PIN
    assert lines[1] == FIRST_USE
    paths = [line.split(":", 1)[0] for line in lines[1:]]
    assert paths == sorted(paths)
    assert {p.removeprefix("src/app/") for p in paths} == {f"page_{n:02d}.py" for n in range(1, 11)}


def test_a_small_budget_keeps_only_the_pin_line_and_the_first_usage_line() -> None:
    assert context.build_context(REPO, "jinja2", budget_tokens=50).lines == [PIN, FIRST_USE]


def test_prefix_is_identical() -> None:
    ctx = context.build_context(REPO, "jinja2")
    first, second = FINDINGS[0], FINDINGS[1]
    assert first.id != second.id
    fake = FakeApi(fixture("cache_write.json"), fixture("cache_read.json"))
    call(fake, ctx, first)
    call(fake, ctx, second)
    system = fake.sent(0)["system"]
    assert system == fake.sent(1)["system"]
    assert "cache_control" not in system[0]
    assert system[-1]["cache_control"] == {"type": "ephemeral"}
    assert system[-1]["text"] == context.render_repo(ctx)
    for n, finding in enumerate((first, second)):
        sent = fake.sent(n)
        assert finding.id not in json.dumps(sent["system"])
        assert [m["role"] for m in sent["messages"]] == ["user"]
        assert finding.id in sent["messages"][0]["content"]


def test_the_prefix_estimate_reaches_the_512_token_minimum() -> None:
    blocks = explain.system_blocks(context.build_context(REPO, "jinja2"))
    assert context.estimate_tokens("".join(block["text"] for block in blocks)) >= 512


def test_a_cache_write_and_a_cache_read_are_priced_and_printed(capsys: pytest.CaptureFixture[str]) -> None:
    ctx = context.build_context(REPO, "jinja2")
    call(FakeApi(fixture("cache_write.json")), ctx)
    call(FakeApi(fixture("cache_read.json")), ctx)
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "claude-haiku-5-5: 111 in, 100 out, 1180 cache write, 0 cache read, $0.0002086",
        "claude-haiku-5-5: 128 in, 104 out, 0 cache write, 1180 cache read, $0.0000766",
    ]
    assert captured.err == ""


def test_a_call_with_no_cache_activity_prints_the_not_cached_warning(capsys: pytest.CaptureFixture[str]) -> None:
    body = json.loads(fixture("cache_write.json"))
    body["usage"].update(cache_creation_input_tokens=0, cache_read_input_tokens=0)
    call(FakeApi(json.dumps(body)), context.build_context(REPO, "jinja2"))
    captured = capsys.readouterr()
    assert captured.err == explain.NOT_CACHED + "\n"
    assert captured.out == "claude-haiku-5-5: 111 in, 100 out, $0.0000611\n"
