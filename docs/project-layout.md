# Project layout

bumpproof is a Python 3.12 package in a `src/` layout, managed with uv, with a Typer command line and Pydantic models.

## Run it

```bash
uv sync --locked
uv run bumpproof --version      # bumpproof 0.2.0
uv run bumpproof --help
uv run bumpproof scan tests/fixtures/scan
```

## The folders

```
src/bumpproof/     the package: cli, config, scan, container, and the AI stubs
scripts/doctor.py  checks the tools, the key, the base URL and the prices
tests/unit/        offline tests (fake docker, recorded scanner JSON)
tests/machine/     tests of this computer's tools
tests/fixtures/    recorded scanner output and pytest output
docker/            the runner image
docs/              these pages
bumpproof.toml     model names and prices
```

## How it works

- `pyproject.toml` declares the package, the `bumpproof` script (`bumpproof.cli:app`), the runtime dependencies (`pydantic`, `typer`) and the dev group. It uses the `uv_build` backend, so `uv sync` installs the package in editable form and `uv build` makes a wheel and a source archive.
- `cli.py` has one Typer app. The `--version` option reads the version from the installed package metadata, so `pyproject.toml` is the only place the version is written. `scan` prints one line per finding and returns the exit codes described in [scan.md](scan.md).
- `config.py` reads `bumpproof.toml` into `Config`: the model names for each task and, per model, four prices in dollars per million tokens (input, output, cache write, cache read). A validator refuses any price at or below 0.0, so a forgotten price fails at load time and not as a cost of zero in a report.
- `scripts/doctor.py` prints `ok` or `BAD` per check and exits 1 if any failed. Its key check shows whether `BUMPPROOF_API_KEY` is set and never its value. Its base URL check accepts `https://` with a host, or `http://` to `localhost`, `127.0.0.1` or `::1`. The live call sends one message of at most one output token to `BUMPPROOF_BASE_URL`, or to `https://api.anthropic.com` when it is unset.
- The AI modules (`llm.py`, `cost.py`, `explain.py`, `context.py`) are stubs. Each raises `NotImplementedError("Lesson NN builds this")` from one function, and nothing else imports them yet. A lesson replaces the stub and adds its tests under `tests/unit/`.
- The `machine` marker is registered in `pyproject.toml`. CI deselects it. Run those tests with `uv run pytest -m machine`.

## Change it and test it

To add a command, write a function in `cli.py` with `@app.command("name")`, and test it with Typer's `CliRunner` the way `tests/unit/test_scan_cli.py` does: patch the function the command calls, invoke `cli.app` with arguments, and assert on `exit_code` and `output`.

To add a price field, add it to `Prices` and to every `[prices.<model>]` table in `bumpproof.toml`, then extend `tests/unit/test_config.py`.

```bash
uv run pytest tests/unit/test_config.py tests/unit/test_project.py tests/unit/test_doctor.py -q
```

Code style is enforced by ruff and mypy; the naming and commit rules are in `CONVENTIONS.md`.
