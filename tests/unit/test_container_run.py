import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bumpproof.container import PYTEST, parse_pytest, run_in_container

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parent / "fixtures" / "container"
SAMPLE_REPO = FIXTURES / "sample_repo"


def recorded(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def last_line_counts(stdout: str) -> dict[str, int]:
    """Read pytest's last line, such as '185 passed, 15 skipped in 0.58s', into counts by outcome."""
    return {word: int(n) for n, word in re.findall(r"(\d+) (\w+)", stdout.strip().splitlines()[-1])}


def test_the_test_run_has_no_network(tmp_path: Path) -> None:
    commands: list[list[str]] = []

    def keep(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    run_in_container(tmp_path, PYTEST, run=keep)
    assert "--network" in commands[0] and commands[0][commands[0].index("--network") + 1] == "none", (
        f"expected '--network none' in {commands[0]}. Likely cause: network defaults to True, or the flag is missing."
    )


def test_report_matches_the_recorded_six_run() -> None:
    stdout = recorded("six_stdout.txt")
    counts = last_line_counts(stdout)
    report = parse_pytest(stdout)
    assert len(report.outcomes) == counts["passed"] and report.skipped == counts["skipped"], (
        f"expected {counts} from pytest's last line, got {len(report.outcomes)} test IDs and {report.skipped} skipped. "
        "Likely cause: parse_pytest reads before 'short test summary info', or misses the SKIPPED [n] count."
    )


def test_report_ignores_a_line_a_test_printed() -> None:
    report = parse_pytest(recorded("sample_stdout.txt"))
    assert "sample_tests.py::test_fake" not in report.outcomes and len(report.outcomes) == 5, (
        f"expected five test IDs without test_fake, got {sorted(report.outcomes)}. "
        "Likely cause: parse_pytest reads the whole output instead of the part after the last summary header."
    )


@pytest.mark.machine
def test_real_container_is_isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUMPPROOF_CANARY", "leaked")
    probe = "id -u; ls /sys/class/net; echo ${BUMPPROOF_CANARY:-no-canary}; touch /repo/x /usr/x"
    result = run_in_container(HERE, ["sh", "-c", probe])
    denied = re.findall(r"cannot touch '(\S+)': Read-only file system", result.stderr)
    assert result.stdout.split() == ["65534", "lo", "no-canary"] and denied == ["/repo/x", "/usr/x"], (
        "expected uid 65534, only the lo network, no BUMPPROOF_CANARY, and /repo and /usr read-only, got:\n"
        f"{result.stdout}{result.stderr[-500:]}Likely cause: a flag is missing from ISOLATION or docker_command."
    )


@pytest.mark.machine
def test_real_container_runs_the_sample_tests() -> None:
    result = run_in_container(SAMPLE_REPO, [*PYTEST, "sample_tests.py"])
    report = parse_pytest(result.stdout)
    assert result.exit_code == 1 and report.outcomes == parse_pytest(recorded("sample_stdout.txt")).outcomes, (
        f"expected exit code 1 and the recorded outcomes, got {result.exit_code}, {report.outcomes} and:\n"
        f"{result.stderr[-500:]}Likely cause: sample_stdout.txt was recorded from another version of sample_tests.py."
    )


@pytest.mark.machine
def test_real_container_installs_the_requirements_then_runs_the_tests() -> None:
    from bumpproof.agent import INSTALL_AND_TEST

    fix_app = HERE.parent.parent / "evals" / "fix_app"
    result = run_in_container(fix_app, INSTALL_AND_TEST, network=True)
    report = parse_pytest(result.stdout)
    assert result.exit_code == 0 and len(report.outcomes) == 2, (
        f"expected exit code 0 and 2 passed tests in evals/fix_app, got {result.exit_code}, {report.outcomes} and:\n"
        f"{result.stderr[-500:]}Likely cause: pip writes outside /tmp, the only writable place in the container."
    )
