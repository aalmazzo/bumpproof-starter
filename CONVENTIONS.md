# Conventions

Each rule names the tool that enforces it. A rule no tool checks is marked "review only".

| Rule | Enforced by |
|---|---|
| Functions, variables and modules are `snake_case`; classes are `PascalCase`; constants are `UPPER_CASE` | ruff, rule family N (pep8-naming) |
| Imports are sorted, with `bumpproof` as first-party | ruff, rule family I |
| Lines are at most 120 characters; code is formatted by `ruff format` | ruff format and E501 |
| Every public module, class and function has a Google-style docstring (tests are exempt) | ruff, rule family D |
| No security anti-patterns such as `shell=True` or a bare `assert` outside tests; a justified exception carries `# noqa: Sxxx` and a reason | ruff, rule family S |
| Type hints on every function in `src` and `scripts` | mypy `--strict` |
| Tests are named `test_<what happens>`; a test that needs Docker, a scanner or a key is marked `machine` | review only (the marker is registered; nothing checks that you used it) |
| Commit messages follow Conventional Commits: `feat:`, `fix:`, `docs:`, `ci:`, `test:`, `refactor:`, then a short imperative summary | review only |
| One logical change per commit; never commit with `--no-verify` | review only; CI runs the same checks |
| Every dependency, action and image is pinned (see [docs/ci-and-pins.md](docs/ci-and-pins.md)) | `uv sync --locked`, `tests/unit/test_project.py` for actions |
