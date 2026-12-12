"""Several models behind one seam: route each task to its model, fall back on overload, stop a run at a budget.

Lesson 10 builds `Gateway`, `LiteLLMClient`, `route`, `run` and `score`. The imports below are the ones that code uses;
the lesson adds `ModelClient` to the `llm` import.
"""

# ruff: noqa: F401

import os
import sys
import tomllib
from pathlib import Path
from typing import Any, cast

import anthropic
from anthropic.types import Message
from pydantic import BaseModel

from bumpproof.agent import CHOICE_CASES, Fix, first_tool_attempt, fix_workflow, run_agent, score_tool
from bumpproof.config import Config, Prices, load_config
from bumpproof.context import build_context
from bumpproof.cost import cost_usd
from bumpproof.evals import CASES, Attempt, Report, Score, load_cases, plan_attempt, run_eval, score_plan
from bumpproof.explain import explain
from bumpproof.index import build_index, load_embedder
from bumpproof.llm import create_client
from bumpproof.scan import normalize, scan
from bumpproof.tools import Workspace

BASE_URL = "https://api.anthropic.com"  # the default base URL of llm.create_client


class Settings(BaseModel):
    """The [gateway] table of bumpproof.toml."""

    client: str = "anthropic"
    budget_usd: float
    fallbacks: dict[str, str] = {}


class BudgetError(Exception):
    """The run has spent its budget, so the gateway sends no more requests."""


class Gateway:
    """Wraps a model client: counts every call of a run; lesson 10 replaces this stub."""

    calls: int
    fell_back: int
    spend_usd: float

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Start a run; lesson 10 replaces this stub."""
        raise NotImplementedError("Lesson 10 builds this")


TEXT_KEYS = {"model", "max_tokens", "system", "messages", "thinking"}


def text_of(content: Any) -> str:
    """A system prompt or message content as plain text: a string, or the text of each block."""
    return content if isinstance(content, str) else "".join(block["text"] for block in content)


def message_of(reply: Any, model: str) -> Message:
    """A LiteLLM chat reply as an Anthropic Message: its text, its stop reason and its token counts."""
    choice = reply.choices[0]
    return Message.model_validate(
        {
            "id": reply.id,
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": [{"type": "text", "text": choice.message.content or ""}],
            "stop_reason": "max_tokens" if choice.finish_reason == "length" else "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": reply.usage.prompt_tokens, "output_tokens": reply.usage.completion_tokens},
        }
    )


class LiteLLMClient:
    """A second client with the same messages.create(**request) call; lesson 10 replaces this stub."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Build the client; lesson 10 replaces this stub."""
        raise NotImplementedError("Lesson 10 builds this")


def load_settings(path: Path = Path("bumpproof.toml")) -> Settings:
    """Read the [gateway] table."""
    return Settings.model_validate(tomllib.loads(path.read_text(encoding="utf-8"))["gateway"])


def build_client(settings: Settings) -> anthropic.Anthropic | LiteLLMClient:
    """The Anthropic client from lesson 01 by default; LiteLLMClient when [gateway] client = "litellm"."""
    if settings.client == "litellm":
        base = os.environ.get("BUMPPROOF_BASE_URL") or BASE_URL
        return LiteLLMClient(api_key=os.environ["BUMPPROOF_API_KEY"], api_base=base)
    return create_client()


def prices_of(config: Config, model: str) -> Prices:
    """The prices of a model from bumpproof.toml; a model without them cannot be counted, so it is refused."""
    if model not in config.prices:
        raise ValueError(f"no prices for {model}; add them to bumpproof.toml from the pricing page")
    return config.prices[model]


EVALS: dict[str, tuple[Any, Score, str, Path]] = {  # task: lesson 04's plan eval, lesson 07's tool-choice eval
    "plan": (plan_attempt, score_plan, "plan", CASES),
    "fix": (first_tool_attempt, score_tool, "tool_choice", CHOICE_CASES),
}


def route(*args: object, **kwargs: object) -> tuple[str, Prices]:
    """The model and prices for a task; lesson 10 replaces this stub."""
    raise NotImplementedError("Lesson 10 builds this")


def run(*args: object, **kwargs: object) -> Fix:
    """One fix run in one budget; lesson 10 replaces this stub."""
    raise NotImplementedError("Lesson 10 builds this")


def score(*args: object, **kwargs: object) -> list[Report]:
    """Score each model a route or its fallback can reach; lesson 10 replaces this stub."""
    raise NotImplementedError("Lesson 10 builds this")


def main(argv: list[str]) -> int:
    """score, or fix REPO PACKAGE; print what the run spent either way."""
    config, settings = load_config(), load_settings()
    scoring = argv[:1] == ["score"]
    fallbacks = {} if scoring else settings.fallbacks  # a score must belong to the model it names
    gateway = Gateway(build_client(settings), config.prices, settings.budget_usd, fallbacks)
    try:
        if scoring:
            for task in ("explain", "plan", "fix"):  # what is scored, printed before any call
                model = config.models[task]
                backup = f", on overload {settings.fallbacks[model]}" if model in settings.fallbacks else ""
                print(f"{task} routes to {model}{backup}")
            reports = score(gateway, config, settings.fallbacks)
            print("\n".join(report.summary() for report in reports))
            return 0 if all(report.passed() for report in reports) else 1
        embed = load_embedder(config.models["embed"])
        ws = Workspace(Path(argv[1]), build_index(Path(argv[1]), embed), embed)
        fix = run(gateway, config, ws, argv[2])
        print(fix.model_dump_json(indent=2))
        return 0 if fix.to_version else 1
    except BudgetError as error:
        print(f"stopped: {error}", file=sys.stderr)
        return 1
    finally:
        spent = f"{gateway.calls} model calls, ${gateway.spend_usd:.4f} of ${settings.budget_usd:.2f}"
        print(f"{spent}, {gateway.fell_back} fallbacks", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
