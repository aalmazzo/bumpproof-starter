"""The tools the model may ask for, the allowlist that checks each request, and the loop that runs them."""

import json
import sqlite3
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

from pydantic import BaseModel, ConfigDict, Field

from bumpproof.config import load_config
from bumpproof.container import PYTEST, parse_pytest, run_in_container
from bumpproof.index import Embed, build_index, get_chunks, load_embedder
from bumpproof.llm import create_client
from bumpproof.scan import scan
from bumpproof.search import hybrid, render_sources

TOP = 3  # chunks per search, as many as lesson 05's answer reads
MAX_CALLS = 5  # project choice: a stop for a loop gone wrong; lesson 07 sets the caps a run needs
# Project choice: tool runs in one run, however many a reply asks for. Calls to the model are capped apart.
MAX_TOOL_RUNS = 6
# Project choice: a tool that runs at most once per run (it can take ten minutes, and the code does not change).
ONCE = frozenset({"run_tests"})


@dataclass(frozen=True)
class Workspace:
    """What the tools work on. Your code sets it; no tool input can point a tool somewhere else."""

    repo: Path
    db: sqlite3.Connection
    embed: Embed


class NoInput(BaseModel):
    """This tool takes no input."""

    model_config = ConfigDict(extra="forbid")


class SearchInput(BaseModel):
    """What search_code accepts."""

    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=3, max_length=200, description="Words to look for, such as a package name.")


@dataclass(frozen=True)
class Tool:
    """One entry in the allowlist: what the model reads, the schema its input must pass, and the code that runs."""

    description: str
    schema: type[BaseModel]
    run: Callable[[Workspace, Any], str]


def scan_dependencies(ws: Workspace, _: NoInput) -> str:
    """The starter's scan, cut to the fields the model needs, as JSON."""
    keep = {"id", "package", "installed_version", "fixed_versions", "severity"}
    return json.dumps([finding.model_dump(include=keep) for finding in scan(ws.repo)])


def search_code(ws: Workspace, args: SearchInput) -> str:
    """Lesson 05's hybrid search: the top chunks, each in a labelled <source> tag."""
    return render_sources(get_chunks(ws.db, hybrid(ws.db, ws.embed, args.query)[:TOP]))


def run_tests(ws: Workspace, _: NoInput) -> str:
    """The repository's tests in the container, counted by outcome, as JSON."""
    result = run_in_container(ws.repo, PYTEST)
    counts = Counter(parse_pytest(result.stdout).outcomes.values())
    return json.dumps({"exit_code": result.exit_code, "outcomes": counts})


TOOLS: dict[str, Tool] = {}  # lesson 06 fills the allowlist


def definitions(*args: object, **kwargs: object) -> NoReturn:
    """The tool definitions the request carries; lesson 06 replaces this stub."""
    raise NotImplementedError("Lesson 06 builds this")


def run_tool(*args: object, **kwargs: object) -> NoReturn:
    """Check a tool request against the allowlist and the schema, then run it; lesson 06 replaces this stub."""
    raise NotImplementedError("Lesson 06 builds this")


class ToolLoopError(Exception):
    """The loop ended without an answer."""


def tool_loop(*args: object, **kwargs: object) -> NoReturn:
    """Call the model and run the tools it asks for until it answers; lesson 06 replaces this stub."""
    raise NotImplementedError("Lesson 06 builds this")


if __name__ == "__main__":
    config = load_config()
    model, repo = config.models["explain"], Path(sys.argv[1])
    embed = load_embedder(config.models["embed"])
    ws = Workspace(repo, build_index(repo, embed), embed)
    print(tool_loop(create_client(), model, config.prices[model], sys.argv[2], ws))
