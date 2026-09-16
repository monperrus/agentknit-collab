#!/bin/bash
# Run a coding agent on the current directory, through a collab session: the
# folder is shared (real gakoy-collab watcher), the agent joins the session and
# edits the shared documents. Nothing the agent does touches the filesystem —
# the files change because the watcher is a peer of the same session.
#
#   ./agentknit-collab.sh                                   interactive (default)
#   ./agentknit-collab.sh "Rename greet() to hello() everywhere"   one task, then exit
#   ./agentknit-collab.sh --list                            what the session shares
#
# The session runs on the hosted relay, so the editor URL below is live: open
# it, or use the window the watcher opens, and edit alongside the agent. Set
# COLLAB_RELAY to another relay, or to "local" for a throwaway relay on this
# machine (offline, no browser editor):
#
#   COLLAB_RELAY=local ./agentknit-collab.sh "…"
#
# COLLAB_REPO points at a checkout of https://github.com/monperrus/collab
# (default: ../collab), needed for the watcher and the local relay.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
FOLDER=$PWD
export COLLAB_REPO=${COLLAB_REPO:-$(cd "$HERE/.." && pwd)/collab}

WORK=$(mktemp -d)
trap 'kill ${RELAY_PID:-} ${WATCHER_PID:-} 2>/dev/null || true; rm -rf "$WORK"' EXIT

if [ "${COLLAB_RELAY:-}" = "local" ]; then
  node "$HERE/bridge/test/mock-relay.js" > "$WORK/relay.json" &
  RELAY_PID=$!
  until [ -s "$WORK/relay.json" ]; do sleep 0.1; done
  RELAY="ws://127.0.0.1:$(python3 -c "import json;print(json.load(open('$WORK/relay.json'))['port'])")"
  WINDOW=(--no-window)   # a local relay serves no editor page
else
  RELAY=${COLLAB_RELAY:-wss://collab.gakoy.com}
  WINDOW=()
fi

node "$COLLAB_REPO/watcher.js" "$FOLDER" "$RELAY" "${WINDOW[@]}" > "$WORK/watcher.log" 2>&1 &
WATCHER_PID=$!
until grep -q 'ctrl. connected' "$WORK/watcher.log" 2>/dev/null; do sleep 0.2; done
URL=$(grep -o 'https\?://[^ ]*token=[0-9a-f]*' "$WORK/watcher.log")

echo "Shared folder : $FOLDER"
echo "Editor URL    : $URL"
echo

if [ $# -eq 0 ]; then
  agentknit-collab --url "$URL"          # REPL
elif [ "$1" = "--list" ]; then
  agentknit-collab --url "$URL" --list
else
  agentknit-collab --url "$URL" "$*"
fi
