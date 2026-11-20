# tests/unit/test_project.py
import os
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from bumpproof.config import load_config

REPO = Path(__file__).resolve().parents[2]
PYPROJECT = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
ZERO_PRICE = """
[models]
explain = "claude-haiku-5-5"

[prices."claude-haiku-5-5"]
input_per_mtok = 0.0
output_per_mtok = 1.0
cache_write_per_mtok = 1.0
cache_read_per_mtok = 1.0
"""


def test_project_metadata() -> None:
    project = PYPROJECT["project"]
    assert project["requires-python"] == ">=3.12", (
        f"expected requires-python '>=3.12', got {project['requires-python']!r}. "
        "Likely cause: uv init ran without --python 3.12."
    )
    assert (REPO / "src" / "bumpproof" / "cli.py").exists(), (
        "expected src/bumpproof/cli.py, got no such file. Likely cause: cli.py written outside src/."
    )


def test_version_flag_prints_pyproject_version() -> None:
    result = subprocess.run(["bumpproof", "--version"], capture_output=True, text=True)  # noqa: S607  # the installed script, found on the venv PATH
    expected = f"bumpproof {PYPROJECT['project']['version']}"
    assert result.returncode == 0, (
        f"expected exit code 0, got {result.returncode} with {result.stderr.strip()!r}. "
        "Likely cause: the callback prints but does not raise typer.Exit, so typer asks for a command."
    )
    assert result.stdout.strip() == expected, (
        f"expected {expected!r}, got {result.stdout.strip()!r}. "
        "Likely cause: a hard-coded version string, or [project.scripts] pointing at the wrong function."
    )


def test_repo_config_loads() -> None:
    config = load_config(REPO / "bumpproof.toml")
    assert config.models.get("explain") == "claude-haiku-5-5", (
        f"expected models.explain = 'claude-haiku-5-5', got {config.models.get('explain')!r}. "
        "Likely cause: bumpproof.toml's [models] table differs from the one in the repo."
    )


def test_zero_price_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "bumpproof.toml"
    path.write_text(ZERO_PRICE, encoding="utf-8")
    try:
        load_config(path)
    except ValueError as error:
        message = str(error)
    else:
        pytest.fail(
            "expected ValueError for input_per_mtok = 0.0, got a Config. "
            "Likely cause: refuse_zero_prices returns without checking each field."
        )
    assert "claude-haiku-5-5" in message and "input_per_mtok" in message, (
        f"expected the error to name the model and the field, got {message!r}. "
        "Likely cause: the ValueError text is generic."
    )


def test_ci_file_runs_the_tests() -> None:
    ci = REPO / ".github" / "workflows" / "ci.yml"
    assert ci.exists(), "expected .github/workflows/ci.yml, got no file. Likely cause: wrong folder name."
    text = ci.read_text(encoding="utf-8")
    for needed in ("uv sync --locked", "uv run pytest", "not machine"):
        assert needed in text, (
            f"expected ci.yml to contain {needed!r}, got a file without it. "
            "Likely cause: a missing step, an action not pinned to a commit SHA, "
            "or the machine tests from lessons 01a and 01b not deselected."
        )


def test_ci_actions_are_pinned_to_commit_shas() -> None:
    text = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    uses = re.findall(r"uses:\s*(\S+)(.*)", text)
    assert uses, "expected at least one 'uses:' line in ci.yml, got none. Likely cause: the steps are missing."
    for action, rest in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", action) and re.match(r"\s*# v\d", rest), (
            f"expected '{action}' as owner/repo@<40 hex> followed by a '# vX' comment, got '{action}{rest}'. "
            "Likely cause: the action is pinned to a tag, which can move."
        )


def test_machine_marker_is_registered() -> None:
    markers = PYPROJECT.get("tool", {}).get("pytest", {}).get("ini_options", {}).get("markers", [])
    assert any(m.startswith("machine") for m in markers), (
        f"expected a 'machine' marker in [tool.pytest.ini_options], got {markers!r}. "
        "Likely cause: the [tool.pytest.ini_options] table is missing or misspelled."
    )


def test_api_key_is_not_committed() -> None:
    key = os.environ.get("BUMPPROOF_API_KEY", "").strip()
    if not key:
        pytest.skip("BUMPPROOF_API_KEY is not set here (as in CI), so there is no value to look for")
    listed = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True)  # noqa: S603, S607  # fixed git command
    paths = [REPO / name for name in listed.stdout.splitlines()]
    leaked = [str(p) for p in paths if p.is_file() and key in p.read_text(encoding="utf-8", errors="ignore")]
    assert not leaked, (
        f"expected no tracked file to contain your API key, got it in {leaked}. "
        "Likely cause: the key was pasted into a file; remove it and replace the key with a new one."
    )
