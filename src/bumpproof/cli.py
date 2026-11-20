"""The bumpproof command line."""

from importlib.metadata import version as package_version
from pathlib import Path
from typing import Annotated

import typer

from bumpproof.scan import ScanError, scan

app = typer.Typer(no_args_is_help=True)


def _version_callback(value: bool) -> None:
    if value:
        print(f"bumpproof {package_version('bumpproof')}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False, "--version", callback=_version_callback, is_eager=True, help="Print the version and exit."
    ),
) -> None:
    """Fix a vulnerable Python dependency and prove the fix."""


@app.command("scan")
def scan_command(
    repo: Annotated[Path, typer.Argument(help="The folder that holds requirements.txt.")] = Path("."),
) -> None:
    """List the known vulnerabilities that osv-scanner and pip-audit report, merged."""
    try:
        findings = scan(repo)
    except ScanError as error:
        typer.echo(f"scan failed: {error}", err=True)
        raise typer.Exit(2) from error
    for f in findings:
        fixed = ", ".join(f.fixed_versions) or "no fix"
        print(f"{f.id:<16} {f.package} {f.installed_version} -> {fixed:<8} {', '.join(f.sources)}")
    print(f"{len(findings)} findings")
    raise typer.Exit(1 if findings else 0)
