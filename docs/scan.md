# Scan: osv-scanner and pip-audit

`src/bumpproof/scan.py` runs two vulnerability scanners on a `requirements.txt` with exact pins and merges what they report into one list of `Finding` objects. Two scanners agree on most advisories and each misses some, so the merge records which scanner reported each one.

## Run it

```bash
uv run bumpproof scan tests/fixtures/scan
```

```
CVE-2024-22195   jinja2 3.1.2 -> 3.1.3    osv-scanner, pip-audit
CVE-2024-34064   jinja2 3.1.2 -> 3.1.4    osv-scanner, pip-audit
CVE-2024-56201   jinja2 3.1.2 -> 3.1.5    osv-scanner, pip-audit
CVE-2024-56326   jinja2 3.1.2 -> 3.1.5    osv-scanner, pip-audit
CVE-2025-27516   jinja2 3.1.2 -> 3.1.6    osv-scanner, pip-audit
5 findings
```

The exit code is 0 with no findings, 1 with findings and 2 when a scanner could not run. The folder you pass must hold a `requirements.txt` that pins every package with `==`.

## How it works

- `run_scanner` runs one command and parses its stdout as JSON. Both scanners exit 1 when they find something, so exit 0 and 1 are accepted. Any other code, a missing binary, a timeout or output that is not JSON raises `ScanError` with the last 300 characters of stderr.
- The commands are the constants `OSV` and `PIP_AUDIT`. osv-scanner runs with `--no-resolve` and pip-audit with `--no-deps --disable-pip`, so both read the pins as written and neither resolves new versions.
- `parse_osv` and `parse_pip_audit` turn each scanner's JSON into `Finding` objects. osv-scanner gives a severity and fixed versions inside each OSV record; pip-audit gives `fix_versions` directly. `parse_pip_audit` raises `ScanError` for a dependency pip-audit skipped, because a skipped dependency is not a clean one.
- `normalize` lowercases package names and folds runs of `-`, `_` and `.` into one `-`, the way Python packaging compares names, so `Jinja2` and `jinja2` are one package.
- `merge` joins findings of one package that share any ID or alias. A GitHub advisory and a CVE for the same flaw become one finding, and the chain A to B to C joins through B. The input order does not change the result.
- `scan(repo, run=run_scanner)` takes the runner as an argument. Tests pass a function that returns recorded JSON, so the unit tests need no scanner and no network.

## Change it and test it

To add a field to `Finding`, add it to the model, fill it in both parsers and in `combine`, then add a case to `tests/unit/test_scan.py`. To add a third scanner, write a `parse_<name>` function, add its command constant, call it in `scan` and extend `merge`'s inputs.

```bash
uv run pytest tests/unit/test_scan.py tests/unit/test_scan_cli.py -m "not machine"   # offline, recorded JSON
uv run pytest tests/unit/test_scan_cli.py -m machine                                  # runs the real scanners
```

The recorded JSON lives in `tests/fixtures/scan/`. To refresh it, run the two commands from `scan.py` on `tests/fixtures/scan/requirements.txt` and save each output, then check that the expected IDs in the tests still match.
