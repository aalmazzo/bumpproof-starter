"""Run a test set through a model feature several times, score every output, and fail below a threshold."""

import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import anthropic
from anthropic.types import Message
from pydantic import BaseModel

from bumpproof.config import Prices, load_config
from bumpproof.llm import create_client
from bumpproof.scan import Finding

CASES = Path("evals/cases.jsonl")
LABELS = Path("evals/labels/explain.jsonl")
RESULT = re.compile(r"<result>\s*(pass|fail|unknown)\s*</result>", re.IGNORECASE)  # the verdict tag of the rubric


class Case(BaseModel):
    """One test case: what the feature gets, and what a correct output must match."""

    id: str
    input: dict[str, Any]
    expected: dict[str, Any]


Attempt = Callable[[Case], Any]
Score = Callable[[Case, Any], float]


class Report(BaseModel):
    """A score from 0 to 1 for each trial of each case, and the threshold the mean must reach."""

    name: str
    scores: dict[str, list[float]]
    threshold: float

    def mean(self) -> float:
        """The average over every trial; with scores of 0 or 1 it is the pass@1 rate."""
        trials = [s for scores in self.scores.values() for s in scores]
        return sum(trials) / len(trials)

    def all_trials(self) -> float:
        """The share of cases whose every trial scored 1, the pass^k rate."""
        return sum(min(scores) == 1.0 for scores in self.scores.values()) / len(self.scores)

    def passed(self) -> bool:
        """True when the mean reaches the threshold."""
        return self.mean() >= self.threshold

    def summary(self) -> str:
        """One line for the CI log, then one line per case that missed in any trial."""
        k = len(next(iter(self.scores.values())))
        verdict = "pass" if self.passed() else "FAIL"
        head = (
            f"{self.name}: {len(self.scores)} cases x {k} trials, mean {self.mean():.3f}, "
            f"all trials {self.all_trials():.3f}, threshold {self.threshold:.2f}: {verdict}"
        )
        missed = [f"  {c}: {' '.join(f'{s:.1f}' for s in v)}" for c, v in self.scores.items() if min(v) < 1.0]
        return "\n".join([head, *missed])


class UncalibratedJudgeError(Exception):
    """The judge's kappa against the person's labels is below the threshold in bumpproof.toml."""


def load_cases(path: Path = CASES) -> list[Case]:
    """One Case per line of a JSONL file."""
    return [Case.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def finding_of(case: Case) -> Finding:
    """The finding a case gives to plan and explain."""
    return Finding.model_validate(case.input["finding"])


def reply_text(message: Message) -> str:
    """The text blocks of a reply, joined."""
    return "".join(block.text for block in message.content if block.type == "text")


def run_eval(name: str, cases: list[Case], attempt: Attempt, score: Score, trials: int, threshold: float) -> Report:
    """Run attempt trials times per case and score each output; the harness knows nothing about the feature."""
    raise NotImplementedError("Lesson 04 builds this")


def plan_attempt(client: anthropic.Anthropic, model: str, prices: Prices) -> Attempt:
    """plan() for one case; a PlanError becomes None, so the harness scores it 0 and moves on."""
    raise NotImplementedError("Lesson 04 builds this")


def score_plan(case: Case, output: Any) -> float:
    """Code grader: 1.0 when the plan names the case's package and VulnBump's target version."""
    raise NotImplementedError("Lesson 04 builds this")


def explain_attempt(client: anthropic.Anthropic, model: str, prices: Prices) -> Attempt:
    """explain() for one case, on its one repository line; the output is the reply's text."""
    raise NotImplementedError("Lesson 04 builds this")


def judge(client: anthropic.Anthropic, model: str, prices: Prices, case: Case, explanation: str) -> str:
    """One judge call with the advisory and lines the explainer saw: pass, fail or unknown."""
    raise NotImplementedError("Lesson 04 builds this")


def cohen_kappa(human: list[str], judged: list[str]) -> float:
    """Agreement beyond chance, (p_o - p_e) / (1 - p_e), as scikit-learn's cohen_kappa_score defines it."""
    raise NotImplementedError("Lesson 04 builds this")


def calibrate(verdict: Callable[[Case, str], str], cases: list[Case], threshold: float, labels: Path = LABELS) -> float:
    """Judge each labelled explanation, print disagreements, and raise UncalibratedJudgeError below the threshold."""
    by_id = {case.id: case for case in cases}
    rows = [json.loads(line) for line in labels.read_text(encoding="utf-8").splitlines() if line.strip()]
    judged = [verdict(by_id[row["case"]], row["explanation"]) for row in rows]
    for row, got in zip(rows, judged, strict=True):
        if got != row["label"]:
            print(f"  {row['case']}: person {row['label']}, judge {got}")
    kappa = cohen_kappa([row["label"] for row in rows], judged)
    print(f"judge: {len(rows)} labels, kappa {kappa:.3f}, threshold {threshold:.2f}")
    if kappa < threshold:
        raise UncalibratedJudgeError(f"kappa {kappa:.3f} is below {threshold:.2f}; fix the rubric or the judge model")
    return kappa


def main(feature: str) -> int:
    """Run the plan or the explain eval with bumpproof.toml's settings; exit 1 below the threshold."""
    client: anthropic.Anthropic = create_client()
    config, cases = load_config(), load_cases()
    trials, models, prices = int(config.evals["trials"]), config.models, config.prices
    if feature == "plan":
        attempt = plan_attempt(client, models["plan"], prices[models["plan"]])
        report = run_eval("plan", cases, attempt, score_plan, trials, config.evals["plan"])
    else:
        judge_model = models["judge"]

        def verdict(case: Case, text: str) -> str:
            return judge(client, judge_model, prices[judge_model], case, text)

        def judged_pass(case: Case, text: str) -> float:
            return float(verdict(case, text) == "pass")

        calibrate(verdict, cases, config.evals["judge_kappa"])
        attempt = explain_attempt(client, models["explain"], prices[models["explain"]])
        report = run_eval("explain", cases, attempt, judged_pass, trials, config.evals["explain"])
    print(report.summary())
    return 0 if report.passed() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
