# CI and pins

CI (`.github/workflows/ci.yml`) and the pre-commit hooks run the same gates: ruff format, ruff check, mypy in strict mode and the offline tests. Every input to those gates is pinned, so the same commit gives the same result next month on any machine.

## Run it

```bash
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run mypy --strict src scripts
uv run pytest -m "not machine"
```

To run the same checks on each commit:

```bash
uv run pre-commit install
uv run pre-commit run --all-files
```

## What is pinned and where

| Input | Pin | Where |
|---|---|---|
| Python packages | exact versions and hashes | `uv.lock` |
| ruff, mypy, pytest, pre-commit | `==` in the dev group (ruff 0.17.6, mypy 2.4.1, pytest 9.2.0, pre-commit 4.7.0) | `pyproject.toml`, then `uv.lock` |
| Python | 3.12 | `.python-version` and `requires-python = ">=3.12"` |
| GitHub Actions | a 40-character commit SHA, with the version in a comment | `.github/workflows/ci.yml` |
| Base image | `python:3.12-slim@sha256:...` | `docker/Dockerfile` |
| Packages in the runner image | `==` versions of pytest and its four dependencies | `docker/Dockerfile` |
| Hooks | local hooks that call the tools in `uv.lock`, so there is no hook repo to pin | `.pre-commit-config.yaml` |

A tag such as `actions/checkout@v7` can be moved by whoever controls the repository; a commit SHA cannot. A digest does the same for an image tag. `uv sync --locked` fails when `pyproject.toml` and `uv.lock` disagree, where plain `uv sync` would quietly rewrite the lock.

## How it works

CI has one job on `ubuntu-latest` with `permissions: contents: read`. It checks out the code, installs uv with `astral-sh/setup-uv`, and runs the five commands. `-m "not machine"` deselects the tests marked `machine` (see `[tool.pytest.ini_options]` in `pyproject.toml`), because a CI runner has no scanners and no runner image.

`ruff.toml` sets line length 120 and selects the rule families E, F, W (pycodestyle and pyflakes), I (import order), N (naming), B (bugbear), S (bandit security checks) and D (docstrings, Google style). Test files are exempt from D and from S101, because `assert` is how a pytest test checks.

`.github/dependabot.yml` opens weekly pull requests for the `uv` lock, the GitHub Actions SHAs and the Docker base image.

## Change it and test it

- Bump a Python package: `uv lock --upgrade-package <name>`, then `uv sync --locked` and the five commands. Commit `uv.lock`.
- Bump a tool: change its `==` in `pyproject.toml`, run `uv lock`, commit both.
- Bump an action: find the commit of the tag with `git ls-remote https://github.com/actions/checkout 'refs/tags/v7.0.1*'`; if the output has a line ending in `^{}`, that line holds the commit. Put the SHA in the `uses:` line and the version in the comment after it.
- Bump the base image: pull the new `python:3.12-slim`, read its digest with `docker image inspect python:3.12-slim --format '{{index .RepoDigests 0}}'`, put it in the `FROM` line, bump `IMAGE` in `container.py` and rebuild the image.

`tests/unit/test_project.py` checks that `ci.yml` has `uv sync --locked` and the pytest step, that every `uses:` line is `owner/repo@<40 hex>` followed by a `# vX` comment, and that the `machine` marker exists. A tag in place of a SHA fails `test_ci_actions_are_pinned_to_commit_shas`:

```bash
uv run pytest tests/unit/test_project.py -q
```
