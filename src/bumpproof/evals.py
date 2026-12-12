"""Run a test set through a model feature several times, score every output, and fail below a threshold."""

import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anthropic
from anthropic.types import Message
from pydantic import BaseModel

from bumpproof.config import Prices, load_config
from bumpproof.llm import create_client
from bumpproof.scan import Finding

CASES = Path("evals/cases.jsonl")
ADVISORIES = Path(
    "evals/advisories.json"
)  # real OSV records (api.osv.dev), fetched once; each has its id and modified date
EXPLANATIONS = Path("evals/labels/explain.jsonl")  # explanations to label, without labels
MINE = Path("evals/labels/mine.jsonl")  # your labels, written before you open the key
KEY = Path("evals/labels/explain.key.jsonl")  # the author's labels, read only after yours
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


def findings_of(case: Case) -> list[Finding]:
    """Every finding of the case's package: what plan() gets."""
    return [Finding.model_validate(f) for f in case.input["findings"]]


def finding_of(case: Case) -> Finding:
    """The finding explain gets: the first one, with the text of the real advisory the case names, if any."""
    finding = findings_of(case)[0]
    if case.input["advisory"] is None:
        return finding
    record = json.loads(ADVISORIES.read_text(encoding="utf-8"))[case.input["advisory"]]
    return finding.model_copy(
        update={"id": case.input["advisory"], "summary": f"{record['summary']}\n{record['details']}"}
    )


def reply_text(message: Message) -> str:
    """The text blocks of a reply, joined."""
    return "".join(block.text for block in message.content if block.type == "text")


def copy_attempt(case: Case) -> SimpleNamespace:
    """The no-model baseline: copy the first fixed version of the first finding, as a plan."""
    first = findings_of(case)[0]
    return SimpleNamespace(package=first.package, to_version=first.fixed_versions[0])


def run_eval(name: str, cases: list[Case], attempt: Attempt, score: Score, trials: int, threshold: float) -> Report:
    """Run attempt trials times per case and score each output; the harness knows nothing about the feature."""
    raise NotImplementedError("Lesson 04 builds this")


def plan_attempt(client: anthropic.Anthropic, model: str, prices: Prices) -> Attempt:
    """plan() for one case; a PlanError becomes None, so the harness scores it 0 and moves on."""
    raise NotImplementedError("Lesson 04 builds this")


def score_plan(case: Case, output: Any) -> float:
    """Code grader: 1.0 when the plan names the case's package and the lowest version that fixes every finding."""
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


def raw_agreement(a: list[str], b: list[str]) -> float:
    """The share of items two lists of labels give the same value."""
    return sum(x == y for x, y in zip(a, b, strict=True)) / len(a)


def read_rows(path: Path) -> list[dict[str, str]]:
    """One dict per line of a JSONL file."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def calibrate(
    verdict: Callable[[Case, str], str],
    cases: list[Case],
    threshold: float,
    mine: Path = MINE,
    explanations: Path = EXPLANATIONS,
    key: Path = KEY,
) -> float:
    """Judge each explanation, compare with your labels, print agreement beside kappa, and only then read the key."""
    if not mine.is_file():
        raise FileNotFoundError(f"{mine} not found; label every case in {explanations} as pass or fail, then run again")
    by_id = {case.id: case for case in cases}
    text = {row["case"]: row["explanation"] for row in read_rows(explanations)}
    yours = {row["case"]: row["label"] for row in read_rows(mine)}
    ids = list(text)
    if missing := [i for i in ids if i not in yours]:
        raise ValueError(f"{mine} has no label for {', '.join(missing)}")
    human, judged = [yours[i] for i in ids], [verdict(by_id[i], text[i]) for i in ids]
    for i, want, got in zip(ids, human, judged, strict=True):
        if got != want:
            print(f"  {i}: you {want}, judge {got}")
    kappa = cohen_kappa(human, judged)
    print(
        f"judge: {len(ids)} labels, raw agreement {raw_agreement(human, judged):.3f}, "
        f"kappa {kappa:.3f}, threshold {threshold:.2f}"
    )
    answer = {row["case"]: row["label"] for row in read_rows(key)}
    print(f"you against the key: raw agreement {raw_agreement(human, [answer[i] for i in ids]):.3f}")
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
        baseline = run_eval(
            "plan, no model (copy the first fixed version)", cases, copy_attempt, score_plan, 1, config.evals["plan"]
        )
        print(baseline.summary())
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
