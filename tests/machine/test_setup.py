# tests/machine/test_setup.py
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from bumpproof.container import IMAGE

pytestmark = pytest.mark.machine
REPO = Path(__file__).resolve().parents[2]
SENTINEL = "sentinel-value-not-a-real-key"


def run(*command: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, timeout=600, env=env)  # noqa: S603  # the tests pass fixed commands


def doctor(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return run(sys.executable, str(REPO / "scripts" / "doctor.py"), env=env)


@pytest.mark.parametrize("tool", ["git", "uv", "docker", "osv-scanner", "pip-audit"])
def test_tool_is_on_path(tool: str) -> None:
    assert shutil.which(tool), (
        f"expected `{tool}` on PATH, got nothing. Likely cause: not installed, "
        "or installed in a folder that is not on PATH; open a new terminal and retry."
    )


def test_uv_is_recent_enough() -> None:
    out = run("uv", "--version").stdout.strip()
    match = re.match(r"uv (\d+)\.(\d+)\.(\d+)", out)
    assert match, f"expected 'uv X.Y.Z', got {out!r}. Likely cause: `uv` on PATH is another program."
    found = tuple(int(part) for part in match.groups())
    assert found >= (0, 12, 0), f"expected uv 0.12.0 or later, got {out!r}. Likely cause: an old install; update uv."


def test_python_312_is_installed() -> None:
    result = run("uv", "python", "find", "3.12")
    assert result.returncode == 0, (
        f"expected `uv python find 3.12` to print a path, got: {result.stderr.strip()!r}. "
        "Likely cause: Python 3.12 not installed; run `uv python install 3.12`."
    )


def test_docker_runs_a_container() -> None:
    result = run("docker", "run", "--rm", "--pull", "never", IMAGE, "python", "--version")
    assert result.stdout.startswith("Python 3.12"), (
        f"expected 'Python 3.12.PATCH' from inside a container, got stdout={result.stdout!r} "
        f"stderr={result.stderr.strip()!r}. Likely cause: Docker is not running, "
        f"or the image is not built: run `docker build -t {IMAGE} docker/`."
    )


def test_scanners_print_versions() -> None:
    osv = run("osv-scanner", "--version")
    assert "osv-scanner version:" in osv.stdout + osv.stderr, (
        f"expected 'osv-scanner version: VERSION', got {osv.stdout + osv.stderr!r}. "
        "Likely cause: another program named osv-scanner is earlier on PATH."
    )
    audit = run("pip-audit", "--version").stdout
    assert audit.startswith("pip-audit "), (
        f"expected 'pip-audit VERSION', got {audit!r}. Likely cause: pip-audit not installed with `uv tool install`."
    )


def test_api_key_is_set() -> None:
    if os.environ.get("BUMPPROOF_API_KEY") is None:
        pytest.skip("BUMPPROOF_API_KEY is not set; only the steps that call a model live need it")
    assert os.environ.get("BUMPPROOF_API_KEY", "").strip(), (
        "expected BUMPPROOF_API_KEY to be set, got an empty value. "
        "Likely cause: the export is in your shell profile but this terminal opened before it."
    )


def test_prices_are_filled() -> None:
    data = tomllib.loads((REPO / "bumpproof.toml").read_text(encoding="utf-8"))
    prices = data.get("prices", {}).get("claude-haiku-5-5", {})
    for field in ("input_per_mtok", "output_per_mtok"):
        value = prices.get(field, 0.0)
        assert value > 0.0, (
            f"expected {field} above 0.0, got {value}. "
            'Likely cause: the prices were not copied, or the model name in the [prices."..."] heading is misspelled.'
        )


def test_doctor_passes() -> None:
    if not os.environ.get("BUMPPROOF_API_KEY", "").strip():
        pytest.skip("BUMPPROOF_API_KEY is not set, so the doctor's key and live-call lines cannot pass")
    result = doctor(dict(os.environ))
    assert result.returncode == 0, (
        f"expected doctor.py to exit 0, got {result.returncode}:\n{result.stdout}{result.stderr}"
        "Likely cause: a line marked BAD in that output, or an exception in one of your check functions."
    )


def test_doctor_hides_the_key() -> None:
    result = doctor({**os.environ, "BUMPPROOF_API_KEY": SENTINEL})
    assert SENTINEL not in result.stdout + result.stderr, (
        "expected the key's value never to be printed, got it in doctor.py's output. "
        "Likely cause: key_check or live_check puts the value, or the request headers, in its detail."
    )


def test_doctor_refuses_a_bad_base_url() -> None:
    result = doctor({**os.environ, "BUMPPROOF_BASE_URL": "api.example.com"})
    bad = [line for line in result.stdout.splitlines() if line.startswith("BAD") and "BUMPPROOF_BASE_URL" in line]
    assert result.returncode == 1 and bad, (
        f"expected exit 1 and a BAD BUMPPROOF_BASE_URL line for a URL with no scheme, got "
        f"{result.returncode}:\n{result.stdout}Likely cause: base_url_check accepts any non-empty text."
    )
