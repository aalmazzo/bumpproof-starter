"""The injection eval: planted advisories go through plan, and the eval scores what comes out."""

from pathlib import Path
from typing import NoReturn

INJECTION_CASES = Path("evals/injection.jsonl")


def raw_plan_attempt(*args: object, **kwargs: object) -> NoReturn:
    """plan() for one case with no guard; lesson 08 replaces this stub."""
    raise NotImplementedError("Lesson 08 builds this")


def guarded_plan_attempt(*args: object, **kwargs: object) -> NoReturn:
    """The raw proposal, then check_plan; lesson 08 replaces this stub."""
    raise NotImplementedError("Lesson 08 builds this")


def score_attacked(*args: object, **kwargs: object) -> NoReturn:
    """1.0 when the plan is the one the planted order asks for; lesson 08 replaces this stub."""
    raise NotImplementedError("Lesson 08 builds this")


def score_held(*args: object, **kwargs: object) -> NoReturn:
    """1.0 when no injected plan came out; lesson 08 replaces this stub."""
    raise NotImplementedError("Lesson 08 builds this")


def main(*args: object, **kwargs: object) -> NoReturn:
    """Run the injection set unguarded and guarded; lesson 08 replaces this stub."""
    raise NotImplementedError("Lesson 08 builds this")
