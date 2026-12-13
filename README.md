# bumpproof

bumpproof finds known vulnerabilities in a Python project's pinned dependencies, then fixes one and proves the fix by running the project's tests in a locked-down container. This repository is the starting point of the bumpproof AI-engineering course: everything that is not AI already works, and the lessons add the AI parts.

## Prerequisites

| Tool | Version | Used for |
|---|---|---|
| Python | 3.12 | the code (uv installs it for you) |
| uv | 0.13.9 | environments, the lock file, builds |
| Docker | 28.3.3 (macOS, Colima) and 29.10.2 (Debian 12), tested | the container that runs third-party tests |
| osv-scanner | 2.7.1 | vulnerability scan, source one |
| pip-audit | 2.10.1 | vulnerability scan, source two |

You also need git. The versions above are the ones this repository was tested with.

macOS (Homebrew, and Colima as the Docker engine; Docker Desktop also works):

```bash
curl -LsSf https://astral.sh/uv/0.13.9/install.sh | sh
source $HOME/.local/bin/env
brew install colima docker
colima start
uv python install 3.12
uv tool install pip-audit==2.10.1
# osv-scanner: Homebrew installs the current release; for exactly 2.7.1 download the binary
curl -L -o osv-scanner https://github.com/google/osv-scanner/releases/download/v2.7.1/osv-scanner_darwin_arm64
chmod +x osv-scanner && mv osv-scanner ~/.local/bin/
```

Use `osv-scanner_darwin_amd64` on an Intel Mac. `~/.local/bin` must be on your `PATH`.

Linux:

```bash
curl -LsSf https://astral.sh/uv/0.13.9/install.sh | sh
source $HOME/.local/bin/env
uv python install 3.12
uv tool install pip-audit==2.10.1
curl -L -o osv-scanner https://github.com/google/osv-scanner/releases/download/v2.7.1/osv-scanner_linux_$(dpkg --print-architecture)
chmod +x osv-scanner && mv osv-scanner ~/.local/bin/
```

The osv-scanner line uses `dpkg` (Debian, Ubuntu). On other Linux, pick `_amd64` or `_arm64` to match `uname -m` (`x86_64` is amd64, `aarch64` is arm64).

Docker on Debian (from https://docs.docker.com/engine/install/debian/). Paste the whole block at once. The parentheses make your shell read all of it before the first `sudo` runs, because `sudo` discards lines pasted after it; `set -e` stops at the first step that fails.

```bash
(
set -e
sudo apt-get update
sudo apt-get install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/debian
Suites: $(. /etc/os-release && echo "$VERSION_CODENAME")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
)
```

On Ubuntu, use the same steps with `debian` replaced by `ubuntu` in the two download URLs. Other distributions: https://docs.docker.com/engine/install/.

Log out and back in, or run `newgrp docker` in this terminal, so the group applies (a new terminal window on a desktop keeps the old groups), then run `docker info`; it must print a Server section. If it says the daemon is not running, run `sudo systemctl start docker`, or `sudo service docker start` where there is no systemd (WSL, containers). Then run `docker run --rm hello-world`.

Check the result:

```bash
uv --version && osv-scanner --version && pip-audit --version && docker --version
```

## Get the code

Either create your own copy: on https://github.com/aalmazzo/bumpproof-starter choose "Use this template", then "Create a new repository", and clone your copy into a folder named `bumpproof`. Or clone the starter directly:

```bash
git clone https://github.com/aalmazzo/bumpproof-starter.git bumpproof
```

Git records a name and an email with every commit, and a new machine has neither. Set them once, with your own:

```bash
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

Then:

```bash
cd bumpproof
uv sync --locked
```

`uv sync --locked` installs exactly the versions in `uv.lock` and fails if `pyproject.toml` and the lock disagree. Do not use plain `uv sync` here, because it rewrites a stale lock without telling you.

Build the image that runs third-party tests (it is pinned by digest):

```bash
docker build -t bumpproof-runner:0.4.0 docker/
```

On Colima a build can finish (BuildKit prints `naming to ... done`) and the command still hang. Check `docker images bumpproof-runner:0.4.0`; if the image is listed, press Ctrl-C. Observed on Colima; not verified on Docker Desktop.

Then check your machine with the doctor:

```bash
uv run python scripts/doctor.py
```

It prints `ok` or `BAD` for each tool, the key, the base URL, the prices in `bumpproof.toml`, and one live model call. It never prints the key.

## Dev container

`.devcontainer/` holds a dev container that replaces the Prerequisites and Get the code sections: Debian 12 with Docker inside it, uv, Python 3.12, osv-scanner and pip-audit at the versions above, the project installed, and the runner image built. It needs Docker on your machine and either VS Code with the Dev Containers extension ("Dev Containers: Reopen in Container") or the dev container CLI, which needs Node.js. On 2026-12-12 it was certified with the dev container CLI on an arm64 Mac (Docker through Colima) for setup, lesson 00 and lesson 06, its live step included. VS Code, GitHub Codespaces and amd64 machines were not tested.

Set `BUMPPROOF_API_KEY` first, as "Set up a model endpoint" below shows, in the terminal that starts the container: the container reads it from there and writes it nowhere. With the CLI:

```bash
cd ~
git clone https://github.com/aalmazzo/bumpproof-starter.git bumpproof
cd bumpproof
npx -y @devcontainers/cli@0.92.0 up --workspace-folder .
npx -y @devcontainers/cli@0.92.0 exec --workspace-folder . bash -l
```

The first `up` runs `.devcontainer/setup.sh` and takes a few minutes. The last command opens a terminal inside the container; run every lesson command there. In it, `~/bumpproof` points at the cloned folder, so the lessons' `cd ~/bumpproof` works. Set your git name and email as in Get the code, then run the doctor:

```bash
cd ~/bumpproof
uv run python scripts/doctor.py
```

## Set up a model endpoint

bumpproof reads two environment variables of its own: `BUMPPROOF_API_KEY`, required for every live model call, and `BUMPPROOF_BASE_URL`, optional. It does not read the Anthropic SDK's own variables, because those would change every Anthropic SDK program started from the same shell. You have three choices:

- An Anthropic API key. Set `BUMPPROOF_API_KEY` to the key and leave `BUMPPROOF_BASE_URL` unset, so bumpproof calls Anthropic's API. Set a spend cap in the Claude Console before you create the key; the API bills by the token on every call.
- An Anthropic-compatible endpoint billed to an API key or cloud account that you or your company owns, such as a company AI gateway. Set `BUMPPROOF_API_KEY` to that endpoint's key and `BUMPPROOF_BASE_URL` to its base URL (`https://` with a host, or `http://` to this machine). A Claude subscription sign-in does not qualify: Anthropic reserves it for Claude Code and its own apps.
- No key. The tests and CI use recorded responses from `tests/fixtures/`, so they run offline and need neither variable. You need a key only for the steps that call a model live.

```bash
export BUMPPROOF_API_KEY="..."                      # add to your shell profile, never to a file in this repository
export BUMPPROOF_BASE_URL="https://gateway.example" # only for the second choice
```

The doctor's `BUMPPROOF_API_KEY` and `live call` lines stay `BAD` until the key is set.

## Run the tests and CI locally

The offline suite is the one CI runs. It needs no Docker, no scanner, no network and no key:

```bash
uv run pytest -m "not machine"
```

Tests marked `machine` check this computer's tools: Docker, the runner image, both scanners and the doctor. Run them with `uv run pytest -m machine`. The two key checks skip when `BUMPPROOF_API_KEY` is unset.

CI runs these five commands after checkout (`.github/workflows/ci.yml`), and you can run the same five:

```bash
uv sync --locked
uv run ruff format --check
uv run ruff check
uv run mypy --strict src scripts
uv run pytest -m "not machine"
```

To run the same gates on every commit, install the pre-commit hook once:

```bash
uv run pre-commit install
uv run pre-commit run --all-files   # run all hooks now
```

The hooks run ruff format, ruff check, mypy and the offline tests with the versions in `uv.lock` (ruff 0.17.6, mypy 2.4.1, pytest 9.2.0). Do not commit with `--no-verify`; CI runs the same checks and would fail.

## Module map

| File | What it does | Lesson that touches it |
|---|---|---|
| `src/bumpproof/cli.py` | the `bumpproof` command: `--version` and `scan` | 03 adds `explain` |
| `src/bumpproof/config.py` | reads `bumpproof.toml` (model names, prices) and refuses a price of 0.0 | none |
| `src/bumpproof/scan.py` | runs osv-scanner and pip-audit and merges the findings | none |
| `src/bumpproof/container.py` | runs a command in a locked-down container and parses pytest's report | none |
| `src/bumpproof/llm.py` | stub: the model client | 01 |
| `src/bumpproof/cost.py` | stub: token usage and cost | 01 |
| `src/bumpproof/plan.py` | stub: ask the model for a fix plan that matches a schema, and validate it | 02 |
| `src/bumpproof/explain.py` | stub: explain one finding with the model | 03 |
| `src/bumpproof/context.py` | stub: pick the repository lines that go into the prompt | 03 |
| `src/bumpproof/evals.py` | test set, harness and judge; stubs: the harness, the graders and Cohen's kappa | 04 |
| `src/bumpproof/index.py` | stub: the SQLite index of text chunks (full-text and vector tables) | 05 |
| `src/bumpproof/search.py` | stub: keyword and vector search, rank fusion, reranking, answers with citations, recall | 05 |
| `src/bumpproof/mcp_server.py` | the MCP server (three read-only tools over one repository); ready: imports, `text_of`, `demo`; stubs: `checked` and `build_server` | 09 adds the `mcp` command to `cli.py` |
| `src/bumpproof/gateway.py` | the gateway; ready: `Settings`, `BudgetError`, `load_settings`, `build_client`, `prices_of`, `text_of`, `message_of`, `EVALS`, `main`; stubs: `Gateway`, `LiteLLMClient`, `route`, `run`, `score` | 10 adds `ModelClient` to `llm.py` and the `[gateway]` table to `bumpproof.toml` |
| `src/bumpproof/memory.py` | the failure memory in `.bumpproof/memory.db`; ready: `clean`, `Memory.__init__`, `Memory.forget`, `main`; stubs: `Memory.remember`, `Memory.recall`, `run` | 11 changes `fix_workflow` in `agent.py` |
| `src/bumpproof/tracing.py` | the trace in `.bumpproof/trace.jsonl`; ready: `write`, `read`, `Tracer.__init__`, `Tracer.span`, `report`, `main`; stubs: `scrub`, `Tracer.create`, `run`, `feedback` | 12 writes `docs/ai-use.md` |
| `scripts/doctor.py` | checks tools, key, base URL and prices | none |
| `bumpproof.toml` | model names and prices in dollars per million tokens | 01 |
| `docker/Dockerfile` | the runner image: Python 3.12 and pytest, pinned | none |
| `tests/` | `unit/` (offline), `machine/` (this computer's tools), `fixtures/` | each lesson adds its own |

A stub raises `NotImplementedError("Lesson NN builds this")` until its lesson replaces it.

The pages in `docs/` explain the parts that have no lesson: [project-layout.md](docs/project-layout.md), [scan.md](docs/scan.md), [containers.md](docs/containers.md), [test-results.md](docs/test-results.md), [ci-and-pins.md](docs/ci-and-pins.md). `CONVENTIONS.md` lists the naming and commit rules.

## Release

A release is a version bump, a green CI run, a build and an upload.

1. Edit `version` in `pyproject.toml`, then run `uv lock` and commit both files. `uv sync --locked` fails until the lock matches.
2. Run the five CI commands above. All must pass.
3. Tag the commit: `git tag v0.3.0` (the version you set), and push the tag only when you mean to publish.
4. Build: `uv build`. This writes a source archive and a wheel to `dist/`, which git ignores.
5. Upload: `uv publish --publish-url https://test.pypi.org/legacy/ --token "$TESTPYPI_TOKEN"`. Add `--dry-run` to check the files without uploading.

Only one account can own the name `bumpproof` on PyPI. Publish to TestPyPI, or change `name` in `pyproject.toml` to a name you own. If you rename the package, also add `module-name = "bumpproof"` under `[tool.uv.build-backend]` and change the name in `package_version("bumpproof")` in `cli.py`, so the import folder and `--version` still work.
