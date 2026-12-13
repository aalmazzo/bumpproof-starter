#!/usr/bin/env bash
# Runs once when the dev container is created: the README's Linux tool install, then its "Get the code" steps.
# Docker comes from the docker-in-docker feature in devcontainer.json. ~/bumpproof points at this folder,
# because every lesson starts with `cd ~/bumpproof`.
set -euo pipefail
curl -LsSf https://astral.sh/uv/0.13.9/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"   # the installer writes ~/.local/bin/env only when that folder is not on PATH yet
uv python install 3.12
uv tool install pip-audit==2.10.1
curl -L -o osv-scanner "https://github.com/google/osv-scanner/releases/download/v2.7.1/osv-scanner_linux_$(dpkg --print-architecture)"
chmod +x osv-scanner && mv osv-scanner ~/.local/bin/
ln -sfn "$PWD" "$HOME/bumpproof"
uv sync --locked
docker build -t bumpproof-runner:0.4.0 docker/
