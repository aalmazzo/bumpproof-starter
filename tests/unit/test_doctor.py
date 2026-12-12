import subprocess
import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import doctor  # noqa: E402  # the import needs the sys.path line above


def test_run_check_ok() -> None:
    assert doctor.run_check("py", ["python3", "--version"]).ok


def test_run_check_missing_command() -> None:
    check = doctor.run_check("x", ["no-such-tool-xyz"])
    assert not check.ok


def test_docker_check_runs_the_course_image_without_pulling() -> None:
    command = doctor.COMMANDS["docker"]
    assert doctor.IMAGE in command
    assert command[command.index("--pull") + 1] == "never"


def test_run_check_reports_a_missing_image_with_the_build_command(monkeypatch) -> None:
    stderr = "docker: Error response from daemon: No such image: bumpproof-runner:0.4.0\n\nRun 'docker run --help'"
    fake = subprocess.CompletedProcess([], 125, stdout="", stderr=stderr)
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: fake)
    check = doctor.run_check("docker", doctor.COMMANDS["docker"])
    assert not check.ok
    assert check.detail == f"{doctor.IMAGE} not built: run docker build -t {doctor.IMAGE} docker/"


def test_the_docker_check_says_the_python_version_came_from_the_runner_image(monkeypatch) -> None:
    fake = subprocess.CompletedProcess([], 0, stdout="Python 3.12.13\n", stderr="")
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: fake)
    check = doctor.run_check("docker", doctor.COMMANDS["docker"])
    assert check.ok and check.detail == f"ran python in {doctor.IMAGE}: Python 3.12.13"


def test_run_check_failure_detail_is_the_last_error_line(monkeypatch) -> None:
    fake = subprocess.CompletedProcess(
        [], 1, stdout="", stderr="first\nCannot connect to the Docker daemon\nRun 'docker run --help'"
    )
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: fake)
    assert doctor.run_check("docker", ["docker"]).detail == "Cannot connect to the Docker daemon"


def test_key_check() -> None:
    assert not doctor.key_check({}).ok
    check = doctor.key_check({"BUMPPROOF_API_KEY": "abc123"})
    assert check.ok and "abc123" not in check.detail


def test_prices_check_zero(tmp_path: Path) -> None:
    path = tmp_path / "bumpproof.toml"
    path.write_text('[prices."claude-haiku-5-5"]\ninput_per_mtok = 1.0\noutput_per_mtok = 0.0\n')
    check = doctor.prices_check(path)
    assert not check.ok and "output_per_mtok" in check.detail


def test_base_url_check() -> None:
    assert doctor.base_url_check({}).ok
    assert doctor.base_url_check({"BUMPPROOF_BASE_URL": "https://example.com"}).ok
    assert not doctor.base_url_check({"BUMPPROOF_BASE_URL": "example.com"}).ok
    assert not doctor.base_url_check({"BUMPPROOF_BASE_URL": "ftp://example.com"}).ok
    assert not doctor.base_url_check({"BUMPPROOF_BASE_URL": "http://example.com"}).ok
    assert doctor.base_url_check({"BUMPPROOF_BASE_URL": "http://localhost:8080"}).ok


def test_live_check_survives_a_refused_connection(monkeypatch) -> None:
    def fake(*args, **kwargs):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(doctor.urllib.request, "urlopen", fake)
    check = doctor.live_check({"BUMPPROOF_API_KEY": "made-up"})
    assert not check.ok and "made-up" not in check.detail
