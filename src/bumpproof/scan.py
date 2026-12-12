"""Run osv-scanner and pip-audit on a repo and merge their findings into one list."""

import json
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ValidationError

OSV = ["osv-scanner", "scan", "source", "--no-resolve", "--format", "json", "-L"]
PIP_AUDIT = ["pip-audit", "--no-deps", "--disable-pip", "--progress-spinner", "off", "--format", "json", "-r"]


class Finding(BaseModel):
    """One vulnerable package version, as one or both scanners report it."""

    id: str
    package: str
    installed_version: str
    fixed_versions: list[str]
    severity: str | None
    summary: str
    sources: list[str]
    aliases: list[str] = []


class ScanError(Exception):
    """A scanner could not run, failed, or did not print JSON."""


def run_scanner(command: list[str]) -> dict[str, Any]:
    """Run a scanner and return its JSON output as a dict.

    Raises:
        ScanError: the scanner is missing, exits with a code other than 0 or 1, or prints no JSON.
    """
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=600)  # noqa: S603  # fixed scanner commands plus one path
    except (FileNotFoundError, subprocess.TimeoutExpired) as error:
        raise ScanError(f"{command[0]} could not run: {error}") from error
    if result.returncode not in (0, 1):
        raise ScanError(f"{command[0]} exited {result.returncode}: {result.stderr.strip()[-300:]}")
    try:
        data: dict[str, Any] = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise ScanError(f"{command[0]} printed no JSON: {result.stderr.strip()[-300:]}") from error
    return data


def normalize(name: str) -> str:
    """Normalize a package name as Python packaging does: lowercase, each run of -, _ and . as one -."""
    return re.sub(r"[-_.]+", "-", name).lower()


def release_line(version: Version) -> tuple[int, int]:
    """The major and minor numbers of a version: the release line a fix belongs to."""
    major, minor = (*version.release, 0, 0)[:2]
    return major, minor


def fixes_all(to_version: str, installed: str, findings: list[Finding]) -> bool:
    """True when pinning to_version fixes every finding: the one version policy that every check calls.

    to_version must be above installed. For each finding, the largest fixed version at or below to_version must be
    above installed (a fix of an older release line fixes nothing here), and no fixed version above to_version may
    be in to_version's own release line: that line has a later fix, so to_version is still inside the open range.
    """
    try:
        target, current = Version(to_version), Version(installed)
        if target <= current:
            return False
        for finding in findings:
            fixes = [Version(fix) for fix in finding.fixed_versions]
            if max((fix for fix in fixes if fix <= target), default=current) <= current:
                return False
            if any(fix > target and release_line(fix) == release_line(target) for fix in fixes):
                return False
        return True
    except InvalidVersion:
        return False


def parse_pip_audit(data: dict[str, Any]) -> list[Finding]:
    """Turn pip-audit's JSON into findings, one per reported vulnerability; refuse a skipped dependency."""
    findings = []
    for dependency in data["dependencies"]:
        if "skip_reason" in dependency:
            raise ScanError(f"pip-audit skipped {dependency['name']}: {dependency['skip_reason']}")
        for vuln in dependency.get("vulns", []):
            findings.append(
                Finding(
                    id=vuln["id"],
                    package=normalize(dependency["name"]),
                    installed_version=dependency["version"],
                    fixed_versions=vuln["fix_versions"],
                    severity=None,
                    summary=vuln.get("description", "").split("\n")[0],
                    sources=["pip-audit"],
                    aliases=vuln.get("aliases", []),
                )
            )
    return findings


def fixed_in(vuln: dict[str, Any], package: str) -> list[str]:
    """Collect the fixed versions that an OSV record gives for one package."""
    return [
        event["fixed"]
        for affected in vuln.get("affected", [])
        if normalize(affected.get("package", {}).get("name", "")) == normalize(package)
        for version_range in affected.get("ranges", [])
        for event in version_range.get("events", [])
        if "fixed" in event
    ]


def parse_osv(data: dict[str, Any]) -> list[Finding]:
    """Turn osv-scanner's JSON into findings, one per advisory record."""
    findings = []
    for result in data.get("results", []):
        for entry in result["packages"]:
            package = entry["package"]
            for vuln in entry["vulnerabilities"]:
                findings.append(
                    Finding(
                        id=vuln["id"],
                        package=normalize(package["name"]),
                        installed_version=package["version"],
                        fixed_versions=fixed_in(vuln, package["name"]),
                        severity=vuln.get("database_specific", {}).get("severity", "").lower() or None,
                        summary=vuln.get("summary", ""),
                        sources=["osv-scanner"],
                        aliases=vuln.get("aliases", []),
                    )
                )
    return findings


def combine(group: list[Finding]) -> Finding:
    """Make one finding from findings that describe the same vulnerability."""
    ids = sorted({i for f in group for i in (f.id, *f.aliases)})
    return Finding(
        id=ids[0],
        package=group[0].package,
        installed_version=group[0].installed_version,
        fixed_versions=sorted({v for f in group for v in f.fixed_versions}),
        severity=next((f.severity for f in group if f.severity), None),
        summary=next((f.summary for f in group if f.summary), ""),
        sources=sorted({s for f in group for s in f.sources}),
        aliases=ids[1:],
    )


def merge(findings: list[Finding]) -> list[Finding]:
    """Merge findings of one package that share any ID or alias, and sort the result."""
    merged: list[Finding] = []
    for finding in sorted(findings, key=lambda f: (f.package, f.id, f.sources)):
        ids = {finding.id, *finding.aliases}
        same = [m for m in merged if m.package == finding.package and ids & {m.id, *m.aliases}]
        merged = [m for m in merged if m not in same]
        merged.append(combine([*same, finding]))
    return sorted(merged, key=lambda f: (f.package, f.id))


def scan(repo: Path, run: Callable[[list[str]], dict[str, Any]] = run_scanner) -> list[Finding]:
    """Scan repo/requirements.txt with both scanners and merge the findings; ScanError on any failure."""
    requirements = repo / "requirements.txt"
    if not requirements.is_file():
        raise ScanError(f"{requirements} not found; bumpproof scans a requirements.txt with exact pins")
    osv, audit = run([*OSV, str(requirements)]), run([*PIP_AUDIT, str(requirements)])
    try:
        return merge(parse_osv(osv) + parse_pip_audit(audit))
    except (KeyError, ValidationError) as error:
        raise ScanError(f"a scanner's JSON has an unexpected shape: {error!r}") from error
