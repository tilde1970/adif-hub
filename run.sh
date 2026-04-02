#!/usr/bin/env bash
# Launch ADIF Hub using the project venv.
# Usage: ./run.sh [--no-gui] [--config /path/to/config.yaml]
set -e
cd "$(dirname "$0")"

if [ ! -f .venv/bin/python ]; then
    echo "Creating virtual environment…"
    python3 -m venv .venv
    .venv/bin/pip install --quiet -e ".[cqrlog]"
fi

exec .venv/bin/python main.py "$@"
