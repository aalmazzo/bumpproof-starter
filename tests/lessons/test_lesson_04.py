"""Lesson 04 acceptance test: a test set, a harness that runs every case several times, two graders and calibration.

It runs offline. The SDK talks to a fake transport that answers each call with the next file from
tests/fixtures/lesson_04/. Those files are hand-made in the shape of the Messages API response (anthropic SDK
2.12.0 types), not recorded. evals/cases.jsonl holds the eight Python cases of VulnBump's package-manager-bump
report plus three whose package has several advisories; evals/advisories.json holds the real OSV records the explain
cases read; evals/labels/explain.jsonl holds eight explanations and explain.key.jsonl the author's labels for them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import FakeApi
from packaging.version import Version

from bumpproof import evals, explain, llm
from bumpproof import plan as plan_module
from bumpproof.config import Prices

pytestmark = pytest.mark.lesson(4, builds=["evals"])

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "lesson_04"
CASES = evals.load_cases(ROOT / "evals" / "cases.jsonl")
EXPLANATIONS = ROOT / "evals" / "labels" / "explain.jsonl"
KEY = ROOT / "evals" / "labels" / "explain.key.jsonl"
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
MULTI_ADVISORY = {"sample-app-jinja2", "sample-app-requests", "qdrant-qdrant-client-per-advisory"}


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def client(fake: FakeApi) -> Any:
    return llm.create_client(http_client=httpx2.Client(transport=httpx2.MockTransport(fake)))


@pytest.fixture(autouse=True)
def endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_API_KEY", "test-key")
    monkeypatch.delenv("BUMPPROOF_BASE_URL", raising=False)


def test_the_test_set_is_the_eight_vulnbump_python_cases_and_three_multi_advisory_cases() -> None:
    assert {case.id for case in CASES} == VULNBUMP_PYTHON | MULTI_ADVISORY, "evals/cases.jsonl must hold 8 + 3 cases"
    for case in CASES:
        findings = evals.findings_of(case)
        assert {f.package for f in findings} == {case.expected["package"]}, f"{case.id}: findings of one package"
        lowest = max(min(Version(v) for v in f.fixed_versions) for f in findings)
        assert Version(case.expected["to_version"]) == lowest, f"{case.id}: target must fix every finding"
        assert case.expected["to_version"] in {v for f in findings for v in f.fixed_versions}
    assert {c.id for c in CASES if len(evals.findings_of(c)) > 1} >= MULTI_ADVISORY, "the multi-advisory cases"


def test_the_explain_cases_read_real_osv_advisories_with_their_ids_and_dates() -> None:
    records = json.loads((ROOT / "evals" / "advisories.json").read_text(encoding="utf-8"))
    for case in CASES:
        if (advisory := case.input["advisory"]) is not None:
            record = records[advisory]
            assert record["source"] == f"https://api.osv.dev/v1/vulns/{advisory}"
            assert record["modified"] and record["fetched"], "each record keeps its OSV modified date"
            assert record["details"] in evals.finding_of(case).summary, f"{case.id}: the explainer must see the text"


def test_the_plan_with_no_model_scores_below_the_gate() -> None:
    """Copying the first fixed version must not pass the plan eval, or a score of 1.0 would prove nothing."""
    report = evals.run_eval("copy", CASES, evals.copy_attempt, evals.score_plan, trials=1, threshold=0.90)
    assert not report.passed(), f"the no-model baseline scored {report.mean():.2f}, at or above the 0.90 gate"
    assert {case_id for case_id, scores in report.scores.items() if scores[0] == 0.0} == MULTI_ADVISORY


def test_the_harness_runs_every_case_trials_times_with_any_scorer() -> None:
    seen: list[str] = []

    def attempt(case: evals.Case) -> str:
        seen.append(case.id)
        return "any output"

    report = evals.run_eval("any", CASES, attempt, lambda case, output: 0.5, trials=3, threshold=0.4)
    assert len(seen) == 33, "run_eval must call attempt once per trial of every case: 11 cases x 3 trials"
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
    assert body["thinking"] == {"type": "disabled"}, "thinking would spend the max_tokens the verdict needs"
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


def test_kappa_matches_its_formula_and_stops_an_uncalibrated_judge(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    human = ["pass"] * 5 + ["fail"] * 3
    judged = ["pass", "pass", "pass", "pass", "fail", "pass", "fail", "fail"]
    p_e = (5 / 8) ** 2 + (3 / 8) ** 2
    assert evals.cohen_kappa(human, judged) == pytest.approx((0.75 - p_e) / (1 - p_e)), (
        "kappa is (p_o - p_e) / (1 - p_e)"
    )
    with pytest.raises(ValueError):
        evals.cohen_kappa(["pass"] * 8, ["pass"] * 8)
    labels = {row["case"]: row["label"] for row in evals.read_rows(KEY)}
    mine = tmp_path / "mine.jsonl"
    mine.write_text("".join(json.dumps({"case": c, "label": label}) + "\n" for c, label in labels.items()))
    kappa = evals.calibrate(lambda case, text: labels[case.id], CASES, 0.60, mine, EXPLANATIONS, KEY)
    assert kappa == pytest.approx(1.0)
    printed = capsys.readouterr().out
    assert "raw agreement 1.000, kappa 1.000" in printed, "calibration prints raw agreement beside kappa"
    with pytest.raises(evals.UncalibratedJudgeError):
        evals.calibrate(lambda case, text: "pass", CASES, 0.60, mine, EXPLANATIONS, KEY)


def test_calibration_needs_your_labels_before_it_reads_the_key(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="label every case"):
        evals.calibrate(lambda case, text: "pass", CASES, 0.60, tmp_path / "none.jsonl", EXPLANATIONS, tmp_path / "key")


def test_code_scores_plan_by_the_normalized_package_name() -> None:
    case = CASES[0]
    want = case.expected
    spelled = plan_module.Plan(
        package=want["package"].upper().replace("-", "_"),
        from_version="1.0.0",
        to_version=want["to_version"],
        reason="x",
        risk="low",
    )
    assert evals.score_plan(case, spelled) == 1.0, "PEP 503: Foo_Bar and foo-bar are one package"
    assert evals.score_plan(case, spelled.model_copy(update={"package": "other"})) == 0.0
