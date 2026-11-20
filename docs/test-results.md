# Test results: reading pytest's report

`parse_pytest` in `src/bumpproof/container.py` turns the text pytest printed inside the container into counts: which test IDs passed, failed, errored, xfailed or xpassed, and how many were skipped. bumpproof decides whether a dependency fix broke anything by comparing these counts before and after the fix.

## Run it

```bash
uv run python - <<'EOF'
from pathlib import Path
from bumpproof.container import parse_pytest

print(parse_pytest(Path("tests/fixtures/container/sample_stdout.txt").read_text()))
EOF
```

```
outcomes={'sample_tests.py::test_pass': 'PASSED', 'sample_tests.py::test_xfail': 'XFAIL', 'sample_tests.py::test_xpass': 'XPASS', 'sample_tests.py::test_error': 'ERROR', 'sample_tests.py::test_fail': 'FAILED'} skipped=1
```

`python -m bumpproof.container REPO` (see [containers.md](containers.md)) runs a repo's tests and prints the counts of this report.

## How it works

The container runs `python -B -m pytest -p no:cacheprovider -q -rA` (the `PYTEST` constant). The `-rA` flag makes pytest end its output with a short test summary that has one line for every test: `PASSED path::test`, `FAILED path::test - message`, and so on. Skips are the exception: pytest groups them as `SKIPPED [3] file:line: reason`, with a count and no test IDs, so the parser adds the count in brackets.

- `parse_pytest` splits the output at the last `short test summary info` header and reads only what follows, so a line a test printed earlier, such as `PASSED sample_tests.py::test_fake`, is ignored. Without a header it returns an empty report.
- The regular expression `OUTCOME` keeps a parametrized ID whole (`test_x[a-b]`) and drops the ` - message` tail.
- The counts come from this report, which is read from the repo's own output after the process ended. They do not come from the exit code and not from the last line of output (`185 passed in 0.58s`). Test code runs inside the same process that prints those, so it can forge them: a test can call `os._exit(0)` to make the exit code 0, or print a line that looks like a summary.
- A pytest exit code of 0 with an empty report is not a pass. `main` checks the code and the report and returns 1 when the code is 0 but no test is listed. The container's own exit code is a second signal, not the proof.
- pytest exit codes: 0 all tests passed, 1 some failed, 5 no tests were collected. The runner uses 126, 127 and 137 for what is outside pytest: the command could not be run, was not found, or was killed (usually out of memory). See [containers.md](containers.md).

## Change it and test it

To read another outcome word, add it to the `OUTCOME` alternation and add a line to `test_parse_pytest_reads_every_outcome` in `tests/unit/test_container.py`. To record new output, run `python -m bumpproof.container` or `run_in_container(repo, PYTEST)` on a repo, save `result.stdout` under `tests/fixtures/container/` and parse it in a test.

```bash
uv run pytest tests/unit/test_container.py -k "parse or main" -m "not machine"
```

The recorded stdout files `six_stdout.txt` and `sample_stdout.txt` are the fixtures; `test_report_matches_the_recorded_six_run` compares the parsed counts with the numbers on pytest's own last line for that run.
