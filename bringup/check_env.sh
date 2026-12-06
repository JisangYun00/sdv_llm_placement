#!/usr/bin/env bash
# Read-only diagnostics. Does not invoke any model.
set -u
cd "$(dirname "${BASH_SOURCE[0]}")/.."
uname -m
python3 --version
ollama --version || true
ollama list || true
BIN="$HOME/sdv-tools/codex/codex"
if [ -x "$BIN" ]; then
    "$BIN" --version
    "$BIN" login status
else
    echo 'Codex not installed.'
fi
