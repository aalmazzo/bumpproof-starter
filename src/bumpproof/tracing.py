"""One trace per run: a span per model call, in OpenTelemetry GenAI attribute names, in a local JSONL file.

Lesson 12 builds `scrub`, `Tracer.create`, `run` and `feedback`. The imports below are the ones that code uses.
"""

# ruff: noqa: F401

import json
import re
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import anthropic
from anthropic.types import Message

from bumpproof.agent import Fix
from bumpproof.config import Config, Prices, load_config
from bumpproof.cost import cost_usd
from bumpproof.gateway import BudgetError, Gateway, build_client, load_settings
from bumpproof.index import SECRET_PATTERNS, build_index, load_embedder
from bumpproof.memory import Memory
from bumpproof.memory import run as run_with_memory
from bumpproof.tools import Workspace

ModelClient = Any  # the bare starter has no llm.ModelClient; lesson 10 adds it, and the solution imports it

TRACE_PATH = Path(".bumpproof/trace.jsonl")  # project choice: beside memory.db, in the folder git ignores
WITHHELD = "withheld"
SAFE = re.compile(r"[\w.:/+-]{1,100}")  # project choice: one short token, so no sentence and no file content fits
FEEDBACK = ("merged", "changed", "rejected")  # merged as proposed, merged after a person edited it, not merged
FIXED_BY = {"plain bump": "plain_bump", "plan": "plan", "agent": "agent"}


def write(path: Path, record: dict[str, Any]) -> None:
    """Append one record as one JSON line."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record) + "\n")


def read(path: Path) -> list[dict[str, Any]]:
    """Every record in the trace file, oldest first; no file means no runs yet."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def scrub(value: object) -> object:
    """A number as it is; a string only when it is one short token with no secret; lesson 12 replaces this stub."""
    raise NotImplementedError("Lesson 12 builds this")


class Tracer:
    """Wraps a model client: one span per call with model, tokens, cost and outcome, and never the text."""

    def __init__(self, client: ModelClient, prices: dict[str, Prices], path: Path = TRACE_PATH) -> None:
        """Start a trace: every span this tracer writes shares one trace_id."""
        self.client, self.prices, self.path = client, prices, path
        self.trace_id = uuid.uuid4().hex
        self.messages = self

    @contextmanager
    def span(self, name: str, attributes: dict[str, object]) -> Iterator[dict[str, object]]:
        """Time the block and write it as one span; an error adds its type as the outcome and is raised again."""
        start = datetime.now(UTC).isoformat()
        try:
            yield attributes
        except Exception as error:
            attributes["bumpproof.outcome"] = type(error).__name__
            raise
        finally:
            scrubbed = {key: scrub(value) for key, value in attributes.items()}
            end = datetime.now(UTC).isoformat()
            record = {"trace_id": self.trace_id, "span_id": uuid.uuid4().hex[:16], "name": name}
            write(self.path, record | {"start": start, "end": end, "attributes": scrubbed})

    def create(self, **request: Any) -> Message:
        """Send one request and write its span, also when it fails; lesson 12 replaces this stub."""
        raise NotImplementedError("Lesson 12 builds this")


def run(
    client: anthropic.Anthropic, tracer: Tracer, config: Config, ws: Workspace, package: str, memory: Memory
) -> Fix:
    """Lesson 11's run inside one trace, closed by a fix span; lesson 12 replaces this stub."""
    raise NotImplementedError("Lesson 12 builds this")


def feedback(path: Path, trace_id: str, outcome: str) -> None:
    """Record what a person did with a run's fix, as a span of the same trace; lesson 12 replaces this stub."""
    raise NotImplementedError("Lesson 12 builds this")


def report(path: Path) -> list[str]:
    """One line per fix run, joined by trace_id to its model calls and its feedback, then the totals."""
    records = read(path)
    lines, spent, said = [], 0.0, {outcome: 0 for outcome in (*FEEDBACK, "none")}
    for run_span in (record for record in records if record["name"] == "fix"):
        same = [record for record in records if record["trace_id"] == run_span["trace_id"]]
        calls = [record["attributes"] for record in same if record["name"].startswith("chat ")]
        answer = [record["attributes"]["bumpproof.feedback"] for record in same if record["name"] == "feedback"]
        cost = sum(call.get("bumpproof.cost_usd", 0.0) for call in calls)
        tokens = sum(
            call.get("gen_ai.usage.input_tokens", 0) + call.get("gen_ai.usage.output_tokens", 0) for call in calls
        )
        last = answer[-1] if answer else "none"
        spent, said[last] = spent + cost, said[last] + 1
        found = run_span["attributes"].get("bumpproof.to_version", run_span["attributes"].get("bumpproof.outcome"))
        package = run_span["attributes"]["bumpproof.package"]
        lines.append(
            f"{run_span['trace_id']} {package} {found}: {len(calls)} calls, {tokens} tokens, ${cost:.4f}, {last}"
        )
    counts = ", ".join(f"{n} {outcome}" for outcome, n in said.items())
    return [*lines, f"{len(lines)} runs, ${spent:.4f}; feedback: {counts}"]


def main(argv: list[str]) -> int:
    """Run fix REPO PACKAGE in one trace, record feedback TRACE_ID OUTCOME, or print the report."""
    if argv[0] == "feedback":
        feedback(TRACE_PATH, argv[1], argv[2])
        return 0
    if argv[0] == "report":
        print("\n".join(report(TRACE_PATH)))
        return 0
    config, settings = load_config(), load_settings()
    tracer = Tracer(build_client(settings), config.prices)
    gateway = Gateway(tracer, config.prices, settings.budget_usd, settings.fallbacks)
    print(f"trace {tracer.trace_id} in {TRACE_PATH}", file=sys.stderr)
    embed = load_embedder(config.models["embed"])
    ws = Workspace(Path(argv[1]), build_index(Path(argv[1]), embed), embed)
    try:
        fix = run(cast(anthropic.Anthropic, gateway), tracer, config, ws, argv[2], Memory())
    except BudgetError as error:
        print(f"stopped: {error}", file=sys.stderr)
        return 1
    print(fix.model_dump_json(indent=2))
    return 0 if fix.to_version else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
