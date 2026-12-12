"""Lesson 07 acceptance test: a fixed workflow and a capped agent loop fix a package, and a gate decides.

It runs offline and needs no key, no network and no Docker. The model's replies are hand-made JSON files in the
Messages API shape in tests/fixtures/lesson_07/. The scanner and the container are fakes that record their calls:
the scan returns the recorded jinja2 findings, and the container passes every version except the ones a test names.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import FakeApi

from bumpproof import agent, evals, index, llm, tools
from bumpproof.config import Prices
from bumpproof.container import RunResult
from bumpproof.scan import Finding, ScanError, merge, parse_pip_audit

pytestmark = pytest.mark.lesson(7, builds=["agent"])

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lesson_07"
SAMPLE_APP = ROOT / "evals" / "sample_app"
HAIKU = Prices(input_per_mtok=0.10, output_per_mtok=0.50, cache_write_per_mtok=0.125, cache_read_per_mtok=0.01)
FINDINGS = [
    f
    for f in merge(
        parse_pip_audit(json.loads((ROOT / "tests" / "fixtures" / "scan" / "pip_audit.json").read_text("utf-8")))
    )
    if f.package == "jinja2"
]
PASSING = "short test summary info\nPASSED tests/test_a.py::test_a\n"
FAILING = "short test summary info\nPASSED tests/test_a.py::test_a\nFAILED tests/test_a.py::test_b - boom\n"
VECTORS: dict[str, list[float]] = json.loads(
    (ROOT / "tests" / "fixtures" / "lesson_05" / "vectors.json").read_text(encoding="utf-8")
)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def embed(texts: list[str]) -> list[list[float]]:
    return [VECTORS.get(text, VECTORS[next(iter(VECTORS))]) for text in texts]


class Fakes:
    """Records every scan and every container run; the container fails the versions in failing."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.agent_scans = 0
        self.tool_scans = 0
        self.pins: list[str] = []
        self.failing: set[str] = set()
        self.leftover: list[Finding] = []
        self.container_result: RunResult | None = None
        self.copy_names: list[str] = []
        self.link_kept = False
        self.scan_error: Exception | None = None

    def agent_scan(self, repo: Path) -> list[Finding]:
        """The scan of the repo itself returns the findings; the scan of a pinned copy returns the leftovers."""
        if repo == self.repo:
            self.agent_scans += 1
            return FINDINGS
        if self.scan_error:
            raise self.scan_error
        return self.leftover

    def tool_scan(self, repo: Path) -> list[Finding]:
        self.tool_scans += 1
        return FINDINGS

    def container(self, repo: Path, command: list[str], **kwargs: Any) -> RunResult:
        pin = (repo / "requirements.txt").read_text(encoding="utf-8").strip().split("==")[1]
        self.pins.append(pin)
        self.copy_names = sorted(path.name for path in repo.iterdir())
        self.link_kept = (repo / "link").is_symlink()
        if self.container_result is not None:
            return self.container_result
        return RunResult(
            exit_code=1 if pin in self.failing else 0, stdout=FAILING if pin in self.failing else PASSING, stderr=""
        )


@pytest.fixture(autouse=True)
def endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_API_KEY", "test-key")
    monkeypatch.delenv("BUMPPROOF_BASE_URL", raising=False)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "app"
    path.mkdir()
    (path / "requirements.txt").write_text("Jinja2==3.1.2\n", encoding="utf-8")
    (path / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (path / ".git").mkdir()
    (path / ".venv").mkdir()
    (path / "link").symlink_to("/etc/hosts")
    return path


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch, repo: Path) -> Fakes:
    fake = Fakes(repo)
    monkeypatch.setattr(agent, "scan", fake.agent_scan)
    monkeypatch.setattr(agent, "run_in_container", fake.container)
    monkeypatch.setattr(tools, "scan", fake.tool_scan)
    monkeypatch.setattr(tools, "run_in_container", fake.container)
    return fake


@pytest.fixture
def ws(repo: Path) -> tools.Workspace:
    return tools.Workspace(repo, index.build_index(SAMPLE_APP, embed), embed)


def client_for(fake: FakeApi) -> Any:
    return llm.create_client(http_client=httpx2.Client(transport=httpx2.MockTransport(fake)))


def last_results(fake: FakeApi, n: int) -> list[dict[str, Any]]:
    """The tool_result blocks the model got in request n."""
    return [b for b in fake.sent(n)["messages"][-1]["content"] if b["type"] == "tool_result"]


def django(*fixed: list[str]) -> list[Finding]:
    """One django 5.0.0 finding for each list of fixed versions."""
    return [
        Finding(
            id=f"D{n}",
            package="django",
            installed_version="5.0.0",
            fixed_versions=f,
            severity=None,
            summary="",
            sources=[],
        )
        for n, f in enumerate(fixed)
    ]


def test_lowest_fix_is_the_lowest_version_that_fixes_every_finding_above_the_installed_one() -> None:
    assert agent.lowest_fix(FINDINGS) == "3.1.6", "a version that leaves one advisory open is not enough"
    assert agent.lowest_fix(FINDINGS[:1]) is not None and agent.lowest_fix(FINDINGS[:1]) != "3.1.6"
    assert agent.lowest_fix(django(["4.2.16", "5.0.9", "5.1.1"])) == "5.0.9", "the fix of the installed release line"
    assert agent.lowest_fix(django(["5.0.9", "5.1.1"], ["5.1.0"])) == "5.1.1", "5.1.0 is open: 5.1.1 is the first fix"
    assert agent.lowest_fix([]) is None
    assert agent.lowest_fix([FINDINGS[0].model_copy(update={"fixed_versions": []})]) is None


def test_verify_fails_on_a_leftover_finding_on_exit_0_with_no_passed_test_and_on_a_timeout(
    fakes: Fakes, repo: Path
) -> None:
    assert agent.verify(repo, "jinja2", "3.1.6").passed
    assert fakes.pins == ["3.1.6"], "the copy pins the package once, under the name the manifest uses"
    assert (repo / "requirements.txt").read_text(encoding="utf-8") == "Jinja2==3.1.2\n", "the repo itself is untouched"
    assert fakes.copy_names == ["app.py", "link", "requirements.txt"], "the copy leaves out .git and .venv"
    assert fakes.link_kept, "a symlink is copied as a symlink, so the copy cannot pull in a file from outside"

    fakes.leftover = FINDINGS[:1]
    verdict = agent.verify(repo, "jinja2", "3.1.6")
    assert not verdict.passed and any(FINDINGS[0].id in reason for reason in verdict.reasons)
    fakes.leftover = []

    fakes.scan_error = ScanError("osv-scanner is not installed")
    verdict = agent.verify(repo, "jinja2", "3.1.6")
    assert not verdict.passed and verdict.reasons == ["rescan: osv-scanner is not installed"], (
        "a scan error is a verdict"
    )
    fakes.scan_error = None

    fakes.container_result = RunResult(exit_code=0, stdout="short test summary info\n", stderr="")
    assert not agent.verify(repo, "jinja2", "3.1.6").passed, "exit 0 with no PASSED test shows nothing"

    fakes.container_result = RunResult(exit_code=None, stdout="", stderr="timed out after 600 s")
    assert not agent.verify(repo, "jinja2", "3.1.6").passed, "a timeout is a failure"
    fakes.container_result = None


def test_verify_marks_a_container_timeout_as_infrastructure_and_a_real_failure_as_not(fakes: Fakes, repo: Path) -> None:
    fakes.container_result = RunResult(exit_code=None, stdout="", stderr="timed out after 600 s")
    timeout = agent.verify(repo, "jinja2", "3.1.6")
    assert not timeout.passed and timeout.infrastructure, "the version was never judged"
    fakes.container_result = RunResult(
        exit_code=1, stdout="short test summary info\nPASSED a::b\nFAILED a::c - boom\n", stderr=""
    )
    failed = agent.verify(repo, "jinja2", "3.1.6")
    assert not failed.passed and not failed.infrastructure, "a failing test is the version's own failure"
    fakes.leftover = FINDINGS[:1]
    fakes.container_result = RunResult(exit_code=None, stdout="", stderr="timed out after 600 s")
    assert not agent.verify(repo, "jinja2", "3.1.6").infrastructure, "a finding left open already fails it"


def test_verify_marks_a_scan_error_in_the_rescan_as_infrastructure(fakes: Fakes, repo: Path) -> None:
    fakes.scan_error = ScanError("osv-scanner is not installed")
    assert agent.verify(repo, "jinja2", "3.1.6").infrastructure
    fakes.scan_error = None
    fakes.leftover = FINDINGS[:1]
    assert not agent.verify(repo, "jinja2", "3.1.6").infrastructure, "a leftover finding is a real failure"


def test_verify_never_writes_through_a_manifest_that_is_a_symlink(fakes: Fakes, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("Jinja2==3.1.2\n", encoding="utf-8")
    for name, target in (("absolute", outside), ("relative", Path("..") / "outside.txt")):
        repo = tmp_path / name
        repo.mkdir()
        (repo / "requirements.txt").symlink_to(target)
        verdict = agent.verify(repo, "jinja2", "3.1.6")
        assert not verdict.passed and "symlink" in verdict.reasons[0], name
    assert outside.read_text(encoding="utf-8") == "Jinja2==3.1.2\n", "the file the link points to is untouched"
    assert fakes.pins == [], "no container ran on a manifest the gate could not pin"


def test_fix_workflow_makes_no_model_call_when_the_plain_bump_passes(fakes: Fakes, ws: tools.Workspace) -> None:
    fake = FakeApi(fixture("plan_3_1_7.json"))
    fix = agent.fix_workflow(client_for(fake), "claude-haiku-5-5", HAIKU, ws, "Jinja2")
    assert (fix.to_version, fix.by) == ("3.1.6", "plain bump")
    assert fake.requests == [], "the workflow's cost is known before it runs: zero calls"
    assert fakes.pins == ["3.1.6"]
    none = agent.fix_workflow(client_for(fake), "claude-haiku-5-5", HAIKU, ws, "requests")
    assert none.to_version is None and fake.requests == [], "no findings: no gate and no model call"


def test_fix_workflow_asks_plan_once_with_the_reasons_when_the_bump_fails_and_never_verifies_a_version_twice(
    fakes: Fakes, ws: tools.Workspace
) -> None:
    fakes.failing = {"3.1.6"}
    fake = FakeApi(fixture("plan_3_1_7.json"))
    fix = agent.fix_workflow(client_for(fake), "claude-haiku-5-5", HAIKU, ws, "jinja2")
    assert (fix.to_version, fix.by) == ("3.1.7", "plan")
    assert len(fake.requests) == 1 and fakes.pins == ["3.1.6", "3.1.7"]
    sent = fake.sent(0)["messages"][0]["content"]
    assert "3.1.6" in sent and "exit code 1" in sent, "plan is told which version failed and why"

    fakes.pins.clear()
    again = FakeApi(fixture("plan_3_1_6.json"))
    fix = agent.fix_workflow(client_for(again), "claude-haiku-5-5", HAIKU, ws, "jinja2")
    assert fix.to_version is None and fakes.pins == ["3.1.6"], "plan repeated 3.1.6: the stored verdict answers"


def test_run_agent_offers_three_tools_refuses_the_rest_and_sends_the_gate_reasons_back(
    fakes: Fakes, ws: tools.Workspace
) -> None:
    fakes.failing = {"3.1.6"}
    fake = FakeApi(
        fixture("asks_run_tests.json"),
        fixture("try_3_1_2.json"),
        fixture("try_3_1_6.json"),
        fixture("claims_fix.json"),
    )
    fix = agent.run_agent(client_for(fake), "claude-haiku-5-5", HAIKU, ws, "jinja2")
    assert [t["name"] for t in fake.sent(0)["tools"]] == ["scan_dependencies", "search_code", "try_version"]
    assert last_results(fake, 1)[0]["is_error"], "run_tests is not a tool of this run"
    assert fakes.pins == ["3.1.6"], "only the one version that could fix the findings reached the container"
    refused = last_results(fake, 2)[0]
    assert refused["is_error"] and "gate did not run" in refused["content"], "3.1.2 is not above the installed 3.1.2"
    failed = last_results(fake, 3)[0]
    assert failed["is_error"] and "exit code 1" in failed["content"], "the gate's reasons reach the model"
    assert fix.to_version is None and "end_turn" in fix.by, "a reply that claims a fix is not a fix"
    assert list(fix.tried) == ["3.1.6"]

    fakes.pins.clear()
    again = FakeApi(
        fixture("try_2_9_0.json"), fixture("try_3_1_4.json"), fixture("try_3_1_6.json"), fixture("claims_fix.json")
    )
    agent.run_agent(client_for(again), "claude-haiku-5-5", HAIKU, ws, "jinja2", tried=fix.tried)
    first = again.sent(0)["messages"][0]["content"]
    assert "3.1.6" in first and "exit code 1" in first, "the first message lists the versions tried and why they failed"
    assert all(
        r["is_error"] and "gate did not run" in r["content"] for r in last_results(again, 1) + last_results(again, 2)
    )
    assert last_results(again, 3)[0]["is_error"] and fakes.pins == [], (
        "3.1.6 was tried before: the stored verdict answers"
    )

    spelled = FakeApi(fixture("try_3_1_6.json"), fixture("try_3_1_6_0.json"), fixture("claims_fix.json"))
    agent.run_agent(client_for(spelled), "claude-haiku-5-5", HAIKU, ws, "jinja2")
    assert fakes.pins == ["3.1.6"], "3.1.6.0 is the version 3.1.6 that failed: the gate does not run again"


def test_run_agent_stops_at_the_step_cap_and_at_the_spend_cap(
    fakes: Fakes, ws: tools.Workspace, capsys: pytest.CaptureFixture[str]
) -> None:
    forever = FakeApi(*[fixture("asks_scan.json")] * 10)
    fix = agent.run_agent(client_for(forever), "claude-haiku-5-5", HAIKU, ws, "jinja2")
    assert fix.to_version is None and fix.by == "step cap"
    assert len(forever.requests) == 4 and fakes.tool_scans == 4, "8 steps: four model calls and four tool runs"

    fakes.pins.clear()
    fakes.failing = {f"3.1.{n}" for n in range(6, 16)}
    capsys.readouterr()
    many = FakeApi(fixture("try_many.json"))
    fix = agent.run_agent(client_for(many), "claude-haiku-5-5", HAIKU, ws, "jinja2")
    assert fix.by == "step cap" and len(many.requests) == 1
    assert fakes.pins == [f"3.1.{n}" for n in range(6, 13)], "one reply asked for 10 versions: 7 fit in the 8 steps"
    assert "step 9" not in capsys.readouterr().err, "the other 3 requests were refused, not run"
    fakes.failing = set()

    costly = FakeApi(*[fixture("asks_scan_costly.json")] * 10)
    fakes.tool_scans = 0
    fix = agent.run_agent(client_for(costly), "claude-haiku-5-5", HAIKU, ws, "jinja2")
    assert fix.by == "spend cap" and len(costly.requests) == 2, (
        "60,000 input tokens cost $0.006 a call, so $0.01 ends it"
    )
    assert fakes.tool_scans == 2


def test_the_tool_choice_fixtures_are_scored_with_run_eval() -> None:
    cases = evals.load_cases(ROOT / "evals" / "tool_choice.jsonl")
    assert len(cases) == 5
    fake = FakeApi(*[fixture(f"choice_{n}.json") for n in range(1, 6)])
    attempt = agent.first_tool_attempt(client_for(fake), "claude-haiku-5-5", HAIKU)
    report = evals.run_eval("tool_choice", cases, attempt, agent.score_tool, 1, 0.80)
    assert report.mean() == 1.0 and report.passed()
    body = fake.sent(0)
    assert body["thinking"] == {"type": "disabled"}, "thinking would spend the max_tokens the tool choice needs"
    assert [t["name"] for t in body["tools"]] == ["scan_dependencies", "search_code", "run_tests"]
    assert "system" not in body, "no system prompt: the score measures the tool descriptions"
    wrong = evals.run_eval("tool_choice", cases, lambda case: "run_tests", agent.score_tool, 1, 0.80)
    assert wrong.mean() == 0.2 and not wrong.passed()
