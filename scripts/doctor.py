# scripts/doctor.py
"""Check that every tool the course needs is installed. Never prints a secret."""

import json
import os
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from bumpproof.container import IMAGE

REPO = Path(__file__).resolve().parents[1]
COMMANDS = {
    "uv": ["uv", "--version"],
    "python 3.12": ["uv", "python", "find", "3.12"],
    "docker": ["docker", "run", "--rm", "--pull", "never", IMAGE, "python", "--version"],
    "osv-scanner": ["osv-scanner", "--version"],
    "pip-audit": ["pip-audit", "--version"],
}
MODEL = "claude-haiku-5-5"
DEFAULT_BASE_URL = "https://api.anthropic.com"


@dataclass
class Check:
    """One line of the report."""

    name: str
    ok: bool
    detail: str


def run_check(name: str, command: list[str]) -> Check:
    """Run a tool's version command and report whether it succeeded."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=600)  # noqa: S603  # command is a fixed list from COMMANDS
    except FileNotFoundError:
        return Check(name, False, f"{command[0]} not found on PATH")
    except subprocess.TimeoutExpired:
        return Check(name, False, "timed out after 600 s")
    if result.returncode == 0:
        lines = result.stdout.strip().splitlines()
        detail = lines[0] if lines else "(no output)"
        return Check(name, True, f"ran python in {IMAGE}: {detail}" if command[0] == "docker" else detail)
    if "No such image" in result.stderr:
        return Check(name, False, f"{IMAGE} not built: run docker build -t {IMAGE} docker/")
    lines = [line for line in result.stderr.strip().splitlines() if not line.startswith("Run 'docker")]
    return Check(name, False, lines[-1] if lines else "(no output)")


def key_check(env: dict[str, str]) -> Check:
    """Report whether the API key is set, without showing it."""
    if env.get("BUMPPROOF_API_KEY", "").strip():
        return Check("BUMPPROOF_API_KEY", True, "set (value not shown)")
    return Check("BUMPPROOF_API_KEY", False, "not set")


def base_url_check(env: dict[str, str]) -> Check:
    """Report whether the base URL is empty, https with a host, or http to this machine."""
    url = env.get("BUMPPROOF_BASE_URL", "").strip()
    if not url:
        return Check("BUMPPROOF_BASE_URL", True, "not set; using Anthropic's API")
    parts = urllib.parse.urlparse(url)
    local = parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}
    if (parts.scheme == "https" and parts.netloc) or local:
        return Check("BUMPPROOF_BASE_URL", True, f"{parts.scheme}://{parts.netloc}")
    return Check("BUMPPROOF_BASE_URL", False, "not an https URL with a host, or an http URL to this machine")


def ping_request(env: dict[str, str]) -> urllib.request.Request:
    """Build the smallest messages call, to the base URL the environment names."""
    base = env.get("BUMPPROOF_BASE_URL", "").strip() or DEFAULT_BASE_URL
    body = {"model": MODEL, "max_tokens": 1, "messages": [{"role": "user", "content": "Reply with OK."}]}
    headers = {
        "authorization": "Bearer " + env["BUMPPROOF_API_KEY"].strip(),
        "anthropic-version": "2026-10-21",
        "content-type": "application/json",
    }
    return urllib.request.Request(base.rstrip("/") + "/v1/messages", json.dumps(body).encode(), headers, method="POST")  # noqa: S310  # scheme checked by base_url_check


def live_check(env: dict[str, str]) -> Check:
    """Send the ping and report the HTTP status and the time it took."""
    start = time.monotonic()
    try:
        with urllib.request.urlopen(ping_request(env), timeout=30) as response:  # noqa: S310  # scheme checked by base_url_check
            status = response.status
    except urllib.error.HTTPError as error:
        return Check("live call", False, f"HTTP {error.code} after {time.monotonic() - start:.1f} s")
    except (urllib.error.URLError, TimeoutError) as error:
        return Check("live call", False, f"{getattr(error, 'reason', error)} after {time.monotonic() - start:.1f} s")
    return Check("live call", status == 200, f"HTTP {status} in {time.monotonic() - start:.1f} s")


def prices_check(path: Path) -> Check:
    """Report whether every price of the model in the config file is filled in."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Check("prices", False, f"{path.name} not found")
    prices = data.get("prices", {}).get(MODEL, {})
    if not prices:
        return Check("prices", False, f'no [prices."{MODEL}"] section')
    zero = [field for field, value in prices.items() if not value > 0.0]
    if zero:
        return Check("prices", False, f"{MODEL} still 0.0: {', '.join(zero)}")
    return Check("prices", True, f"{MODEL} prices filled")


def main() -> int:
    """Print one line per check; return 0 when all passed, else 1."""
    env = dict(os.environ)
    checks = [run_check(name, command) for name, command in COMMANDS.items()]
    endpoint = [key_check(env), base_url_check(env)]
    if all(check.ok for check in endpoint):
        endpoint.append(live_check(env))
    else:
        endpoint.append(Check("live call", False, "skipped until the key and base URL checks pass"))
    checks += endpoint + [prices_check(REPO / "bumpproof.toml")]
    for check in checks:
        print(f"{'ok ' if check.ok else 'BAD'}  {check.name:<18} {check.detail}")
    return 0 if all(check.ok for check in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
