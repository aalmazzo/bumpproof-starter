"""Guardrails that hold when the model follows text it should have read as data: lesson 08 builds this."""

from typing import NoReturn


def untrusted(*args: object, **kwargs: object) -> NoReturn:
    """Wrap one tool result as JSON data; lesson 08 replaces this stub."""
    raise NotImplementedError("Lesson 08 builds this")


def check_plan(*args: object, **kwargs: object) -> NoReturn:
    """List what is wrong with a plan; lesson 08 replaces this stub."""
    raise NotImplementedError("Lesson 08 builds this")
