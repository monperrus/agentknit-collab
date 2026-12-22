"""Client for the Node bridge that joins a gakoy-collab session.

The bridge (``bridge/collab-bridge.js``) is a peer of the collab session, like
the browser editor and like the ``gakoy-collab`` watcher. It speaks Yjs over
Hocuspocus to the relay and HTTP to us. Everything in this module therefore
goes over the collab session — never over the filesystem.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_RELAY = "wss://collab.gakoy.com"

BRIDGE_JS = Path(__file__).resolve().parent.parent / "bridge" / "collab-bridge.js"


class CollabError(RuntimeError):
    """The collab session refused an operation (unknown path, conflict, …)."""


@dataclass
class Session:
    """A collab session: its relay, its token and, when end-to-end encrypted, its key."""

    token: str
    relay: str = DEFAULT_RELAY
    key: str | None = field(default=None, repr=False)

    @classmethod
    def from_url(cls, url: str) -> "Session":
        """Build a session from the editor URL printed by ``gakoy-collab``.

        >>> Session.from_url("https://collab.gakoy.com/?token=abc").token
        'abc'
        >>> Session.from_url("https://collab.gakoy.com/?token=abc").relay
        'wss://collab.gakoy.com'
        >>> Session.from_url("https://collab.gakoy.com/?token=abc#key=xyz").key
        'xyz'
        """
        parts = urllib.parse.urlsplit(url)
        token = urllib.parse.parse_qs(parts.query).get("token", [""])[0]
        if not token:
            raise ValueError(f"no token in session URL: {url}")
        key = urllib.parse.parse_qs(parts.fragment).get("key", [None])[0]
        scheme = "wss" if parts.scheme == "https" else "ws"
        return cls(token=token, relay=f"{scheme}://{parts.netloc}", key=key)


class CollabClient:
    """HTTP client for the bridge, with the bridge's lifecycle attached.

    Used as a context manager it starts the Node bridge, waits for its port and
    shuts it down again::

        with CollabClient(Session(token="…")) as collab:
            collab.write("notes.md", "hello")
    """

    def __init__(
        self,
        session: Session,
        *,
        port: int = 0,
        bridge_js: str | Path = BRIDGE_JS,
        node: str = "node",
        startup_timeout: float = 20.0,
        quiet: bool = True,
    ) -> None:
        self.session = session
        self.port = port
        self.bridge_js = Path(bridge_js)
        self.node = node
        self.startup_timeout = startup_timeout
        self.quiet = quiet
        self._process: subprocess.Popen[str] | None = None
        self._base: str | None = None

    # ── lifecycle ─────────────────────────────────────────────────────────

    def start(self) -> "CollabClient":
        if self._base is not None:
            return self
        if shutil.which(self.node) is None:
            raise CollabError(f"{self.node} not found; the collab bridge needs Node.js >= 20")
        if not self.bridge_js.exists():
            raise CollabError(f"bridge not found at {self.bridge_js}")

        env = dict(os.environ)
        env.pop("COLLAB_KEY", None)
        if self.session.key:
            env["COLLAB_KEY"] = self.session.key
        if self.quiet:
            env["COLLAB_BRIDGE_QUIET"] = "1"
        self._process = subprocess.Popen(
            [
                self.node, str(self.bridge_js),
                "--token", self.session.token,
                "--relay", self.session.relay,
                "--port", str(self.port),
            ],
            stdout=subprocess.PIPE,
            stderr=None if not self.quiet else subprocess.DEVNULL,
            text=True,
            env=env,
        )
        assert self._process.stdout is not None
        line = self._process.stdout.readline()
        if not line:
            raise CollabError("the collab bridge exited before reporting its port")
        self._base = f"http://127.0.0.1:{json.loads(line)['port']}"
        return self

    def close(self) -> None:
        if self._process is not None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
            self._process = None
        self._base = None

    def __enter__(self) -> "CollabClient":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ── requests ──────────────────────────────────────────────────────────

    def _request(self, method: str, path: str, params: dict[str, str] | None = None,
                 body: dict[str, object] | None = None) -> dict[str, Any]:
        if self._base is None:
            self.start()
        url = f"{self._base}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return json.loads(res.read() or b"{}")
        except urllib.error.HTTPError as e:
            payload = e.read().decode(errors="replace")
            try:
                message = json.loads(payload).get("error", payload)
            except json.JSONDecodeError:
                message = payload
            raise CollabError(str(message)) from None
        except urllib.error.URLError as e:
            raise CollabError(f"collab bridge unreachable: {e.reason}") from None

    # ── the collab file API ───────────────────────────────────────────────

    def files(self) -> list[str]:
        """Paths shared in the session, as the browser editor sees them."""
        return [str(p) for p in self._request("GET", "/files").get("paths", [])]

    def read(self, path: str) -> str:
        """Content of a shared document, as of now."""
        return str(self._request("GET", "/doc", {"path": path})["content"])

    def write(self, path: str, content: str) -> tuple[int, bool]:
        """Replace a document's content; returns ``(bytes, created)``.

        A path the session does not share yet is created: the watcher writes
        the file, and its parent directories, as soon as the document has
        content.
        """
        result = self._request("PUT", "/doc", {"path": path}, {"content": content})
        return int(result["bytes"]), bool(result.get("created"))

    def replace(self, path: str, old: str, new: str, *, all: bool = False) -> int:
        """Replace ``old`` by ``new`` in a document; returns the count.

        The replacement is applied as a CRDT operation on the exact region, so
        a human typing elsewhere in the same file at the same time keeps their
        edit and their cursor.
        """
        result = self._request("PATCH", "/doc", {"path": path},
                               {"old": old, "new": new, "all": all})
        return int(result["replacements"])

    def wait_ready(self, timeout: float = 20.0) -> list[str]:
        """Block until the session's file list is available."""
        deadline = time.monotonic() + timeout
        last: Exception | None = None
        while time.monotonic() < deadline:
            try:
                return self.files()
            except CollabError as e:  # relay not up yet, or no watcher connected
                last = e
                time.sleep(0.5)
        raise CollabError(f"collab session not ready after {timeout}s: {last}")
