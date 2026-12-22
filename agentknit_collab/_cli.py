"""Command line for the collab-backed coding agent."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from agentknit import Tool, build_tool_spec, register_tools_in_library, run_repl, run_task

from ._bridge import DEFAULT_RELAY, CollabClient, CollabError, Session
from ._tools import SYSTEM_PROMPT_SUPPLEMENT, build_tools

DEFAULT_MODEL = "/home/martin/bin/claude-sonnet-5-completions.py"
DEFAULT_ENDPOINT = "run:///home/martin/bin/claude-sonnet-5-completions.py"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentknit-collab",
        description="A coding agent whose file tools run on a gakoy-collab session "
                    "instead of the local filesystem. Without a task, it opens a REPL.",
    )
    parser.add_argument("task", nargs="?", help="Task to run once, instead of the REPL.")
    parser.add_argument("--url", help="Editor URL printed by gakoy-collab (carries the token and the key).")
    parser.add_argument("--token", help="Session token, if not passing --url (unencrypted sessions only).")
    parser.add_argument("--relay", default=DEFAULT_RELAY, help=f"Relay URL (default: {DEFAULT_RELAY}).")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Model name.")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT, help="OpenAI-compatible endpoint.")
    parser.add_argument("--auth", help="Auth key name passed to agentknit.")
    parser.add_argument("--session", help="Resume the REPL session with this id.")
    parser.add_argument("--list", action="store_true", help="List the shared files and exit.")
    parser.add_argument("--json", action="store_true", help="Emit the result as JSON.")
    parser.add_argument("--verbose", action="store_true", help="Show the bridge's own logs.")
    return parser


def build_schema(tools: list[Tool], args: argparse.Namespace, files: list[str]) -> dict[str, Any]:
    """The agentknit schema for a session bound to *tools*."""
    tool_schema, tool_dispatch = build_tool_spec(tools)
    register_tools_in_library(tools)
    schema: dict[str, Any] = {
        "model": args.model,
        "endpoint": args.endpoint,
        "inferred_tool_schema": tool_schema,
        "tool_dispatch": tool_dispatch,
        "display_name": f"agentknit-collab ({len(files)} shared files)",
    }
    if args.auth is not None:
        schema["auth"] = args.auth
    return schema


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.url:
        session = Session.from_url(args.url)
    elif args.token:
        session = Session(token=args.token, relay=args.relay)
    else:
        print("agentknit-collab: pass --url or --token (see the gakoy-collab output)", file=sys.stderr)
        return 2

    with CollabClient(session, quiet=not args.verbose) as collab:
        try:
            files = collab.wait_ready()
        except CollabError as e:
            print(f"agentknit-collab: {e}", file=sys.stderr)
            return 1

        if args.list:
            print(json.dumps(files) if args.json else "\n".join(files))
            return 0

        schema = build_schema(build_tools(collab), args, files)

        # Interactive by default: a collab session is a live thing, and the
        # human on the other side keeps editing between the agent's turns.
        if not args.task:
            run_repl(
                schema,
                session_id=args.session,
                system_prompt_supplement=SYSTEM_PROMPT_SUPPLEMENT,
            )
            return 0

        result = run_task(
            schema, args.task,
            session_id=args.session,
            system_prompt_supplement=SYSTEM_PROMPT_SUPPLEMENT,
            non_interactive=True,
        )

    if args.json:
        print(json.dumps({"reply": result.final_reply, "files": files}, indent=2))
    else:
        print(result.final_reply)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
