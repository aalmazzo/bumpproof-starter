"""What bumpproof remembers between runs: the versions the verify gate failed, per repository and package.

Lesson 11 builds `Memory.remember`, `Memory.recall` and `run`. The imports below are the ones that code uses.
"""

# ruff: noqa: F401

import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import anthropic

from bumpproof.agent import Fix, TryInput, Verdict, fix_workflow, run_agent
from bumpproof.config import Config, load_config
from bumpproof.gateway import BudgetError, Gateway, build_client, load_settings, route
from bumpproof.index import SECRET_PATTERNS, build_index, load_embedder
from bumpproof.scan import normalize
from bumpproof.tools import Workspace

MEMORY_PATH = Path(".bumpproof/memory.db")  # project choice: beside bumpproof.toml, never inside the repo it fixes
EXPIRE_DAYS = 30  # project choice: no source gives a number; long enough that last week's failure still counts
WITHHELD = "withheld: this reason looked like a secret"
SCHEMA = """CREATE TABLE IF NOT EXISTS failed (
    repo TEXT NOT NULL, package TEXT NOT NULL, version TEXT NOT NULL, reasons TEXT NOT NULL, checked_at TEXT NOT NULL,
    PRIMARY KEY (repo, package, version))"""


def clean(reasons: list[str]) -> list[str]:
    """Each reason, or WITHHELD in place of one that matches lesson 05's secret patterns."""
    return [WITHHELD if any(p.search(reason) for p in SECRET_PATTERNS) else reason for reason in reasons]


class Memory:
    """Failed verdicts in one SQLite file, keyed by repository, package and version."""

    def __init__(self, path: Path = MEMORY_PATH) -> None:
        """Open the file, and create it and its table on the first run."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute(SCHEMA)

    def remember(self, repo: Path, package: str, tried: dict[str, Verdict], now: datetime) -> int:
        """Store each failed verdict, secrets withheld; lesson 11 replaces this stub."""
        raise NotImplementedError("Lesson 11 builds this")

    def recall(self, repo: Path, package: str, now: datetime) -> dict[str, Verdict]:
        """The failures stored for this repo and package that have not expired; lesson 11 replaces this stub."""
        raise NotImplementedError("Lesson 11 builds this")

    def forget(self, repo: Path, package: str) -> int:
        """Delete every failure stored for this repo and package, so the next run checks each version again."""
        with self.db:
            cursor = self.db.execute(
                "DELETE FROM failed WHERE repo = ? AND package = ?", (str(repo.resolve()), normalize(package))
            )
        return cursor.rowcount


def run(client: anthropic.Anthropic, config: Config, ws: Workspace, package: str, memory: Memory, now: datetime) -> Fix:
    """One fix run that starts from memory; lesson 11 replaces this stub."""
    raise NotImplementedError("Lesson 11 builds this")


def main(argv: list[str]) -> int:
    """Run fix REPO PACKAGE with memory, through lesson 10's gateway, or forget REPO PACKAGE to clear what is stored."""
    memory, now = Memory(), datetime.now(UTC)
    if argv[0] == "forget":
        print(f"forgot {memory.forget(Path(argv[1]), argv[2])} stored failures", file=sys.stderr)
        return 0
    config, settings = load_config(), load_settings()
    gateway = Gateway(build_client(settings), config.prices, settings.budget_usd, settings.fallbacks)
    recalled = ", ".join(memory.recall(Path(argv[1]), argv[2], now)) or "none"
    print(f"memory: failed in earlier runs, not verified again: {recalled}", file=sys.stderr)
    embed = load_embedder(config.models["embed"])
    ws = Workspace(Path(argv[1]), build_index(Path(argv[1]), embed), embed)
    try:
        fix = run(cast(anthropic.Anthropic, gateway), config, ws, argv[2], memory, now)
    except BudgetError as error:
        print(f"stopped: {error}", file=sys.stderr)
        return 1
    print(fix.model_dump_json(indent=2))
    return 0 if fix.to_version else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
