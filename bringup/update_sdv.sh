
#!/usr/bin/env bash
# Download and deploy the latest SDV source code.
set -euo pipefail

REPO="JisangYun00/sdv_llm_placement"
BRANCH="${1:-dev}"
TARGET="$HOME/sdv_llm_placement"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "================================"
echo " SDV GitHub Update"
echo "================================"
echo "Repository: $REPO"
echo "Branch: $BRANCH"
echo "Target: $TARGET"

echo "[1/4] Downloading..."
wget -q \
    "https://github.com/$REPO/archive/refs/heads/$BRANCH.zip" \
    -O "$TMP_DIR/sdv.zip"

echo "[2/4] Extracting..."
unzip -q "$TMP_DIR/sdv.zip" -d "$TMP_DIR"

SOURCE="$TMP_DIR/sdv_llm_placement-$BRANCH"

if [ ! -f "$SOURCE/README.md" ] || \
   [ ! -f "$SOURCE/bringup/setup.sh" ]; then
    echo "Error: Invalid repository contents."
    exit 1
fi

echo "[3/4] Updating project..."
mkdir -p "$TARGET"
cp -a "$SOURCE/." "$TARGET/"

echo "[4/4] Updating launcher..."
cp "$SOURCE/bringup/update_sdv.sh" "$HOME/update_sdv.sh"
chmod +x "$HOME/update_sdv.sh"

echo "================================"
echo " Update complete!"
echo " Branch: $BRANCH"
echo " Location: $TARGET"
echo "================================"
