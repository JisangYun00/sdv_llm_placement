#!/usr/bin/env bash
# Install Codex CLI on Jetson without sudo or npm.
set -euo pipefail

INSTALL_DIR="$HOME/sdv-tools/codex"
CODEX_BIN="$INSTALL_DIR/codex"
ASSET="codex-aarch64-unknown-linux-musl"

# Check Jetson architecture.
if [ "$(uname -m)" != "aarch64" ]; then
    echo "Error: ARM64 Linux required."
    exit 1
fi

# Keep the existing installation.
if [ -x "$CODEX_BIN" ]; then
    echo "Codex is already installed."
    "$CODEX_BIN" --version
    exit 0
fi

# Download the official Codex binary.
mkdir -p "$INSTALL_DIR"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

URL="https://github.com/openai/codex/releases/latest/download"

echo "Downloading Codex CLI..."

curl -fL "$URL/$ASSET.tar.gz" \
    -o "$TMP_DIR/codex.tar.gz"

tar -xzf "$TMP_DIR/codex.tar.gz" \
    -C "$TMP_DIR"

# Check the binary before installing.
chmod +x "$TMP_DIR/$ASSET"
"$TMP_DIR/$ASSET" --version

install -m 755 "$TMP_DIR/$ASSET" "$CODEX_BIN"

echo "Codex installation complete."
"$CODEX_BIN" --version
echo "Installed at: $CODEX_BIN"