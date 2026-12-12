"""Lesson 10 acceptance test: one gateway routes each task, falls back on overload and stops a run at its budget.

It runs offline and needs no key, no network and no Docker. The model's replies are the recorded JSON files of
lessons 01, 02, 03 and 07, plus an overloaded_error body in tests/fixtures/lesson_10/. The Anthropic client and the
LiteLLM client both send their requests to a fake transport that records them.
"""

from __future__ import annotations

import importlib.abc
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import httpx2
import pytest

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")  # keeps this file's own LiteLLM import offline

from bumpproof import context, gateway
from bumpproof.agent import Fix
from bumpproof.config import load_config
from bumpproof.cost import cost_usd
from bumpproof.explain import explain
from bumpproof.plan import plan
from bumpproof.scan import merge, parse_pip_audit

pytestmark = pytest.mark.lesson(10, builds=["gateway"])

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
CONFIG = load_config(ROOT / "bumpproof.toml")
HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"
JINJA2 = [
    f
    for f in merge(parse_pip_audit(json.loads((FIXTURES / "scan" / "pip_audit.json").read_text(encoding="utf-8"))))
    if f.package == "jinja2"
]


def body(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeApi:
    """Answers each request with the next (status, body) pair and keeps every request body."""

    def __init__(self, *replies: tuple[int, str]) -> None:
        self.replies: list[tuple[int, str]] = list(replies)
        self.sent: list[dict[str, Any]] = []

    def answer(self, content: bytes) -> tuple[int, str]:
        self.sent.append(json.loads(content))
        return self.replies[len(self.sent) - 1]

    def anthropic(self) -> anthropic.Anthropic:
        def handle(request: httpx2.Request) -> httpx2.Response:
            status, text = self.answer(request.content)
            return httpx2.Response(status, text=text, headers={"content-type": "application/json"})

        transport = httpx2.MockTransport(handle)
        # max_retries=0: the SDK would retry a 529 twice before raising, and these tests check what happens after
        return anthropic.Anthropic(
            api_key="test",
            base_url="https://example.invalid",
            max_retries=0,
            http_client=httpx2.Client(transport=transport),
        )


def ok(name: str) -> tuple[int, str]:
    return 200, body(name)


OVERLOADED = (529, body("lesson_10/overloaded.json"))


def test_routes_send_explain_and_plan_to_haiku_and_fix_to_sonnet_and_refuse_a_model_without_prices() -> None:
    assert gateway.route(CONFIG, "explain")[0] == HAIKU
    assert gateway.route(CONFIG, "plan")[0] == HAIKU
    assert gateway.route(CONFIG, "fix") == (SONNET, CONFIG.prices[SONNET])
    settings = gateway.load_settings(ROOT / "bumpproof.toml")
    assert settings.client == "anthropic" and settings.fallbacks == {SONNET: HAIKU}
    with pytest.raises(ValueError, match="no prices for claude-opus-5-5"):
        gateway.prices_of(CONFIG, "claude-opus-5-5")
    with pytest.raises(ValueError, match="no prices for claude-opus-5-5"):
        gateway.Gateway(FakeApi().anthropic(), CONFIG.prices, 1.0, {SONNET: "claude-opus-5-5"})


def test_earlier_code_calls_through_the_gateway_and_every_call_is_counted() -> None:
    api = FakeApi(ok("lesson_03/cache_write.json"), ok("lesson_02/valid.json"))
    gw = gateway.Gateway(api.anthropic(), CONFIG.prices, 1.0, {})
    ctx = context.RepoContext(package="jinja2", lines=["requirements.txt: jinja2==3.1.2"], refused=[])
    first = explain(gw, HAIKU, CONFIG.prices[HAIKU], ctx, JINJA2[0])  # type: ignore[arg-type]
    proposed = plan(gw, HAIKU, CONFIG.prices[HAIKU], JINJA2)  # type: ignore[arg-type]
    second = json.loads(body("lesson_02/valid.json"))
    expected = cost_usd(first.usage, CONFIG.prices[HAIKU]) + cost_usd(
        anthropic.types.Usage.model_validate(second["usage"]), CONFIG.prices[HAIKU]
    )
    assert proposed.to_version == "3.1.6"
    assert gw.calls == 2 and gw.spend_usd == pytest.approx(expected)
    assert [sent["model"] for sent in api.sent] == [HAIKU, HAIKU]


def test_the_budget_stops_the_run_before_the_next_request_is_sent() -> None:
    api = FakeApi(ok("lesson_01/end_turn.json"), ok("lesson_01/end_turn.json"))
    gw = gateway.Gateway(api.anthropic(), CONFIG.prices, 0.00001, {})
    request = {"model": HAIKU, "max_tokens": 64, "messages": [{"role": "user", "content": "What is a token?"}]}
    gw.create(**request)
    with pytest.raises(gateway.BudgetError, match="of its \\$0.00 budget"):
        gw.create(**request)
    assert len(api.sent) == 1 and gw.calls == 1


def test_an_overloaded_model_falls_back_once_and_the_backup_prices_the_call() -> None:
    api = FakeApi(OVERLOADED, ok("lesson_01/end_turn.json"))
    gw = gateway.Gateway(api.anthropic(), CONFIG.prices, 1.0, {SONNET: HAIKU})
    request = {"model": SONNET, "max_tokens": 64, "messages": [{"role": "user", "content": "What is a token?"}]}
    message = gw.create(**request, thinking={"type": "disabled"})
    assert [sent["model"] for sent in api.sent] == [SONNET, HAIKU]
    assert [sent["thinking"] for sent in api.sent] == [{"type": "between_tools"}, {"type": "disabled"}], (
        "Sonnet 5.5 refuses thinking disabled; each model gets its own value for thinking off"
    )
    assert gw.fell_back == 1 and gw.spend_usd == pytest.approx(cost_usd(message.usage, CONFIG.prices[HAIKU]))

    api = FakeApi(OVERLOADED)
    gw = gateway.Gateway(api.anthropic(), CONFIG.prices, 1.0, {SONNET: HAIKU})
    with pytest.raises(anthropic.OverloadedError):
        gw.create(model=HAIKU, max_tokens=64, messages=[{"role": "user", "content": "What is a token?"}])
    assert len(api.sent) == 1 and gw.calls == 0 and gw.spend_usd == 0.0


def test_the_litellm_client_returns_the_same_message_and_refuses_what_it_cannot_translate() -> None:
    from litellm.llms.custom_httpx.http_handler import HTTPHandler

    api = FakeApi(ok("lesson_01/end_turn.json"), ok("lesson_01/end_turn.json"))

    def handle(request: httpx.Request) -> httpx.Response:
        status, text = api.answer(request.content)
        return httpx.Response(status, text=text, headers={"content-type": "application/json"})

    client = gateway.LiteLLMClient(
        api_key="test",
        api_base="https://example.invalid",
        client=HTTPHandler(client=httpx.Client(transport=httpx.MockTransport(handle))),
    )
    request: dict[str, Any] = {
        "model": HAIKU,
        "max_tokens": 64,
        "system": "Answer in one sentence.",
        "messages": [{"role": "user", "content": "What is a token?"}],
        "thinking": {"type": "disabled"},
    }
    through_litellm = client.messages.create(**request)
    direct = api.anthropic().messages.create(**request)
    assert through_litellm.content[0].text == direct.content[0].text  # type: ignore[union-attr]
    assert (through_litellm.usage.input_tokens, through_litellm.usage.output_tokens) == (
        direct.usage.input_tokens,
        direct.usage.output_tokens,
    )
    assert api.sent[0]["model"] == HAIKU and "Answer in one sentence." in json.dumps(api.sent[0]["system"])
    assert api.sent[0]["thinking"] == api.sent[1]["thinking"] == {"type": "disabled"}, "LiteLLM sends thinking off too"
    with pytest.raises(ValueError, match="does not translate tools"):
        client.messages.create(**request, tools=[])
    assert len(api.sent) == 2


def test_score_runs_each_model_a_route_or_fallback_can_reach_with_no_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    config = CONFIG.model_copy(update={"evals": {**CONFIG.evals, "trials": 1}})
    plans = [ok("lesson_02/valid.json")] * 11
    choices = [ok(f"lesson_07/choice_{n}.json") for n in range(1, 6)]
    api = FakeApi(*plans, *choices, *choices)
    gw = gateway.Gateway(api.anthropic(), CONFIG.prices, 1.0, {})
    monkeypatch.chdir(ROOT)
    reports = gateway.score(gw, config, {SONNET: HAIKU})
    assert [r.name for r in reports] == [
        "plan on claude-haiku-5-5",
        "fix on claude-sonnet-5-5",
        "fix on claude-haiku-5-5",
    ]
    assert [sent["model"] for sent in api.sent] == [HAIKU] * 11 + [SONNET] * 5 + [HAIKU] * 5
    assert [sent["thinking"]["type"] for sent in api.sent] == ["disabled"] * 11 + ["between_tools"] * 5 + [
        "disabled"
    ] * 5
    assert gw.fell_back == 0


def test_run_explains_and_plans_on_haiku_and_runs_the_agent_on_sonnet(monkeypatch: pytest.MonkeyPatch) -> None:
    used: list[tuple[str, str]] = []

    def record(step: str, result: Any) -> Any:
        def call(client: Any, model: str, *args: Any) -> Any:
            assert isinstance(client, gateway.Gateway)
            used.append((step, model))
            return result

        return call

    monkeypatch.setattr(gateway, "scan", lambda repo: JINJA2)
    monkeypatch.setattr(gateway, "build_context", lambda repo, package: None)
    monkeypatch.setattr(gateway, "explain", record("explain", SimpleNamespace(content=[])))
    monkeypatch.setattr(gateway, "fix_workflow", record("plan", Fix(to_version=None, by="plan failed")))
    monkeypatch.setattr(gateway, "run_agent", record("fix", Fix(to_version="3.1.6", by="agent")))
    ws: Any = type("Ws", (), {"repo": ROOT / "evals" / "sample_app"})()
    fix = gateway.run(gateway.Gateway(FakeApi().anthropic(), CONFIG.prices, 1.0, {}), CONFIG, ws, "jinja2")
    assert fix.to_version == "3.1.6"
    assert used == [("explain", HAIKU), ("plan", HAIKU), ("fix", SONNET)]


REQUEST: dict[str, Any] = {"max_tokens": 64, "messages": [{"role": "user", "content": "What is a token?"}]}


def test_only_an_overload_falls_back_and_a_failed_call_is_not_counted() -> None:
    for status in (500, 400):
        api = FakeApi((status, OVERLOADED[1]))
        gw = gateway.Gateway(api.anthropic(), CONFIG.prices, 1.0, {SONNET: HAIKU})
        with pytest.raises(anthropic.APIStatusError) as raised:
            gw.create(model=SONNET, **REQUEST)
        assert not isinstance(raised.value, anthropic.OverloadedError)
        assert len(api.sent) == 1 and gw.fell_back == 0 and gw.calls == 0 and gw.spend_usd == 0.0


def test_spend_counts_every_call_including_the_fallback() -> None:
    api = FakeApi(ok("lesson_01/end_turn.json"), OVERLOADED, ok("lesson_01/end_turn.json"))
    gw = gateway.Gateway(api.anthropic(), CONFIG.prices, 1.0, {SONNET: HAIKU})
    first = gw.create(model=SONNET, **REQUEST)
    after_first = gw.spend_usd
    second = gw.create(model=SONNET, **REQUEST)  # overloaded on Sonnet, answered by Haiku
    assert after_first == pytest.approx(cost_usd(first.usage, CONFIG.prices[SONNET]))
    assert gw.calls == 2 and gw.fell_back == 1
    assert gw.spend_usd == pytest.approx(after_first + cost_usd(second.usage, CONFIG.prices[HAIKU]))


def test_a_run_whose_spend_equals_the_budget_sends_nothing_more() -> None:
    probe = gateway.Gateway(FakeApi(ok("lesson_01/end_turn.json")).anthropic(), CONFIG.prices, 1.0, {})
    probe.create(model=HAIKU, **REQUEST)
    api = FakeApi(ok("lesson_01/end_turn.json"), ok("lesson_01/end_turn.json"))
    gw = gateway.Gateway(api.anthropic(), CONFIG.prices, probe.spend_usd, {})
    gw.create(model=HAIKU, **REQUEST)
    with pytest.raises(gateway.BudgetError):
        gw.create(model=HAIKU, **REQUEST)
    assert len(api.sent) == 1


def test_route_reads_each_task_from_the_config() -> None:
    config = CONFIG.model_copy(update={"models": {**CONFIG.models, "explain": SONNET, "plan": SONNET, "fix": HAIKU}})
    assert gateway.route(config, "explain") == (SONNET, CONFIG.prices[SONNET])
    assert gateway.route(config, "plan") == (SONNET, CONFIG.prices[SONNET])
    assert gateway.route(config, "fix") == (HAIKU, CONFIG.prices[HAIKU])


def test_run_does_not_start_the_agent_when_the_plan_found_a_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(gateway, "scan", lambda repo: JINJA2)
    monkeypatch.setattr(gateway, "build_context", lambda repo, package: None)
    monkeypatch.setattr(gateway, "explain", lambda *a: SimpleNamespace(content=[]))
    monkeypatch.setattr(gateway, "fix_workflow", lambda *a: Fix(to_version="3.1.6", by="plan"))
    monkeypatch.setattr(gateway, "run_agent", lambda *a: calls.append("agent"))
    ws: Any = type("Ws", (), {"repo": ROOT / "evals" / "sample_app"})()
    fix = gateway.run(gateway.Gateway(FakeApi().anthropic(), CONFIG.prices, 1.0, {}), CONFIG, ws, "jinja2")
    assert fix.by == "plan" and calls == []


def test_score_in_main_builds_a_gateway_with_no_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = gateway.Settings(budget_usd=0.1, fallbacks={SONNET: HAIKU})
    seen: dict[str, Any] = {}

    def fake_score(gw: Any, config: Any, fallbacks: dict[str, str]) -> list[Any]:
        seen.update(gateway_fallbacks=gw.fallbacks, score_fallbacks=fallbacks)
        return []

    monkeypatch.setattr(gateway, "load_config", lambda: CONFIG)
    monkeypatch.setattr(gateway, "load_settings", lambda: settings)
    monkeypatch.setattr(gateway, "build_client", lambda s: FakeApi().anthropic())
    monkeypatch.setattr(gateway, "score", fake_score)
    assert gateway.main(["score"]) == 0
    assert seen == {"gateway_fallbacks": {}, "score_fallbacks": {SONNET: HAIKU}}


def test_run_sends_each_step_to_the_model_its_task_names(monkeypatch: pytest.MonkeyPatch) -> None:
    used: list[tuple[str, str]] = []

    def record(step: str, result: Any) -> Any:
        def call(client: Any, model: str, *args: Any) -> Any:
            used.append((step, model))
            return result

        return call

    config = CONFIG.model_copy(
        update={"models": {**CONFIG.models, "explain": SONNET, "plan": HAIKU, "fix": "claude-opus-5-5"}}
    )
    monkeypatch.setattr(gateway, "scan", lambda repo: JINJA2)
    monkeypatch.setattr(gateway, "build_context", lambda repo, package: None)
    monkeypatch.setattr(gateway, "explain", record("explain", SimpleNamespace(content=[])))
    monkeypatch.setattr(gateway, "fix_workflow", record("plan", Fix(to_version=None, by="plan failed")))
    monkeypatch.setattr(gateway, "run_agent", record("fix", Fix(to_version="3.1.6", by="agent")))
    monkeypatch.setattr(gateway, "prices_of", lambda config, model: CONFIG.prices[HAIKU])
    ws: Any = type("Ws", (), {"repo": ROOT / "evals" / "sample_app"})()
    gateway.run(gateway.Gateway(FakeApi().anthropic(), CONFIG.prices, 1.0, {}), config, ws, "jinja2")
    assert used == [("explain", SONNET), ("plan", HAIKU), ("fix", "claude-opus-5-5")]


def test_litellm_client_asks_for_the_bundled_price_map_before_litellm_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str | None] = []

    class FakeLiteLLM(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        """A stand-in whose import records the variable, which the real package reads while it loads."""

        def find_spec(self, name: str, *args: Any) -> Any:
            return importlib.util.spec_from_loader(name, self) if name == "litellm" else None

        def exec_module(self, module: Any) -> None:
            seen.append(os.environ.get("LITELLM_LOCAL_MODEL_COST_MAP"))
            module.completion = lambda **kwargs: (_ for _ in ()).throw(RuntimeError("stop"))

    monkeypatch.delenv("LITELLM_LOCAL_MODEL_COST_MAP")
    monkeypatch.delitem(sys.modules, "litellm", raising=False)
    monkeypatch.setattr(sys, "meta_path", [FakeLiteLLM(), *sys.meta_path])
    with pytest.raises(RuntimeError, match="stop"):
        gateway.LiteLLMClient().create(model=HAIKU, max_tokens=8, messages=[{"role": "user", "content": "hi"}])
    assert seen == ["True"], "the variable is set before litellm loads, so it never downloads its price map"
