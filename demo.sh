#!/bin/bash
# Offline demo: a complete collab session (local relay + real gakoy-collab
# watcher + a shared folder), then an agent turn that edits the shared files
# without ever touching the filesystem.
#
#   ./demo.sh "Rename greet() to hello() in app.py"
#
# COLLAB_REPO points at a checkout of https://github.com/monperrus/collab
# (default: ../collab).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
export COLLAB_REPO=${COLLAB_REPO:-$(cd "$HERE/.." && pwd)/collab}
TASK=${1:-"Fix the typo in notes.md, rename greet() to hello() in app.py, and add a README.md with a one-line description of this project"}
WORK=$(mktemp -d)
trap 'kill ${RELAY_PID:-} ${WATCHER_PID:-} 2>/dev/null || true; rm -rf "$WORK"' EXIT

mkdir -p "$WORK/shared"
printf 'def greet():\n    return "hi"\n' > "$WORK/shared/app.py"
printf '# Notes\n\nTODO: descrbe the project\n' > "$WORK/shared/notes.md"

node "$HERE/bridge/test/mock-relay.js" > "$WORK/relay.json" &
RELAY_PID=$!
until [ -s "$WORK/relay.json" ]; do sleep 0.1; done
PORT=$(python3 -c "import json;print(json.load(open('$WORK/relay.json'))['port'])")

node "$COLLAB_REPO/watcher.js" "$WORK/shared" "ws://127.0.0.1:$PORT" --no-window > "$WORK/watcher.log" 2>&1 &
WATCHER_PID=$!
until grep -q 'ctrl. connected' "$WORK/watcher.log" 2>/dev/null; do sleep 0.2; done
URL=$(grep -o 'http://[^ ]*' "$WORK/watcher.log")

echo "Shared folder : $WORK/shared"
echo "Editor URL    : $URL"
echo
echo "--- before ---"; head -100 "$WORK/shared"/*
echo
collab-agent --url "$URL" "$TASK"
echo
echo "--- after (written by the watcher, never by the agent) ---"; head -100 "$WORK/shared"/*
