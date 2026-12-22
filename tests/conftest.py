"""Fixtures spinning up a complete, offline collab session.

The session is the real thing minus the hosted relay: the actual
``gakoy-collab`` watcher (from a sibling checkout of the ``collab`` repository,
or from ``COLLAB_REPO``), that checkout's own mock relay, and a shared folder
with a couple of files in it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest

BRIDGE_DIR = Path(__file__).resolve().parent.parent / "bridge"
MOCK_RELAY = BRIDGE_DIR / "test" / "mock-relay.js"
COLLAB_REPO = Path(os.environ.get("COLLAB_REPO", Path(__file__).resolve().parents[2] / "collab"))


def _requirements_met() -> str | None:
    if shutil.which("node") is None:
        return "node is not installed"
    if not (BRIDGE_DIR / "node_modules").is_dir():
        return "bridge dependencies are not installed (cd bridge && npm install)"
    if not (COLLAB_REPO / "watcher.js").is_file():
        return f"the collab watcher was not found at {COLLAB_REPO} (set COLLAB_REPO)"
    if not (COLLAB_REPO / "node_modules").is_dir():
        return f"collab dependencies are not installed in {COLLAB_REPO}"
    if not (COLLAB_REPO / "test" / "mock-relay.js").is_file():
        return f"the collab checkout at {COLLAB_REPO} predates its test relay"
    return None


requires_stack = pytest.mark.skipif(_requirements_met() is not None, reason=_requirements_met() or "")


def _wait_for_port(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.05)
    raise TimeoutError(f"nothing listening on port {port}")


@pytest.fixture
def shared_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "shared"
    folder.mkdir()
    (folder / "notes.md").write_text("hello\nworld\n")
    (folder / "app.py").write_text('def greet():\n    return "hi"\n')
    return folder


@pytest.fixture(params=["e2ee", "plain"])
def collab_session(shared_folder: Path, request: pytest.FixtureRequest):
    """Run a relay and a watcher; yield ``(session, shared_folder)``, encrypted and not."""
    from agentknit_collab import Session

    relay = subprocess.Popen(
        ["node", str(MOCK_RELAY)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=BRIDGE_DIR,
        env={**os.environ, "COLLAB_REPO": str(COLLAB_REPO)},
    )
    assert relay.stdout is not None
    port = json.loads(relay.stdout.readline())["port"]
    _wait_for_port(port)

    watcher = subprocess.Popen(
        ["node", str(COLLAB_REPO / "watcher.js"), str(shared_folder),
         f"ws://127.0.0.1:{port}", "--no-window",
         *([] if request.param == "e2ee" else ["--no-e2ee"])],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=COLLAB_REPO,
    )
    assert watcher.stdout is not None
    # The watcher mints its own token; take it from the editor URL it prints.
    printed = ""
    deadline = time.monotonic() + 15
    while "[ctrl] connected" not in printed and time.monotonic() < deadline:
        printed += watcher.stdout.readline()
    match = re.search(r"Editor\s*: (\S+)", printed)
    assert match, f"no URL in watcher output: {printed!r}"
    session = Session.from_url(match.group(1))
    assert bool(session.key) == (request.param == "e2ee")

    try:
        yield session, shared_folder
    finally:
        for process in (watcher, relay):
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()


@pytest.fixture
def collab(collab_session):
    """A started :class:`CollabClient` connected to the running session."""
    from agentknit_collab import CollabClient

    session, folder = collab_session
    with CollabClient(session) as client:
        client.wait_ready()
        yield client, folder
