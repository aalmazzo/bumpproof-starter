"""Run a command in a fresh bumpproof-runner container and capture what it prints."""

import re
import subprocess
import sys
import uuid
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

IMAGE = "bumpproof-runner:0.4.0"
LIMITS = ["--user", "65534:65534", "--memory", "1g", "--memory-swap", "1g", "--cpus", "2", "--pids-limit", "256"]
NO_PRIVILEGES = ["--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
ISOLATION = ["--read-only", "--tmpfs", "/tmp", *NO_PRIVILEGES, *LIMITS]  # noqa: S108  # the container's own /tmp
PYTEST = ["python", "-B", "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rA"]
OUTCOME = re.compile(r"^(PASSED|FAILED|ERROR|XFAIL|XPASS) ([^\[]+?(?:\[[^\]]*\])?)(?: - .*)?$")
SKIPPED = re.compile(r"^SKIPPED \[(\d+)\] ")
Runner = Callable[..., subprocess.CompletedProcess[str]]


class RunResult(BaseModel):
    """How a command in the container ended: its exit code (None after a timeout) and what it printed."""

    exit_code: int | None
    stdout: str
    stderr: str


class PytestReport(BaseModel):
    """The outcome of each test by test ID, and how many tests were skipped (pytest lists skips without IDs)."""

    outcomes: dict[str, str]
    skipped: int


class ContainerError(Exception):
    """Docker could not start the container, so the command never ran."""


def docker_command(repo: Path, command: list[str], network: bool, name: str) -> list[str]:
    """Build the docker run command that runs command in a fresh container with repo mounted read-only at /repo.

    Raises:
        ContainerError: repo is not a folder, or its path has a comma.
    """
    if not repo.is_dir():
        raise ContainerError(f"{repo} is not a folder")
    if "," in str(repo.resolve()):
        raise ContainerError(f"{repo.resolve()} has a comma, which --mount would read as the start of another option")
    network_flags = [] if network else ["--network", "none"]
    mount = f"type=bind,source={repo.resolve()},target=/repo,readonly"
    start = ["docker", "run", "--rm", "--name", name, *network_flags, *ISOLATION]
    return [*start, "--mount", mount, "--workdir", "/repo", IMAGE, *command]


def run_in_container(
    repo: Path, command: list[str], network: bool = False, timeout: float = 600, run: Runner = subprocess.run
) -> RunResult:
    """Run command in a fresh container and capture its exit code and output; kill the container at the timeout.

    Raises:
        ContainerError: repo is not a folder or has a comma, docker is not on PATH, or docker exits 125.
    """
    name = f"bumpproof-{uuid.uuid4().hex[:12]}"
    try:
        result = run(docker_command(repo, command, network, name), capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as error:
        raise ContainerError("docker is not on PATH") from error
    except subprocess.TimeoutExpired:
        try:
            kill = run(["docker", "kill", name], capture_output=True, text=True, timeout=60)
            killed = "killed" if kill.returncode == 0 else f"not killed: {kill.stderr.strip()[-300:]}"
        except subprocess.TimeoutExpired:
            killed = "not killed: docker kill timed out"
        return RunResult(exit_code=None, stdout="", stderr=f"timed out after {timeout} s; container {name} {killed}")
    if result.returncode == 125:
        raise ContainerError(f"docker could not start the container: {result.stderr.strip()[-300:]}")
    return RunResult(exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr)


def parse_pytest(stdout: str) -> PytestReport:
    """Read the short test summary that `pytest -rA` prints last; output before it is ignored."""
    _, header, summary = stdout.rpartition("short test summary info")
    outcomes: dict[str, str] = {}
    skipped = 0
    for line in summary.splitlines() if header else []:
        if match := OUTCOME.match(line):
            outcomes[match.group(2)] = match.group(1)
        elif match := SKIPPED.match(line):
            skipped += int(match.group(1))
    return PytestReport(outcomes=outcomes, skipped=skipped)


def main(argv: list[str]) -> int:
    """Run the pytest tests of the folder argv[0] in a container and print how many tests had each outcome."""
    if len(argv) != 1:
        print("usage: python -m bumpproof.container REPO_FOLDER", file=sys.stderr)
        return 2
    try:
        result = run_in_container(Path(argv[0]), PYTEST)
    except ContainerError as error:
        print(f"container failed: {error}", file=sys.stderr)
        return 2
    report = parse_pytest(result.stdout)
    for outcome, count in sorted(Counter(report.outcomes.values()).items()):
        print(f"{outcome:<8} {count}")
    print(f"SKIPPED  {report.skipped}")
    print(f"pytest exit code {result.exit_code}" if result.exit_code is not None else result.stderr)
    if result.exit_code == 0 and not report.outcomes:
        what = "lists no tests" if not report.skipped else "lists only skipped tests"
        print(f"pytest exited 0 but its summary {what}, so nothing shows that a test passed", file=sys.stderr)
        return 1
    if result.exit_code == 0 and "PASSED" not in report.outcomes.values():
        print("pytest exited 0 but no test in its summary passed, so nothing shows that the code ran", file=sys.stderr)
        return 1
    return 0 if result.exit_code == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
