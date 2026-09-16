"""agentknit tools whose file operations go through a collab session.

These are drop-in replacements for agentknit's ``read_file``/``write_file``/
``update_file``/``list_files``: same names, same shapes, same ``(text, meta)``
return contract — but not a single ``open()``. Every byte travels through the
Yjs document shared by the collab session, which makes the agent a peer of the
human editing the same file in the browser instead of a competing writer.
"""

from __future__ import annotations

import hashlib

from agentknit import Tool

from ._bridge import CollabClient, CollabError

# Reading a whole large file is the classic way to burn a context window, so a
# read without offset/limit stops at this many lines — same policy as agentknit.
DEFAULT_READ_LINES = 100


def _ok(text: str, **meta: object) -> tuple[str, dict[str, object]]:
    return text, {"result": text, "ok": True, **meta}


def _fail(message: str) -> tuple[str, dict[str, object]]:
    return message, {"result": message, "ok": False, "error": message}


def build_tools(collab: CollabClient) -> list[Tool]:
    """Build the collab-backed tool set bound to *collab*."""

    def read_file(path: str, offset: int | None = None, limit: int | None = None
                  ) -> tuple[str, dict[str, object]]:
        try:
            content = collab.read(path)
        except CollabError as e:
            return _fail(f"ERROR: read_file: {e}")
        lines = content.splitlines(keepends=True)
        if offset is None and limit is None and len(lines) > DEFAULT_READ_LINES:
            offset, limit = 1, DEFAULT_READ_LINES
        if offset is not None or limit is not None:
            start = max(0, (offset - 1) if offset is not None else 0)
            end = start + limit if limit is not None else len(lines)
            content = "".join(lines[start:end])
        # Same checksum envelope as agentknit: the model can tell versions of a
        # file apart across turns — which matters more here than on disk, since
        # a human may be editing the same file between two of its reads.
        checksum = hashlib.sha256(content.encode()).hexdigest()[:8]
        attrs = f' offset="{offset}"' if offset is not None else ""
        attrs += f' limit="{limit}"' if limit is not None else ""
        return _ok(f"<{checksum}{attrs}>{content}</{checksum}>", files=[path])

    def write_file(path: str, content: str) -> tuple[str, dict[str, object]]:
        try:
            size, created = collab.write(path, content)
        except CollabError as e:
            return _fail(f"ERROR: write_file: {e}")
        verb = "created" if created else "wrote"
        return _ok(f"OK: {verb} {path} ({size} bytes) through the collab session",
                   files=[path],
                   diff_summary={"path": path, "added": len(content.splitlines()), "removed": 0})

    def update_file(file_path: str, old_str: str, new_str: str = "",
                    replace_all: bool = False) -> tuple[str, dict[str, object]]:
        try:
            count = collab.replace(file_path, old_str, new_str, all=bool(replace_all))
        except CollabError as e:
            return _fail(f"ERROR: update_file: {e}")
        return _ok(f"OK: replaced {count} occurrence(s) in {file_path} through the collab session",
                   files=[file_path])

    def list_files(path: str = "") -> tuple[str, dict[str, object]]:
        try:
            paths = collab.files()
        except CollabError as e:
            return _fail(f"ERROR: list_files: {e}")
        if path:
            prefix = path.rstrip("/") + "/"
            paths = [p for p in paths if p == path or p.startswith(prefix)]
        if not paths:
            return _ok("(no files shared in this collab session)")
        return _ok("\n".join(paths), files=paths)

    return [
        Tool(
            "read_file",
            "Read a file shared in the collaborative session.",
            read_file,
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path of the file, relative to the shared folder."},
                    "offset": {"type": "integer", "description": "Line number to start reading from (1-indexed)."},
                    "limit": {"type": "integer", "description": "Maximum number of lines to read."},
                },
                "required": ["path"],
            },
        ),
        Tool(
            "write_file",
            "Write a file in the collaborative session, overwriting it if it is "
            "already shared and creating it otherwise.",
            write_file,
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path of the file, relative to the shared folder."},
                    "content": {"type": "string", "description": "Full new content of the file."},
                },
                "required": ["path", "content"],
            },
        ),
        Tool(
            "update_file",
            "Replace an exact string in a file shared in the collaborative session. "
            "Prefer this over write_file: it only touches the edited region, so a "
            "human editing the same file at the same time keeps their changes.",
            update_file,
            parameters={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Path of the file, relative to the shared folder."},
                    "old_str": {"type": "string", "description": "Exact string to replace; must be unique unless replace_all."},
                    "new_str": {"type": "string", "description": "Replacement string (empty to delete)."},
                    "replace_all": {"type": "boolean", "description": "Replace every occurrence."},
                },
                "required": ["file_path", "old_str"],
            },
        ),
        Tool(
            "list_files",
            "List the files shared in the collaborative session.",
            list_files,
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Optional directory prefix to filter on."},
                },
                "required": [],
            },
        ),
    ]


SYSTEM_PROMPT_SUPPLEMENT = """\
Your file tools do not operate on a local filesystem. They operate on a live
collaborative editing session (a CRDT shared with a human working in a browser
editor on the same files, right now).

Consequences you must respect:
- list_files shows the files that exist; write_file on any other path creates
  that file (and its directories) in the shared folder.
- A file may change between two of your reads because the human edited it.
  Re-read before an edit you based on an older read.
- Prefer update_file over write_file: it edits one region, so concurrent human
  edits elsewhere in the file survive. write_file replaces the whole document.
"""
