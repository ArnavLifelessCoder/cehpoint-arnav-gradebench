#!/bin/sh
# Build the release zip on Linux or macOS: sh scripts/make_release.sh
# Runs the tests on the unzipped copy, prints the file list and checks for API keys (see make_release.py).
set -e
cd "$(dirname "$0")/.."
if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=python3; fi
exec "$PY" -m scripts.make_release "$@"
