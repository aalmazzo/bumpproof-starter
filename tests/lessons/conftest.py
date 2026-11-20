"""Lesson acceptance tests: skipped in the full suite while a lesson's modules are stubs, red when run by name."""

from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "bumpproof"
STUB = 'raise NotImplementedError("Lesson'


def stubs(modules: list[str]) -> list[str]:
    return [m for m in modules if STUB in (SRC / f"{m}.py").read_text(encoding="utf-8")]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    named = {(config.invocation_params.dir / arg.split("::")[0]).resolve() for arg in config.args}
    for item in items:
        marker = item.get_closest_marker("lesson")
        if marker is None or item.path.resolve() in named:
            continue
        left = stubs(marker.kwargs["builds"])
        if left:
            reason = f"lesson {marker.args[0]:02d} not built yet ({', '.join(left)}); run {item.path.name} by name"
            item.add_marker(pytest.mark.skip(reason=reason))
