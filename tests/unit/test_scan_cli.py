import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from bumpproof import cli
from bumpproof.scan import scan

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "scan"
KNOWN = "CVE-2024-22195"


def replay(command: list[str]) -> dict[str, Any]:
    name = "osv.json" if command[0] == "osv-scanner" else "pip_audit.json"
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


def test_one_finding_per_vulnerability() -> None:
    findings = scan(FIXTURES, run=replay)
    ids = [i for f in findings for i in (f.id, *f.aliases)]
    assert len(ids) == len(set(ids)), f"expected each ID once, got {ids}. Likely cause: merge ignores the aliases."
    known = [f.sources for f in findings if KNOWN in {f.id, *f.aliases}]
    assert known == [["osv-scanner", "pip-audit"]], (
        f"expected one {KNOWN} finding from both scanners, got the sources {known}. "
        "Likely cause: parse_osv returns no findings, or merge keeps one finding's sources."
    )


def test_scan_command_prints_one_line_per_finding(monkeypatch: pytest.MonkeyPatch) -> None:
    count = len({v["id"] for d in replay(["pip-audit"])["dependencies"] for v in d.get("vulns", [])})
    monkeypatch.setattr(cli, "scan", lambda repo: scan(repo, run=replay))
    result = CliRunner().invoke(cli.app, ["scan", str(FIXTURES)])
    lines = result.output.strip().splitlines()
    assert result.exit_code == 1 and len(lines) == count + 1 and lines[-1] == f"{count} findings", (
        f"expected {count} finding lines, '{count} findings' and exit code 1, got exit code {result.exit_code} and:\n"
        f"{result.output}Likely cause: a missing line or count, or no typer.Exit(1) at the end of the command."
    )


@pytest.mark.machine
def test_real_scanners_find_the_known_vulnerability() -> None:
    ids = [i for f in scan(FIXTURES) for i in (f.id, *f.aliases)]
    assert KNOWN in ids, (
        f"expected {KNOWN} for jinja2 3.1.2, got {ids}. "
        "Likely cause: requirements.txt in the fixtures folder no longer pins jinja2==3.1.2."
    )
