# collab-agentknit

A proof-of-concept coding agent, built on [agentknit](https://pypi.org/project/agentknit/),
whose `read_file` / `write_file` / `update_file` / `list_files` tools run **on a
[`@gakoy/collab`](https://github.com/monperrus/collab) session instead of the
local filesystem**. 🧶

The agent never calls `open()`. Every read, write and edit is an operation on
the Yjs document that a human is editing live in the browser — the agent is a
peer of the collaborative session, not a competing writer on disk.

```
   agent (Python, agentknit)
        │  read_file / write_file / update_file / list_files
        ▼
   collab-bridge (Node, HTTP on localhost)
        │  Yjs over Hocuspocus — the same protocol the browser editor speaks
        ▼
   relay  ──────────────────  browser editor (the human) 👩‍💻
        │
        ▼
   gakoy-collab watcher  ────  the file on disk 💾
```

## Why

An agent that writes files on disk and a human who edits the same files in an
editor is the [lost update problem](https://www.monperrus.net/martin/lost-update-problem-humans-ai-agents).
`gakoy-collab` already solves it for the file on disk with a CRDT. This
prototype goes one step further: the agent stops writing to disk at all and
edits the shared document directly, so its edits merge with the human's the
same way two humans' edits merge. ✍️🤝🤖

`update_file` in particular is applied as a CRDT delete/insert on the exact
region, so a human typing elsewhere in the same file at the same time keeps both
their text and their cursor.

## Install

```bash
pip install -e .
cd bridge && npm install
```

Needs Node.js ≥ 20 (for the bridge) and `agentknit`.

## Use

Share a folder — this is the unmodified `gakoy-collab` command, the human's side
of the session:

```bash
npx @gakoy/collab ./my-project
# Editor   : https://collab.gakoy.com/?token=3f9c1e7a2b4d6f80
```

Point the agent at the same session, with the URL it printed. Without a task
it opens a REPL — the natural mode here, since the human on the other side
keeps editing between the agent's turns: 💬

```bash
collab-agent --url 'https://collab.gakoy.com/?token=3f9c1e7a2b4d6f80'

collab-agent --url '…' 'Rename greet() to hello() everywhere'   # one task, then exit
collab-agent --url '…' --list --json                            # what the session shares
```

`--model` / `--endpoint` / `--auth` are passed through to agentknit, so any
OpenAI-compatible `/chat/completions` endpoint works. `--session <id>` resumes
a previous REPL session (with its `--url`).

### In one command, on the current directory

`agentknit-collab.sh` sets up the whole thing for the folder you are in: it
shares it on `collab.gakoy.com`, opens the editor window so you can edit
alongside, and runs the agent against that session. 🏃

```bash
cd ./my-project
/path/to/agentknit-collab.sh                                   # REPL
/path/to/agentknit-collab.sh 'Rename greet() to hello() everywhere'
/path/to/agentknit-collab.sh --list

# another relay, or a throwaway one on this machine (offline, no editor):
COLLAB_RELAY=wss://collab.example.org /path/to/agentknit-collab.sh '…'
COLLAB_RELAY=local /path/to/agentknit-collab.sh '…'
```

It needs a checkout of the `collab` repository for the watcher — `../collab`,
or `COLLAB_REPO=…`.

### As a library

```python
from collab_agentknit import CollabClient, Session, build_tools, SYSTEM_PROMPT_SUPPLEMENT
from agentknit import run_agent

with CollabClient(Session.from_url(editor_url)) as collab:
    collab.wait_ready()
    result = run_agent(
        task="Fix the typo in notes.md",
        model="…", endpoint="…",
        tools=build_tools(collab),
        system_prompt_supplement=SYSTEM_PROMPT_SUPPLEMENT,
    )
```

`CollabClient` is also usable on its own — `files()`, `read()`, `write()`,
`replace()` — as a plain Python client for a collab session.

## What the bridge exposes

`bridge/collab-bridge.js` joins the session exactly like the browser editor
(same relay, same token, same per-file documents) and speaks HTTP on localhost:

```
GET    /files            the shared file tree (SSE /api/watch on the relay)
GET    /doc?path=P       the document's current text
PUT    /doc?path=P       replace the text          {"content": …}
                         (an unshared path is created)
PATCH  /doc?path=P       replace a region          {"old": …, "new": …, "all": false}
```

Writes wait for the relay to acknowledge them and for the watcher's debounce, so
when a tool call returns, the change has reached the file on disk. ⏱️

## Known limitations

* **Needs a recent collab.** 🧷 Creating a file is a collab feature added for
  this prototype (`collab` ≥ commit `e41416c`, "create a file by writing into
  its document"): the watcher writes a file, and its parent directories, as
  soon as an unknown document has content. Against an older watcher,
  `write_file` on an unknown path reports success while nothing appears on
  disk. `update_file` on an unknown path always fails — there is nothing to
  replace.
* **No shell, no search.** The agent is deliberately limited to the four file
  tools, to keep the "everything goes through collab" property obvious.
* **Text files only**, like collab itself.

## Tests

```bash
pytest
```

The end-to-end tests run the whole stack offline: collab's own test relay
(`bridge/test/mock-relay.js` runs `test/mock-relay.js` from the `collab`
checkout), the real `gakoy-collab` watcher from a sibling checkout of the
`collab` repository (or `COLLAB_REPO=…`), and the bridge. They assert that an
agent edit lands on disk, that a disk edit is visible to the agent, that a file
written to an unshared path is created, and that a human edit made between two
agent operations is not lost. They are skipped when Node, the npm dependencies
or the `collab` checkout are missing.

## License

MIT
