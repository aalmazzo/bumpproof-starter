import json
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from bumpproof import cli
from bumpproof.scan import Finding, ScanError, fixes_all, merge, parse_osv, parse_pip_audit, run_scanner, scan

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "scan"
OSV = json.loads((FIXTURES / "osv.json").read_text(encoding="utf-8"))
AUDIT = json.loads((FIXTURES / "pip_audit.json").read_text(encoding="utf-8"))


def finding(id: str, aliases: list[str], source: str, package: str = "demo") -> Finding:
    base = {"installed_version": "1.0", "fixed_versions": ["1.1"], "severity": None, "summary": ""}
    return Finding.model_validate({**base, "id": id, "package": package, "sources": [source], "aliases": aliases})


def test_parse_osv_reads_every_record() -> None:
    found = parse_osv(OSV)
    assert len(found) == 10
    ghsa = next(f for f in found if f.id == "GHSA-h5c8-rqwp-cp95")
    assert ghsa.package == "jinja2" and ghsa.installed_version == "3.1.2"
    assert ghsa.fixed_versions == ["3.1.3"]
    assert ghsa.severity == "moderate"
    assert ghsa.sources == ["osv-scanner"]


def test_parse_pip_audit_reads_every_entry() -> None:
    found = parse_pip_audit(AUDIT)
    assert len(found) == 10
    assert {f.id for f in found} == {f"PYSEC-2026-{n}" for n in range(1471, 1476)}
    assert all(f.severity is None and f.sources == ["pip-audit"] for f in found)


def test_merge_joins_ids_through_aliases() -> None:
    merged = merge(parse_osv(OSV) + parse_pip_audit(AUDIT))
    assert [f.id for f in merged][:2] == ["CVE-2024-22195", "CVE-2024-34064"]
    assert merged[0].aliases == ["GHSA-h5c8-rqwp-cp95", "PYSEC-2026-1473"]
    assert merged[0].sources == ["osv-scanner", "pip-audit"]


def test_merge_follows_a_chain_of_aliases() -> None:
    a = finding("GHSA-1", ["CVE-1"], "osv-scanner")
    b = finding("PYSEC-1", ["OTHER-1"], "pip-audit")
    bridge = finding("OTHER-1", ["CVE-1"], "pip-audit")
    merged = merge([a, b, bridge])
    assert len(merged) == 1
    assert merged[0].id == "CVE-1"


def test_merge_keeps_packages_apart() -> None:
    merged = merge([finding("CVE-1", [], "osv-scanner", "one"), finding("CVE-1", [], "pip-audit", "two")])
    assert len(merged) == 2


def test_merge_ignores_input_order() -> None:
    raw = parse_osv(OSV) + parse_pip_audit(AUDIT)
    assert merge(list(reversed(raw))) == merge(raw)


def test_scan_runs_both_scanners_on_requirements(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("jinja2==3.1.2\n", encoding="utf-8")
    commands: list[list[str]] = []

    def fake(command: list[str]) -> dict[str, Any]:
        commands.append(command)
        return OSV if command[0] == "osv-scanner" else AUDIT

    assert len(scan(tmp_path, run=fake)) == 5
    assert [c[0] for c in commands] == ["osv-scanner", "pip-audit"]
    assert all(c[-1] == str(tmp_path / "requirements.txt") for c in commands)


def test_scan_refuses_a_repo_without_requirements(tmp_path: Path) -> None:
    with pytest.raises(ScanError, match="requirements.txt"):
        scan(tmp_path, run=lambda command: {})


def test_run_scanner_accepts_exit_1_with_json() -> None:
    code = "import json, sys; print(json.dumps({'results': []})); sys.exit(1)"
    assert run_scanner([sys.executable, "-c", code]) == {"results": []}


@pytest.mark.parametrize(
    "command",
    [
        ["no-such-scanner-xyz"],
        [sys.executable, "-c", "import sys; sys.exit(127)"],
        [sys.executable, "-c", "print('not json')"],
        [sys.executable, "-c", "import sys; sys.exit(1)"],
    ],
)
def test_run_scanner_raises_scan_error(command: list[str]) -> None:
    with pytest.raises(ScanError):
        run_scanner(command)


def test_parse_pip_audit_refuses_a_skipped_dependency() -> None:
    skipped = {"name": "private-lib", "skip_reason": "Dependency not found on PyPI and could not be audited"}
    with pytest.raises(ScanError, match="private-lib"):
        parse_pip_audit({"dependencies": [*AUDIT["dependencies"], skipped]})


def test_fixed_in_skips_a_record_without_package() -> None:
    record = {"id": "OSV-1", "affected": [{"ranges": [{"events": [{"fixed": "9.9"}]}]}]}
    data = {"results": [{"packages": [{"package": {"name": "demo", "version": "1.0"}, "vulnerabilities": [record]}]}]}
    assert parse_osv(data)[0].fixed_versions == []


def test_scan_turns_an_unexpected_shape_into_scan_error(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("jinja2==3.1.2\n", encoding="utf-8")
    with pytest.raises(ScanError, match="unexpected shape"):
        scan(tmp_path, run=lambda command: {"results": [{}], "dependencies": []})


def test_scan_command_exits_0_with_no_findings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "scan", lambda repo: [])
    result = CliRunner().invoke(cli.app, ["scan", "."])
    assert result.exit_code == 0 and result.output == "0 findings\n"


def test_scan_command_exits_2_when_a_scanner_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(repo: Path) -> list[Finding]:
        raise ScanError("osv-scanner could not run")

    monkeypatch.setattr(cli, "scan", fail)
    result = CliRunner().invoke(cli.app, ["scan", "."])
    assert result.exit_code == 2 and "scan failed: osv-scanner could not run" in result.output


def fixed_by(fixed: list[str]) -> Finding:
    return Finding(
        id="X", package="django", installed_version="5.0.0", fixed_versions=fixed, severity=None, summary="", sources=[]
    )


def test_fixes_all_picks_the_fix_of_the_installed_line_and_never_a_downgrade() -> None:
    django = [fixed_by(["4.2.16", "5.0.9", "5.1.1"]), fixed_by(["4.2.15", "5.0.8"])]
    assert fixes_all("5.0.9", "5.0.0", django)
    assert not fixes_all("4.2.16", "5.0.0", django), "4.2.16 is below the installed 5.0.0"
    assert not fixes_all("5.0.8", "5.0.0", django), "5.0.8 leaves the first finding open"
    assert fixes_all("5.1.1", "5.0.0", django), "a later fix also fixes both"


def test_fixes_all_refuses_the_installed_version_itself_and_a_finding_with_no_fix() -> None:
    assert not fixes_all("5.0.0", "5.0.0", [fixed_by(["5.0.0"])]), "no change fixes nothing"
    assert not fixes_all("5.0.0", "5.0.0", []), "no change is not a fix, even with nothing to fix"
    assert not fixes_all("5.1.1", "5.0.0", [fixed_by(["5.0.0"])]), "a fix at the installed version is not above it"
    assert not fixes_all("5.1.1", "5.0.0", [fixed_by(["5.1.1"]), fixed_by([])]), "a finding with no fix stays open"


def test_fixes_all_compares_versions_as_versions_not_as_text() -> None:
    assert fixes_all("3.1.10", "3.1.2", [fixed_by(["3.1.6"])]), "3.1.10 is above 3.1.6"
    assert not fixes_all("3.1.6", "3.1.2", [fixed_by(["3.1.10"])])
    assert not fixes_all("not-a-version", "3.1.2", [fixed_by(["3.1.6"])])


def test_fixes_all_refuses_a_version_inside_another_release_lines_open_range() -> None:
    django = [fixed_by(["4.2.16", "5.0.9", "5.1.1"])]
    assert not fixes_all("5.1.0", "5.0.0", django), "5.1.1 is the first fixed 5.1 release, so 5.1.0 is still open"
    assert fixes_all("5.0.10", "5.0.0", django), "5.0.9 is the last listed 5.0 fix, and 5.0.10 is above it"
    assert fixes_all("5.0.9", "5.0.0", django)
    assert fixes_all("5.1.1", "5.0.0", django)
    assert not fixes_all("5.1.0", "5.0.0", [fixed_by(["5.0.9", "5.1.1"]), fixed_by(["5.1.0"])])
    assert fixes_all("5.1.1", "5.0.0", [fixed_by(["5.0.9", "5.1.1"]), fixed_by(["5.1.0"])])
