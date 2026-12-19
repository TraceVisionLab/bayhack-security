#!/usr/bin/env bash
# Start the RK3568 shelf-B agent. Extra args pass through to the app,
# e.g.:  scripts/start.sh --source file:data/videos/interaction.mp4 --pace asap
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=src
exec .venv/bin/python -m shelf_agent.app --config config/default.yaml "$@"
