"""Lesson 04 acceptance test: a test set, a harness that runs every case several times, two graders and calibration.

It runs offline. The SDK talks to a fake transport that answers each call with the next file from
tests/fixtures/lesson_04/. Those files are hand-made in the shape of the Messages API response (anthropic SDK
2.12.0 types), not recorded. evals/cases.jsonl holds the eight Python cases of VulnBump's package-manager-bump
report; evals/labels/explain.jsonl holds eight explanations a person labelled pass or fail.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import FakeApi

from bumpproof import evals, explain, llm
from bumpproof.config import Prices

pytestmark = pytest.mark.lesson(4, builds=["evals"])

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lesson_04"
CASES = evals.load_cases(ROOT / "evals" / "cases.jsonl")
LABELS = ROOT / "evals" / "labels" / "explain.jsonl"
HAIKU = Prices(input_per_mtok=0.10, output_per_mtok=0.50, cache_write_per_mtok=0.125, cache_read_per_mtok=0.01)
VULNBUMP_PYTHON = {
    "hisatri-lrcapi",
    "airbnb-knowledge-repo",
    "encode-django-rest-framework",
    "ddedalus-poetry-auto-export",
    "ewjoachim-poetry-to-pre-commit",
    "predict-idlab-plotly-resampler",
    "qdrant-qdrant-client",
    "wemake-services-wemake-python-styleguide",
}


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def client(fake: FakeApi) -> Any:
    return llm.create_client(http_client=httpx2.Client(transport=httpx2.MockTransport(fake)))


@pytest.fixture(autouse=True)
def endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_API_KEY", "test-key")
    monkeypatch.delenv("BUMPPROOF_BASE_URL", raising=False)


def test_the_test_set_is_the_eight_vulnbump_python_cases() -> None:
    assert {case.id for case in CASES} == VULNBUMP_PYTHON, "evals/cases.jsonl must hold the eight VulnBump Python cases"
    for case in CASES:
        finding = evals.finding_of(case)
        assert case.expected["package"] == finding.package, f"{case.id}: expected package is not the finding's"
        assert case.expected["to_version"] in finding.fixed_versions, f"{case.id}: target is not a fixed version"


def test_the_harness_runs_every_case_trials_times_with_any_scorer() -> None:
    seen: list[str] = []

    def attempt(case: evals.Case) -> str:
        seen.append(case.id)
        return "any output"

    report = evals.run_eval("any", CASES, attempt, lambda case, output: 0.5, trials=3, threshold=0.4)
    assert len(seen) == 24, "run_eval must call attempt once per trial of every case: 8 cases x 3 trials"
    assert all(scores == [0.5, 0.5, 0.5] for scores in report.scores.values()), "run_eval must keep the scorer's value"
    assert report.mean() == 0.5
    assert report.passed(), "a mean of 0.5 reaches a threshold of 0.4"


def test_a_report_below_the_threshold_fails_and_names_the_case() -> None:
    report = evals.Report(name="plan", scores={"a": [1.0, 1.0], "b": [1.0, 0.0]}, threshold=0.90)
    assert not report.passed()
    assert report.all_trials() == 0.5, "one of two cases scored 1 in every trial"
    lines = report.summary().splitlines()
    assert lines[0].endswith("FAIL"), "the first summary line must end in FAIL below the threshold"
    assert lines[1:] == ["  b: 1.0 0.0"], "only the case that missed in a trial gets its own line"


def test_code_scores_plan_one_for_the_target_and_zero_otherwise() -> None:
    fake = FakeApi(fixture("plan_right.json"), fixture("plan_wrong.json"), fixture("plan_right.json"))
    attempt = evals.plan_attempt(client(fake), "claude-haiku-5-5", HAIKU)
    report = evals.run_eval("plan", CASES[:1], attempt, evals.score_plan, trials=3, threshold=0.90)
    assert report.scores == {"hisatri-lrcapi": [1.0, 0.0, 1.0]}, "2.33.0 scores 1, 2.32.0 scores 0"


def test_a_plan_error_scores_zero_and_the_run_goes_on() -> None:
    fake = FakeApi(fixture("plan_invalid.json"), fixture("plan_invalid.json"), fixture("plan_right.json"))
    attempt = evals.plan_attempt(client(fake), "claude-haiku-5-5", HAIKU)
    first = CASES[0]
    report = evals.run_eval(
        "plan", [first, first.model_copy(update={"id": "again"})], attempt, evals.score_plan, 1, 0.9
    )
    assert report.scores == {"hisatri-lrcapi": [0.0], "again": [1.0]}, "a PlanError must score 0, not stop the run"


def test_the_judge_sees_the_rubric_the_advisory_the_lines_and_the_explanation() -> None:
    fake = FakeApi(fixture("judge_pass.json"))
    case = CASES[0]
    verdict = evals.judge(client(fake), "claude-haiku-5-5", HAIKU, case, "EXPLANATION-UNDER-TEST")
    assert verdict == "pass"
    body = fake.sent(0)
    assert body["system"] == evals.RUBRIC, "the rubric goes in the system prompt"
    text = body["messages"][0]["content"]
    assert explain.render_advisory(evals.finding_of(case)) in text, "the judge must see the advisory the explainer saw"
    assert "requirements.txt: requests 2.31.0" in text, "the judge must see the repository line the explainer saw"
    assert "<explanation>\nEXPLANATION-UNDER-TEST\n</explanation>" in text


def test_explain_attempt_returns_the_reply_text_for_the_cases_one_repository_line() -> None:
    fake = FakeApi(fixture("explain_reply.json"))
    attempt = evals.explain_attempt(client(fake), "claude-haiku-5-5", HAIKU)
    output = attempt(CASES[0])
    reply = json.loads(fixture("explain_reply.json"))["content"][0]["text"]
    assert output == reply, "the attempt's output must be the reply's text"
    assert "requirements.txt: requests 2.31.0" in json.dumps(fake.sent(0)), "explain must get the repository line"


def test_a_reply_with_no_result_tag_is_unknown() -> None:
    fake = FakeApi(fixture("judge_no_tag.json"))
    assert evals.judge(client(fake), "claude-haiku-5-5", HAIKU, CASES[0], "text") == "unknown"


def test_kappa_matches_its_formula_and_stops_an_uncalibrated_judge() -> None:
    human = ["pass"] * 5 + ["fail"] * 3
    judged = ["pass", "pass", "pass", "pass", "fail", "pass", "fail", "fail"]
    p_e = (5 / 8) ** 2 + (3 / 8) ** 2
    assert evals.cohen_kappa(human, judged) == pytest.approx((0.75 - p_e) / (1 - p_e)), (
        "kappa is (p_o - p_e) / (1 - p_e)"
    )
    with pytest.raises(ValueError):
        evals.cohen_kappa(["pass"] * 8, ["pass"] * 8)
    labels = {row["case"]: row["label"] for row in map(json.loads, LABELS.read_text(encoding="utf-8").splitlines())}
    assert evals.calibrate(lambda case, text: labels[case.id], CASES, 0.60, LABELS) == pytest.approx(1.0)
    with pytest.raises(evals.UncalibratedJudgeError):
        evals.calibrate(lambda case, text: "pass", CASES, 0.60, LABELS)
