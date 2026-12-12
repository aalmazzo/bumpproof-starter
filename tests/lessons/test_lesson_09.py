"""Lesson 09 acceptance test: an MCP client lists bumpproof's three read-only tools and calls them in memory.

It runs offline and needs no key. The SDK's Client talks to the server object in the same process: no subprocess,
no port. The model's replies are recorded JSON in tests/fixtures/lesson_09/ (anthropic SDK 2.12.0 types), and the
scanners are replaced by their recorded output in tests/fixtures/scan/.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import FakeApi
from mcp import Client
from mcp.types import CallToolResult, TextContent

from bumpproof import llm, mcp_server
from bumpproof.scan import Finding, ScanError
from bumpproof.scan import scan as real_scan

pytestmark = [pytest.mark.lesson(9, builds=["mcp_server"]), pytest.mark.anyio]

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lesson_09"
SCANS = ROOT / "tests" / "fixtures" / "scan"
REPO = ROOT / "tests" / "fixtures" / "lesson_03" / "sample_repo"
NAMES = {"scan_dependencies", "explain_finding", "plan_upgrade"}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def reply(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def fake_run(command: list[str]) -> dict[str, Any]:
    name = "osv.json" if command[0] == "osv-scanner" else "pip_audit.json"
    loaded: dict[str, Any] = json.loads((SCANS / name).read_text(encoding="utf-8"))
    return loaded


def text_of(result: CallToolResult) -> str:
    return "".join(block.text for block in result.content if isinstance(block, TextContent))


def data(result: CallToolResult) -> str:
    """The tool's text inside lesson 08's wrapper; fails if the server did not wrap it."""
    wrapped = json.loads(text_of(result))
    assert set(wrapped) == {"source", "untrusted_data"}, wrapped
    return str(wrapped["untrusted_data"])


@pytest.fixture
def scans(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Counts scans; each one reads the recorded scanner output."""
    seen: list[Path] = []

    def scan(repo: Path) -> list[Finding]:
        seen.append(repo)
        return real_scan(repo, run=fake_run)

    monkeypatch.setattr(mcp_server, "scan", scan)
    return seen


def server(monkeypatch: pytest.MonkeyPatch, *bodies: str) -> tuple[Any, FakeApi]:
    monkeypatch.setenv("BUMPPROOF_API_KEY", "test-key")
    monkeypatch.delenv("BUMPPROOF_BASE_URL", raising=False)
    api = FakeApi(*bodies)
    client = llm.create_client(httpx2.Client(transport=httpx2.MockTransport(api)))
    return mcp_server.build_server(REPO, client), api


async def test_lists_three_read_only_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    built, api = server(monkeypatch)
    async with Client(built, raise_exceptions=True) as client:
        tools = (await client.list_tools()).tools
    assert {tool.name for tool in tools} == NAMES
    for tool in tools:
        assert tool.annotations is not None and tool.annotations.read_only_hint is True, tool.name
        assert tool.description, tool.name
    by_name = {tool.name: tool for tool in tools}
    assert by_name["scan_dependencies"].input_schema.get("properties", {}) == {}
    assert by_name["explain_finding"].input_schema["required"] == ["finding_id"]
    assert by_name["plan_upgrade"].input_schema["required"] == ["package"]
    assert api.requests == []


async def test_scan_returns_wrapped_findings_without_a_model_call(
    monkeypatch: pytest.MonkeyPatch, scans: list[Path]
) -> None:
    built, api = server(monkeypatch)
    async with Client(built, raise_exceptions=True) as client:
        result = await client.call_tool("scan_dependencies", {})
    assert not result.is_error, text_of(result)
    found = json.loads(data(result))
    assert {f["package"] for f in found} == {"jinja2"}
    assert "CVE-2024-22195" in {f["id"] for f in found}
    assert scans == [REPO]
    assert api.requests == []


async def test_explain_and_plan_each_make_one_model_call(monkeypatch: pytest.MonkeyPatch, scans: list[Path]) -> None:
    built, api = server(monkeypatch, reply("explain.json"), reply("plan.json"))
    async with Client(built, raise_exceptions=True) as client:
        explained = await client.call_tool("explain_finding", {"finding_id": "CVE-2024-22195"})
        planned = await client.call_tool("plan_upgrade", {"package": "Jinja2"})
    assert not explained.is_error, text_of(explained)
    assert "xmlattr" in data(explained)
    assert not planned.is_error, text_of(planned)
    assert json.loads(data(planned))["to_version"] == "3.1.6"
    assert len(api.requests) == 2
    sent = json.dumps(api.sent(0))
    assert "CVE-2024-22195" in sent and "SENTINEL-4f9a1c7e" not in sent  # deploy.pem stays out (lesson 03)


async def test_bad_input_and_unknown_tools_are_refused(monkeypatch: pytest.MonkeyPatch, scans: list[Path]) -> None:
    built, api = server(monkeypatch)
    async with Client(built, raise_exceptions=True) as client:
        traversal = await client.call_tool("plan_upgrade", {"package": "../etc"})
        unknown = await client.call_tool("explain_finding", {"finding_id": "CVE-0000-0000"})
        bump = await client.call_tool("bump", {"package": "jinja2"})
        odd_id = await client.call_tool("explain_finding", {"finding_id": "../etc"})
        long_id = await client.call_tool("explain_finding", {"finding_id": "CVE-" + "A" * 60})
        long_package = await client.call_tool("plan_upgrade", {"package": "a" * 101})
    assert traversal.is_error and unknown.is_error and bump.is_error
    assert odd_id.is_error and long_id.is_error and long_package.is_error
    assert "scan_dependencies" in text_of(unknown)
    assert len(scans) == 1  # the schema refused ../etc before any code ran
    assert api.requests == []


async def test_output_that_looks_like_a_secret_is_withheld(monkeypatch: pytest.MonkeyPatch, scans: list[Path]) -> None:
    built, api = server(monkeypatch, reply("leaks_secret.json"))
    async with Client(built, raise_exceptions=True) as client:
        result = await client.call_tool("explain_finding", {"finding_id": "CVE-2024-22195"})
    assert result.is_error
    assert "AKIA" not in text_of(result)
    assert len(api.requests) == 1


async def test_paid_calls_stop_at_the_limit(monkeypatch: pytest.MonkeyPatch, scans: list[Path]) -> None:
    monkeypatch.setattr(mcp_server, "MAX_PAID_CALLS", 1)
    built, api = server(monkeypatch, reply("explain.json"))
    async with Client(built, raise_exceptions=True) as client:
        first = await client.call_tool("explain_finding", {"finding_id": "CVE-2024-22195"})
        second = await client.call_tool("explain_finding", {"finding_id": "CVE-2024-22195"})
    assert not first.is_error, text_of(first)
    assert second.is_error and "limit" in text_of(second)
    assert len(api.requests) == 1


async def test_plan_output_that_looks_like_a_secret_is_withheld(
    monkeypatch: pytest.MonkeyPatch, scans: list[Path]
) -> None:
    built, api = server(monkeypatch, reply("leaks_secret_plan.json"))
    async with Client(built, raise_exceptions=True) as client:
        result = await client.call_tool("plan_upgrade", {"package": "jinja2"})
    assert result.is_error
    assert "AKIA" not in text_of(result)
    assert len(api.requests) == 1


async def test_plan_calls_count_toward_the_limit(monkeypatch: pytest.MonkeyPatch, scans: list[Path]) -> None:
    monkeypatch.setattr(mcp_server, "MAX_PAID_CALLS", 1)
    built, api = server(monkeypatch, reply("explain.json"), reply("plan.json"))
    async with Client(built, raise_exceptions=True) as client:
        first = await client.call_tool("explain_finding", {"finding_id": "CVE-2024-22195"})
        second = await client.call_tool("plan_upgrade", {"package": "jinja2"})
    assert not first.is_error, text_of(first)
    assert second.is_error and "limit" in text_of(second)
    assert len(api.requests) == 1


KEY = "AKIAIOSFODNN7EXAMPLE"


async def test_error_text_goes_through_the_secret_filter_and_the_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Exception] = [ScanError(f"osv-scanner failed: token {KEY}"), ScanError("osv-scanner is not installed")]

    def scan(repo: Path) -> list[Finding]:
        raise errors.pop(0)

    monkeypatch.setattr(mcp_server, "scan", scan)
    built, _ = server(monkeypatch)
    async with Client(built, raise_exceptions=True) as client:
        leaked = await client.call_tool("scan_dependencies", {})
        plain = await client.call_tool("scan_dependencies", {})
    assert leaked.is_error and KEY not in text_of(leaked) and "withheld" in text_of(leaked)
    wrapped = text_of(plain)  # the SDK puts "Error executing tool ...: " before the message
    assert plain.is_error
    assert json.loads(wrapped[wrapped.index("{") :])["untrusted_data"] == "scan failed: osv-scanner is not installed"


async def test_a_plan_error_holding_a_secret_is_withheld(monkeypatch: pytest.MonkeyPatch, scans: list[Path]) -> None:
    class PlanError(Exception):  # stands in for plan.PlanError, which the bare starter does not define yet
        pass

    def plan(*args: Any, **kwargs: Any) -> None:
        raise PlanError(f"the plan names {KEY}, which is not a package")

    monkeypatch.setattr(mcp_server.plan_module, "PlanError", PlanError, raising=False)
    monkeypatch.setattr(mcp_server.plan_module, "plan", plan)
    built, _ = server(monkeypatch)
    async with Client(built, raise_exceptions=True) as client:
        result = await client.call_tool("plan_upgrade", {"package": "jinja2"})
    assert result.is_error and KEY not in text_of(result) and "withheld" in text_of(result)
