"""Lesson acceptance tests: skipped in the full suite while a lesson's modules are stubs, red when run by name."""

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "bumpproof"
STUB = 'raise NotImplementedError("Lesson'


class FakeApi:
    """Stands in for the network: records each request and answers with the next body in order."""

    def __init__(self, *bodies: str) -> None:
        self.bodies = list(bodies)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        body = self.bodies[len(self.requests)]
        self.requests.append(request)
        return httpx2.Response(200, text=body, headers={"content-type": "application/json"})

    def sent(self, n: int) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[n].content)
        return body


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
