"""A coding agent whose read/write/edit run on a collab session, not on disk.

The agent is built with `agentknit <https://pypi.org/project/agentknit/>`_; its
file tools are backed by a `@gakoy/collab <https://www.npmjs.com/package/@gakoy/collab>`_
session, so the agent edits the very same CRDT documents a human is editing in
the browser — instead of racing them on the filesystem.

    from collab_agentknit import CollabClient, Session, build_tools

    with CollabClient(Session.from_url(editor_url)) as collab:
        tools = build_tools(collab)
"""

from __future__ import annotations

from ._bridge import DEFAULT_RELAY, CollabClient, CollabError, Session
from ._cli import main
from ._tools import SYSTEM_PROMPT_SUPPLEMENT, build_tools

__version__ = "0.1.0"

__all__ = [
    "CollabClient",
    "CollabError",
    "Session",
    "DEFAULT_RELAY",
    "SYSTEM_PROMPT_SUPPLEMENT",
    "build_tools",
    "main",
    "__version__",
]
