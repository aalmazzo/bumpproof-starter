import subprocess
from pathlib import Path
from typing import Any

import pytest

from bumpproof import container
from bumpproof.container import (
    IMAGE,
    PYTEST,
    ContainerError,
    docker_command,
    main,
    parse_pytest,
    run_in_container,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "container"
SAMPLE = (FIXTURES / "sample_stdout.txt").read_text(encoding="utf-8")


class FakeDocker:
    """Stands in for subprocess.run: keeps each command and answers with a fixed exit code and output.

    With timeout=True, docker run times out; docker kill then exits kill_code, or times out too when kill_code is None.
    """

    def __init__(
        self, returncode: int = 0, stdout: str = "", stderr: str = "", timeout: bool = False, kill_code: int | None = 0
    ) -> None:
        self.commands: list[list[str]] = []
        self.returncode, self.stdout, self.stderr, self.timeout = returncode, stdout, stderr, timeout
        self.kill_code = kill_code

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        if command[1] == "kill":
            if self.kill_code is None:
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])
            return subprocess.CompletedProcess(command, self.kill_code, "", "Error: No such container")
        if self.timeout:
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return subprocess.CompletedProcess(command, self.returncode, self.stdout, self.stderr)


def test_docker_command_isolates_the_run(tmp_path: Path) -> None:
    command = docker_command(tmp_path, ["pytest"], network=False, name="bumpproof-x")
    assert command == [
        "docker", "run", "--rm", "--name", "bumpproof-x", "--network", "none",
        "--read-only", "--tmpfs", "/tmp",  # noqa: S108  # /tmp inside the container
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", "65534:65534", "--memory", "1g", "--memory-swap", "1g", "--cpus", "2", "--pids-limit", "256",
        "--mount", f"type=bind,source={tmp_path.resolve()},target=/repo,readonly",
        "--workdir", "/repo", IMAGE, "pytest",
    ]  # fmt: skip


def test_network_true_drops_only_the_network_flag(tmp_path: Path) -> None:
    closed = docker_command(tmp_path, ["pip"], network=False, name="n")
    open_ = docker_command(tmp_path, ["pip"], network=True, name="n")
    assert [flag for flag in closed if flag not in open_] == ["--network", "none"]
    assert "--read-only" in open_ and "--user" in open_


def test_a_file_is_not_a_repo(tmp_path: Path) -> None:
    file = tmp_path / "requirements.txt"
    file.write_text("six==1.17.0\n")
    with pytest.raises(ContainerError, match="is not a folder"):
        docker_command(file, ["pytest"], network=False, name="n")


def test_a_comma_in_the_repo_path_is_refused(tmp_path: Path) -> None:
    repo = tmp_path / "six,readonly=false"
    repo.mkdir()
    with pytest.raises(ContainerError, match="has a comma"):
        docker_command(repo, ["pytest"], network=False, name="n")


def test_run_returns_exit_code_and_output(tmp_path: Path) -> None:
    fake = FakeDocker(returncode=1, stdout=SAMPLE, stderr="")
    result = run_in_container(tmp_path, PYTEST, run=fake)
    assert result.exit_code == 1 and result.stdout == SAMPLE
    assert fake.commands[0][-len(PYTEST) :] == PYTEST


def test_each_run_gets_its_own_container_name(tmp_path: Path) -> None:
    fake = FakeDocker()
    run_in_container(tmp_path, PYTEST, run=fake)
    run_in_container(tmp_path, PYTEST, run=fake)
    names = [command[command.index("--name") + 1] for command in fake.commands]
    assert names[0] != names[1] and all(name.startswith("bumpproof-") for name in names)


def test_timeout_kills_the_named_container(tmp_path: Path) -> None:
    fake = FakeDocker(timeout=True)
    result = run_in_container(tmp_path, PYTEST, timeout=5, run=fake)
    name = fake.commands[0][fake.commands[0].index("--name") + 1]
    assert fake.commands[1] == ["docker", "kill", name]
    assert result.exit_code is None and "timed out after 5 s" in result.stderr


def test_a_failed_kill_is_reported(tmp_path: Path) -> None:
    result = run_in_container(tmp_path, PYTEST, timeout=5, run=FakeDocker(timeout=True, kill_code=1))
    assert result.exit_code is None and "not killed: Error: No such container" in result.stderr


def test_a_kill_that_times_out_is_reported(tmp_path: Path) -> None:
    result = run_in_container(tmp_path, PYTEST, timeout=5, run=FakeDocker(timeout=True, kill_code=None))
    assert result.exit_code is None and result.stderr.endswith("not killed: docker kill timed out")


def test_exit_125_means_docker_failed(tmp_path: Path) -> None:
    fake = FakeDocker(returncode=125, stderr="docker: Error response from daemon: pull access denied")
    with pytest.raises(ContainerError, match="pull access denied"):
        run_in_container(tmp_path, PYTEST, run=fake)


def test_missing_docker_is_a_container_error(tmp_path: Path) -> None:
    def no_docker(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("docker")

    with pytest.raises(ContainerError, match="docker is not on PATH"):
        run_in_container(tmp_path, PYTEST, run=no_docker)


def test_parse_pytest_reads_every_outcome() -> None:
    report = parse_pytest(SAMPLE)
    assert report.outcomes == {
        "sample_tests.py::test_pass": "PASSED",
        "sample_tests.py::test_xfail": "XFAIL",
        "sample_tests.py::test_xpass": "XPASS",
        "sample_tests.py::test_error": "ERROR",
        "sample_tests.py::test_fail": "FAILED",
    }
    assert report.skipped == 1


def test_parse_pytest_ignores_what_a_test_prints() -> None:
    assert "sample_tests.py::test_fake" in SAMPLE
    assert "sample_tests.py::test_fake" not in parse_pytest(SAMPLE).outcomes


def test_parse_pytest_keeps_parametrized_ids_whole() -> None:
    stdout = (
        "short test summary info\n"
        "PASSED param_tests.py::test_x[a - b]\n"
        "FAILED param_tests.py::test_x[a - c] - AssertionError: assert 'a - c' != 'a - c'\n"
    )
    assert parse_pytest(stdout).outcomes == {
        "param_tests.py::test_x[a - b]": "PASSED",
        "param_tests.py::test_x[a - c]": "FAILED",
    }


def test_parse_pytest_without_a_summary_is_empty() -> None:
    report = parse_pytest("ERROR: file or directory not found: nothing.py\n")
    assert report.outcomes == {} and report.skipped == 0


def test_main_prints_counts(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeDocker(returncode=1, stdout=SAMPLE)
    monkeypatch.setattr(container, "run_in_container", lambda repo, command: run_in_container(repo, command, run=fake))
    assert main([str(FIXTURES)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert "FAILED   1" in lines and "SKIPPED  1" in lines and lines[-1] == "pytest exit code 1"


def test_main_fails_exit_0_with_no_tests(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeDocker(returncode=0, stdout="")
    monkeypatch.setattr(container, "run_in_container", lambda repo, command: run_in_container(repo, command, run=fake))
    assert main([str(FIXTURES)]) == 1
    assert "lists no tests" in capsys.readouterr().err


def test_main_fails_exit_0_when_every_test_was_skipped(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeDocker(returncode=0, stdout="short test summary info\nSKIPPED [1] t.py:3: could not import 'x'\n")
    monkeypatch.setattr(container, "run_in_container", lambda repo, command: run_in_container(repo, command, run=fake))
    assert main([str(FIXTURES)]) == 1
    assert "only skipped" in capsys.readouterr().err


def test_main_fails_exit_0_when_nothing_passed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeDocker(returncode=0, stdout="short test summary info\nXFAIL t.py::test_a\n")
    monkeypatch.setattr(container, "run_in_container", lambda repo, command: run_in_container(repo, command, run=fake))
    assert main([str(FIXTURES)]) == 1
    assert "no test in its summary passed" in capsys.readouterr().err
