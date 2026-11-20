"""Lesson 02 acceptance test: the model returns a fix plan as JSON, and bumpproof validates it before using it.

It runs offline. The SDK talks to a fake transport that answers each call with the next file from
tests/fixtures/lesson_02/. Those files are hand-made in the shape of the Messages API response (anthropic SDK
2.12.0 types), not recorded: valid.json holds a valid plan, invalid.json a plan whose to_version is not a
version, valid_after_retry.json the corrected plan.
"""

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest

from bumpproof import llm, plan
from bumpproof.config import Prices
from bumpproof.scan import parse_pip_audit

pytestmark = pytest.mark.lesson(2, builds=["llm", "cost", "plan"])

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
HAIKU = Prices(input_per_mtok=0.10, output_per_mtok=0.50, cache_write_per_mtok=0.125, cache_read_per_mtok=0.01)
FINDING = parse_pip_audit(json.loads((FIXTURES / "scan" / "pip_audit.json").read_text(encoding="utf-8")))[0]


class FakeApi:
    """Stands in for the network: records each request and answers with the next fixture file in order."""

    def __init__(self, *fixtures: str) -> None:
        self.bodies = [(FIXTURES / "lesson_02" / f).read_text(encoding="utf-8") for f in fixtures]
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        body = self.bodies[len(self.requests)]
        self.requests.append(request)
        return httpx2.Response(200, text=body, headers={"content-type": "application/json"})

    def sent(self, n: int) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[n].content)
        return body


def call(fake: FakeApi) -> Any:
    client = llm.create_client(http_client=httpx2.Client(transport=httpx2.MockTransport(fake)))
    return plan.plan(client, "claude-haiku-5-5", HAIKU, FINDING)


@pytest.fixture(autouse=True)
def endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_API_KEY", "test-key")
    monkeypatch.delenv("BUMPPROOF_BASE_URL", raising=False)


def test_the_request_asks_for_json_that_matches_the_plan_schema() -> None:
    fake = FakeApi("valid.json")
    call(fake)
    body = fake.sent(0)
    schema = body["output_config"]["format"]
    assert schema["type"] == "json_schema"
    assert set(schema["schema"]["required"]) == {"package", "from_version", "to_version", "reason", "risk"}
    assert schema["schema"]["additionalProperties"] is False
    assert schema["schema"]["properties"]["risk"]["enum"] == ["low", "medium", "high"]
    assert json.loads(body["messages"][0]["content"])["id"] == "PYSEC-2026-1473"


def test_a_valid_reply_becomes_a_plan_in_one_call(capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeApi("valid.json")
    result = call(fake)
    assert isinstance(result, plan.Plan)
    assert (result.package, result.from_version, result.to_version, result.risk) == ("jinja2", "3.1.2", "3.1.3", "low")
    assert len(fake.requests) == 1
    assert capsys.readouterr().out == "claude-haiku-5-5: 412 in, 58 out, $0.0000702\n"


def test_an_invalid_reply_is_sent_back_with_the_error_once_and_the_retry_is_used() -> None:
    fake = FakeApi("invalid.json", "valid_after_retry.json")
    result = call(fake)
    assert result.to_version == "3.1.3"
    retry = fake.sent(1)["messages"]
    assert [m["role"] for m in retry] == ["user", "assistant", "user"]
    assert "3.1.3 or later" in retry[1]["content"]
    assert "to_version" in retry[2]["content"]


def test_two_invalid_replies_raise_plan_error_and_never_return_a_default(capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeApi("invalid.json", "invalid.json")
    with pytest.raises(plan.PlanError, match="to_version"):
        call(fake)
    assert len(fake.requests) == 2
    assert capsys.readouterr().out.count("claude-haiku-5-5:") == 2


def test_a_valid_plan_can_still_be_wrong_so_it_is_only_a_claim() -> None:
    result = call(FakeApi("valid.json"))
    assert result.to_version in FINDING.fixed_versions
    wrong = result.model_copy(update={"to_version": "3.0.0"})
    assert plan.Plan.model_validate(wrong.model_dump()) == wrong
