"""Lesson 06 acceptance test: the model asks for tools, bumpproof checks each request and runs it, then loops.

It runs offline and needs no key. The model's replies are hand-made JSON files in the Messages API shape
(anthropic SDK 2.12.0 types) in tests/fixtures/lesson_06/. The scanner and Docker are fakes that record their calls;
the search reads the vectors recorded for lesson 05.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import FakeApi

from bumpproof import index, llm, tools
from bumpproof.config import Prices
from bumpproof.container import RunResult
from bumpproof.scan import Finding, ScanError

pytestmark = pytest.mark.lesson(6, builds=["tools"])

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lesson_06"
SAMPLE_APP = ROOT / "evals" / "sample_app"
VECTORS: dict[str, list[float]] = json.loads(
    (ROOT / "tests" / "fixtures" / "lesson_05" / "vectors.json").read_text(encoding="utf-8")
)
HAIKU = Prices(input_per_mtok=0.10, output_per_mtok=0.50, cache_write_per_mtok=0.125, cache_read_per_mtok=0.01)
FINDING = Finding(
    id="CVE-2024-56326",
    package="jinja2",
    installed_version="3.1.2",
    fixed_versions=["3.1.5"],
    severity="high",
    summary="x",
    sources=["osv"],
    aliases=[],
)
PYTEST_OUTPUT = "short test summary info\nPASSED tests/test_a.py::test_a\nFAILED tests/test_a.py::test_b - boom\n"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def body(content: str) -> str:
    """A tool result's text: lesson 08 wraps it as JSON data, and this reads it either way."""
    try:
        wrapped = json.loads(content)
    except json.JSONDecodeError:
        return content
    return str(wrapped["untrusted_data"]) if isinstance(wrapped, dict) and "untrusted_data" in wrapped else content


def embed(texts: list[str]) -> list[list[float]]:
    return [VECTORS.get(text, VECTORS[next(iter(VECTORS))]) for text in texts]


class Fakes:
    """Records every call the tools make to the scanner and to Docker."""

    def __init__(self) -> None:
        self.scans = 0
        self.containers = 0
        self.scan_error: Exception | None = None

    def scan(self, repo: Path) -> list[Finding]:
        self.scans += 1
        if self.scan_error:
            raise self.scan_error
        return [FINDING]

    def container(self, repo: Path, command: list[str], **kwargs: Any) -> RunResult:
        self.containers += 1
        return RunResult(exit_code=1, stdout=PYTEST_OUTPUT, stderr="")


@pytest.fixture(autouse=True)
def endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_API_KEY", "test-key")
    monkeypatch.delenv("BUMPPROOF_BASE_URL", raising=False)


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> Fakes:
    fake = Fakes()
    monkeypatch.setattr(tools, "scan", fake.scan)
    monkeypatch.setattr(tools, "run_in_container", fake.container)
    return fake


@pytest.fixture
def ws() -> tools.Workspace:
    return tools.Workspace(SAMPLE_APP, index.build_index(SAMPLE_APP, embed), embed)


def loop(fake: FakeApi, ws: tools.Workspace) -> str:
    client = llm.create_client(http_client=httpx2.Client(transport=httpx2.MockTransport(fake)))
    return tools.tool_loop(client, "claude-haiku-5-5", HAIKU, "Is jinja2 safe to keep?", ws)


def test_definitions_are_three_tools_with_closed_schemas_and_real_descriptions() -> None:
    defined = tools.definitions()
    assert [d["name"] for d in defined] == ["scan_dependencies", "search_code", "run_tests"]
    for d in defined:
        assert len(d["name"]) <= 64 and d["name"].replace("_", "").isalnum(), "names must match the API's pattern"
        assert d["description"].count(". ") >= 2, f"{d['name']}: describe what it does, when to use it, what it returns"
        schema = d["input_schema"]
        assert schema["additionalProperties"] is False, f"{d['name']}: the schema must close the input"
        assert not {"path", "command", "cmd", "url"} & set(schema.get("properties", {})), "no path or command field"


def test_an_unknown_tool_or_an_extra_field_comes_back_as_an_error_and_runs_nothing(
    fakes: Fakes, ws: tools.Workspace
) -> None:
    text, is_error = tools.run_tool("delete_file", {"path": "/"}, ws)
    assert is_error and "unknown tool" in text
    text, is_error = tools.run_tool("run_tests", {"command": "rm -rf /"}, ws)
    assert is_error and "refused its input" in text
    assert (fakes.scans, fakes.containers) == (0, 0), "a refused request must not reach the scanner or Docker"


def test_a_tool_failure_comes_back_as_an_error_result_not_an_exception(fakes: Fakes, ws: tools.Workspace) -> None:
    fakes.scan_error = ScanError("osv-scanner is not installed")
    text, is_error = tools.run_tool("scan_dependencies", {}, ws)
    assert is_error and "osv-scanner is not installed" in text


def test_the_loop_runs_each_tool_sends_the_results_back_and_returns_the_final_text(
    fakes: Fakes, ws: tools.Workspace
) -> None:
    fake = FakeApi(fixture("asks_two_tools.json"), fixture("answer.json"))
    answer = loop(fake, ws)
    assert answer.startswith("jinja2 3.1.2 has five advisories")
    assert len(fake.requests) == 2
    assert [fake.sent(n)["thinking"] for n in (0, 1)] == [{"type": "disabled"}] * 2, "every turn sends thinking off"
    turns = fake.sent(1)["messages"]
    assert [m["role"] for m in turns] == ["user", "assistant", "user"]
    results = [block for block in turns[2]["content"] if block["type"] == "tool_result"]
    assert [r["tool_use_id"] for r in results] == ["toolu_06a", "toolu_06b"], "one result per request, ids matching"
    assert not any(r.get("is_error") for r in results)
    assert fakes.scans == 1


def test_five_tool_use_replies_in_a_row_raise_tool_loop_error_after_exactly_five_requests(
    fakes: Fakes, ws: tools.Workspace
) -> None:
    fake = FakeApi(*[fixture("asks_scan.json")] * 5)
    with pytest.raises(tools.ToolLoopError, match="no answer after 5 calls"):
        loop(fake, ws)
    assert len(fake.requests) == tools.MAX_CALLS == 5


def test_a_reply_cut_off_at_max_tokens_raises_tool_loop_error_at_once(fakes: Fakes, ws: tools.Workspace) -> None:
    fake = FakeApi(fixture("cut_off.json"), fixture("answer.json"))
    with pytest.raises(tools.ToolLoopError, match="max_tokens"):
        loop(fake, ws)
    assert len(fake.requests) == 1


def test_run_tests_runs_once_per_run_and_later_requests_get_the_stored_result(
    fakes: Fakes, ws: tools.Workspace
) -> None:
    fake = FakeApi(fixture("asks_tests.json"), fixture("asks_tests.json"), fixture("answer.json"))
    loop(fake, ws)
    assert fakes.containers == 1, "the second request must not start another container"
    first, second = (
        [b for b in fake.sent(n)["messages"][-1]["content"] if b["type"] == "tool_result"][0] for n in (1, 2)
    )
    assert '"exit_code": 1' in body(first["content"]) and '"PASSED": 1' in body(first["content"]), (
        "the tool's text is in the result"
    )
    assert first["content"] == second["content"], "the stored result is sent again unchanged"


def test_requests_past_max_tool_runs_get_an_error_result_and_run_nothing(fakes: Fakes, ws: tools.Workspace) -> None:
    reply = json.loads(fixture("asks_scan.json"))
    template = reply["content"][0]
    reply["content"] = [{**template, "id": f"toolu_cap{n}"} for n in range(tools.MAX_TOOL_RUNS + 2)]
    fake = FakeApi(json.dumps(reply), fixture("answer.json"))
    loop(fake, ws)
    results = [b for b in fake.sent(1)["messages"][-1]["content"] if b["type"] == "tool_result"]
    assert len(results) == tools.MAX_TOOL_RUNS + 2, "every request still gets a result"
    assert fakes.scans == tools.MAX_TOOL_RUNS == 6
    over = results[tools.MAX_TOOL_RUNS :]
    assert all(r["is_error"] and "limit" in r["content"] for r in over)
    assert not any(r.get("is_error") for r in results[: tools.MAX_TOOL_RUNS])
