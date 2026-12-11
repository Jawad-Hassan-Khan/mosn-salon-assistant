#!/usr/bin/env bash
# MOSN Salon Assistant – macOS / Linux launcher.   Usage:  ./start-mac-linux.sh   (add --http, --fallback, --reset-demo if needed)
set -e
cd "$(dirname "$0")"
if [ ! -x ".venv/bin/python" ]; then
  echo "First run: creating a Python environment and installing packages. This takes a minute..."
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt
fi
exec .venv/bin/python run.py "$@"
