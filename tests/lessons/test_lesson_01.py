"""Lesson 01 acceptance test: one model call through bumpproof's endpoint, and its cost printed.

It runs offline. The SDK talks to a fake transport that returns a response from tests/fixtures/lesson_01/.
Those files are hand-made in the shape of the Messages API response (anthropic SDK 2.12.0 types), not recorded.
"""

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from anthropic.types import Usage

from bumpproof import cost, llm
from bumpproof.config import Prices

pytestmark = pytest.mark.lesson(1, builds=["llm", "cost"])

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "lesson_01"
HAIKU = Prices(input_per_mtok=0.10, output_per_mtok=0.50, cache_write_per_mtok=0.125, cache_read_per_mtok=0.01)


class FakeApi:
    """Stands in for the network: records each request and answers with one fixture file."""

    def __init__(self, fixture: str) -> None:
        self.body = (FIXTURES / fixture).read_text(encoding="utf-8")
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(200, text=self.body, headers={"content-type": "application/json"})

    def sent(self) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[-1].content)
        return body


def call(fake: FakeApi, max_tokens: int = 64) -> Any:
    client = llm.create_client(http_client=httpx2.Client(transport=httpx2.MockTransport(fake)))
    return llm.ask(client, "claude-haiku-5-5", HAIKU, "Answer in one sentence.", "What is a token?", max_tokens)


@pytest.fixture(autouse=True)
def endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_API_KEY", "test-key")
    monkeypatch.delenv("BUMPPROOF_BASE_URL", raising=False)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://wrong.example")


def test_cost_is_tokens_times_price_per_million() -> None:
    usage = Usage(input_tokens=1_000_000, output_tokens=200_000)
    assert cost.cost_usd(usage, HAIKU) == pytest.approx(0.10 + 0.10)


def test_the_request_holds_the_model_system_prompt_messages_max_tokens_and_thinking_off() -> None:
    fake = FakeApi("end_turn.json")
    call(fake, max_tokens=64)
    assert fake.sent() == {
        "model": "claude-haiku-5-5",
        "max_tokens": 64,
        "system": "Answer in one sentence.",
        "messages": [{"role": "user", "content": "What is a token?"}],
        "thinking": {"type": "disabled"},
    }


def test_the_call_goes_to_anthropic_with_the_bumpproof_key_when_no_base_url_is_set() -> None:
    fake = FakeApi("end_turn.json")
    call(fake)
    request = fake.requests[-1]
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["authorization"] == "Bearer test-key"


def test_bumpproof_base_url_moves_the_call_to_your_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_BASE_URL", "https://gateway.example")
    fake = FakeApi("end_turn.json")
    call(fake)
    assert str(fake.requests[-1].url) == "https://gateway.example/v1/messages"


def test_every_call_prints_its_tokens_and_cost_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    message = call(FakeApi("end_turn.json"))
    assert message.stop_reason == "end_turn"
    printed = capsys.readouterr()
    assert printed.err == "claude-haiku-5-5: 21 in, 24 out, $0.0000141\n", (
        "the cost line goes to stderr, so `| jq` works"
    )
    assert printed.out == ""


def test_the_client_sets_its_own_retries_and_timeout() -> None:
    client = llm.create_client()
    assert client.max_retries == llm.MAX_RETRIES == 2
    assert client.timeout == llm.TIMEOUT_SECONDS == 60.0, "the SDK default timeout is 600 seconds"


def test_a_reply_cut_off_at_max_tokens_says_so(capsys: pytest.CaptureFixture[str]) -> None:
    message = call(FakeApi("max_tokens.json"), max_tokens=8)
    assert message.stop_reason == "max_tokens"
    printed = capsys.readouterr()
    assert printed.out == ""
    assert printed.err == (
        "claude-haiku-5-5: 21 in, 8 out, $0.0000061\nwarning: the reply stopped at max_tokens (8) and is cut off\n"
    )
