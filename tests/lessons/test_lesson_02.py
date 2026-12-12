"""Lesson 02 acceptance test: the model returns a fix plan as JSON, and bumpproof validates and checks it.

It runs offline. The SDK talks to a fake transport that answers each call with the next file from
tests/fixtures/lesson_02/. Those files are hand-made in the shape of the Messages API response (anthropic SDK
2.12.0 types), not recorded: valid.json holds a valid plan, invalid.json a plan whose to_version is not a
version, valid_after_retry.json the corrected plan, wrong_version.json a valid plan that leaves an advisory open,
wrong_package.json a plan for another package, refusal.json and cut_off.json replies that stopped early. The
findings are the five jinja2 3.1.2 advisories of tests/fixtures/scan/pip_audit.json; 3.1.6 fixes all five.
"""

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import FakeApi

from bumpproof import llm, plan
from bumpproof.config import Prices
from bumpproof.scan import Finding, merge, parse_pip_audit

pytestmark = pytest.mark.lesson(2, builds=["llm", "cost", "plan"])

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
HAIKU = Prices(input_per_mtok=0.10, output_per_mtok=0.50, cache_write_per_mtok=0.125, cache_read_per_mtok=0.01)
FINDINGS = merge(parse_pip_audit(json.loads((FIXTURES / "scan" / "pip_audit.json").read_text(encoding="utf-8"))))


def fixture(name: str) -> str:
    return (FIXTURES / "lesson_02" / name).read_text(encoding="utf-8")


def call(fake: FakeApi, findings: list[Finding] = FINDINGS) -> Any:
    client = llm.create_client(http_client=httpx2.Client(transport=httpx2.MockTransport(fake)))
    return plan.plan(client, "claude-haiku-5-5", HAIKU, findings)


@pytest.fixture(autouse=True)
def endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_API_KEY", "test-key")
    monkeypatch.delenv("BUMPPROOF_BASE_URL", raising=False)


def test_the_request_asks_for_json_that_matches_the_plan_schema() -> None:
    fake = FakeApi(fixture("valid.json"))
    call(fake)
    body = fake.sent(0)
    assert body["thinking"] == {"type": "disabled"}, "thinking would spend the max_tokens the plan needs"
    schema = body["output_config"]["format"]
    assert schema["type"] == "json_schema"
    assert set(schema["schema"]["required"]) == {"package", "from_version", "to_version", "reason", "risk"}
    assert schema["schema"]["additionalProperties"] is False
    assert schema["schema"]["properties"]["risk"]["enum"] == ["low", "medium", "high"]
    sent = json.loads(body["messages"][0]["content"])
    assert [f["id"] for f in sent] == [f.id for f in FINDINGS], "the model gets every finding of the package, not one"


def test_a_valid_reply_becomes_a_plan_in_one_call(capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeApi(fixture("valid.json"))
    result = call(fake)
    assert isinstance(result, plan.Plan)
    assert (result.package, result.from_version, result.to_version, result.risk) == ("jinja2", "3.1.2", "3.1.6", "low")
    assert len(fake.requests) == 1
    printed = capsys.readouterr()
    assert printed.err == "claude-haiku-5-5: 1740 in, 74 out, $0.0002110\n"
    assert printed.out == ""


def test_an_invalid_reply_is_sent_back_with_the_error_once_and_the_retry_is_used() -> None:
    fake = FakeApi(fixture("invalid.json"), fixture("valid_after_retry.json"))
    result = call(fake)
    assert result.to_version == "3.1.6"
    retry = fake.sent(1)["messages"]
    assert [m["role"] for m in retry] == ["user", "assistant", "user"]
    assert "3.1.6 or later" in retry[1]["content"]
    assert "to_version" in retry[2]["content"]


def test_two_invalid_replies_raise_plan_error_and_never_return_a_default(capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeApi(fixture("invalid.json"), fixture("invalid.json"))
    with pytest.raises(plan.PlanError, match="to_version"):
        call(fake)
    assert len(fake.requests) == 2
    assert capsys.readouterr().err.count("claude-haiku-5-5:") == 2


def test_a_valid_plan_that_leaves_an_advisory_open_raises_plan_error_without_a_retry() -> None:
    fake = FakeApi(fixture("wrong_version.json"), fixture("valid.json"))
    with pytest.raises(plan.PlanError, match="does not fix every finding") as refused:
        call(fake)
    assert len(fake.requests) == 1, "a wrong plan is not a validation error, so there is no retry"
    assert refused.value.proposal is not None and refused.value.proposal.to_version == "3.1.3", (
        "the refused plan is kept"
    )
    assert call(FakeApi(fixture("wrong_version.json")), FINDINGS[:1]).to_version == "3.1.3"


def test_versions_already_tried_are_sent_with_their_reasons() -> None:
    fake = FakeApi(fixture("valid.json"))
    client = llm.create_client(http_client=httpx2.Client(transport=httpx2.MockTransport(fake)))
    plan.plan(client, "claude-haiku-5-5", HAIKU, FINDINGS, tried={"3.1.5": ["tests: exit code 1, 0 passed"]})
    sent = fake.sent(0)["messages"][0]["content"]
    assert "already tried" in sent and "3.1.5" in sent and "exit code 1" in sent
    assert json.loads(sent.split("\n\n")[0])[0]["id"] == FINDINGS[0].id, "the findings stay first, as plain JSON"


def test_a_plan_for_another_package_raises_plan_error() -> None:
    with pytest.raises(plan.PlanError, match="does not fix every finding"):
        call(FakeApi(fixture("wrong_package.json")))


@pytest.mark.parametrize("reply, text", [("refusal.json", "refused"), ("cut_off.json", "raise max_tokens")])
def test_a_refusal_or_a_cut_off_reply_raises_plan_error_at_once(reply: str, text: str) -> None:
    fake = FakeApi(fixture(reply), fixture("valid.json"))
    with pytest.raises(plan.PlanError, match=text):
        call(fake)
    assert len(fake.requests) == 1, "retrying a refusal or the same max_tokens cannot help"


def test_findings_the_check_cannot_use_stop_before_any_call() -> None:
    fake = FakeApi(fixture("valid.json"))
    with pytest.raises(plan.PlanError, match="no fixed version"):
        call(fake, [FINDINGS[0].model_copy(update={"fixed_versions": []})])
    with pytest.raises(ValueError, match="one package"):
        call(fake, [FINDINGS[0], FINDINGS[1].model_copy(update={"package": "flask"})])
    assert fake.requests == []
