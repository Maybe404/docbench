#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
if command -v python3.12 >/dev/null 2>&1; then exec python3.12 start.py "$@"; fi
if command -v python3.11 >/dev/null 2>&1; then exec python3.11 start.py "$@"; fi
exec python3 start.py "$@"
