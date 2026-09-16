"""The real path: agent tool -> CRDT document -> relay -> watcher -> disk.

Nothing here opens a file for writing: the tools only talk to the collab
session, and the file on disk changes because the watcher is a peer of that
session.
"""

from __future__ import annotations

import time
from pathlib import Path

from collab_agentknit import build_tools

from conftest import requires_stack

pytestmark = requires_stack


def wait_for(path: Path, expected: str, timeout: float = 10.0) -> str:
    deadline = time.monotonic() + timeout
    seen = ""
    while time.monotonic() < deadline:
        seen = path.read_text()
        if seen == expected:
            return seen
        time.sleep(0.1)
    return seen


def test_session_lists_the_shared_files(collab):
    client, _ = collab
    assert sorted(client.files()) == ["app.py", "notes.md"]


def test_reading_returns_what_is_on_disk(collab):
    client, folder = collab
    assert client.read("notes.md") == (folder / "notes.md").read_text()


def test_reading_picks_up_an_edit_made_on_disk(collab):
    client, folder = collab
    client.read("notes.md")  # join the document first, like an agent would
    (folder / "notes.md").write_text("edited by a human\n")
    deadline = time.monotonic() + 10
    while client.read("notes.md") != "edited by a human\n" and time.monotonic() < deadline:
        time.sleep(0.2)
    assert client.read("notes.md") == "edited by a human\n"


def test_writing_reaches_the_file_on_disk(collab):
    client, folder = collab
    client.write("notes.md", "written by the agent\n")
    assert wait_for(folder / "notes.md", "written by the agent\n") == "written by the agent\n"


def test_replacing_reaches_the_file_on_disk(collab):
    client, folder = collab
    client.replace("app.py", '"hi"', '"hello"')
    assert wait_for(folder / "app.py", 'def greet():\n    return "hello"\n')


def test_a_concurrent_human_edit_survives_an_agent_edit(collab):
    """The point of the whole exercise: no lost update.

    The human edits the end of the file (on disk, as the watcher sees it) while
    the agent replaces a string near the beginning. Both edits must survive.
    """
    client, folder = collab
    client.write("notes.md", "alpha\nbeta\ngamma\n")
    wait_for(folder / "notes.md", "alpha\nbeta\ngamma\n")

    (folder / "notes.md").write_text("alpha\nbeta\ngamma\ndelta\n")  # human, on disk
    time.sleep(0.5)
    client.replace("notes.md", "alpha", "ALPHA")  # agent, over the CRDT

    assert wait_for(folder / "notes.md", "ALPHA\nbeta\ngamma\ndelta\n") == "ALPHA\nbeta\ngamma\ndelta\n"


def test_tools_write_through_the_session(collab):
    client, folder = collab
    tools = {tool.name: tool.fn for tool in build_tools(client)}

    text, meta = tools["read_file"]("app.py")
    assert 'return "hi"' in text and meta["ok"] is True

    _, meta = tools["update_file"]("app.py", '"hi"', '"salut"')
    assert meta["ok"] is True
    assert wait_for(folder / "app.py", 'def greet():\n    return "salut"\n')


def test_writing_an_unshared_path_creates_the_file(collab):
    """Creating a file is writing into a document the session does not have."""
    client, folder = collab
    tools = {tool.name: tool.fn for tool in build_tools(client)}
    text, meta = tools["write_file"]("brand-new.md", "created by the agent\n")
    assert meta["ok"] is True
    assert "created" in text
    assert wait_for(folder / "brand-new.md", "created by the agent\n") == "created by the agent\n"


def test_creating_a_file_in_a_new_directory(collab):
    client, folder = collab
    client.write("src/deep/mod.py", "VALUE = 1\n")
    assert wait_for(folder / "src/deep/mod.py", "VALUE = 1\n") == "VALUE = 1\n"


def test_a_created_file_joins_the_session(collab):
    client, folder = collab
    client.write("added.md", "hello\n")
    wait_for(folder / "added.md", "hello\n")
    deadline = time.monotonic() + 10
    while "added.md" not in client.files() and time.monotonic() < deadline:
        time.sleep(0.2)
    assert "added.md" in client.files()
    assert client.read("added.md") == "hello\n"


def test_creating_an_empty_file_is_refused(collab):
    """An empty document creates nothing on disk, so do not claim otherwise."""
    client, folder = collab
    tools = {tool.name: tool.fn for tool in build_tools(client)}
    text, meta = tools["write_file"]("empty.md", "")
    assert meta["ok"] is False
    assert "no content" in text
    time.sleep(1)
    assert not (folder / "empty.md").exists()


def test_updating_an_unshared_path_fails(collab):
    client, _ = collab
    tools = {tool.name: tool.fn for tool in build_tools(client)}
    text, meta = tools["update_file"]("nowhere.md", "a", "b")
    assert meta["ok"] is False
    assert "not shared" in text
