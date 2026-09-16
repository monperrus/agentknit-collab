"""Command line for the collab-backed coding agent."""

from __future__ import annotations

import argparse
import json
import sys

from agentknit import run_agent

from ._bridge import DEFAULT_RELAY, CollabClient, CollabError, Session
from ._tools import SYSTEM_PROMPT_SUPPLEMENT, build_tools

DEFAULT_MODEL = "/home/martin/bin/claude-sonnet-5-completions.py"
DEFAULT_ENDPOINT = "run:///home/martin/bin/claude-sonnet-5-completions.py"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="collab-agent",
        description="A coding agent whose file tools run on a gakoy-collab session "
                    "instead of the local filesystem.",
    )
    parser.add_argument("task", nargs="?", help="Task for the agent.")
    parser.add_argument("--url", help="Editor URL printed by gakoy-collab (carries the token).")
    parser.add_argument("--token", help="Session token, if not passing --url.")
    parser.add_argument("--relay", default=DEFAULT_RELAY, help=f"Relay URL (default: {DEFAULT_RELAY}).")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Model name.")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT, help="OpenAI-compatible endpoint.")
    parser.add_argument("--auth", help="Auth key name passed to agentknit.")
    parser.add_argument("--list", action="store_true", help="List the shared files and exit.")
    parser.add_argument("--json", action="store_true", help="Emit the result as JSON.")
    parser.add_argument("--verbose", action="store_true", help="Show the bridge's own logs.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.url:
        session = Session.from_url(args.url)
    elif args.token:
        session = Session(token=args.token, relay=args.relay)
    else:
        print("collab-agent: pass --url or --token (see the gakoy-collab output)", file=sys.stderr)
        return 2

    if not args.task and not args.list:
        print("collab-agent: nothing to do; pass a task or --list", file=sys.stderr)
        return 2

    with CollabClient(session, quiet=not args.verbose) as collab:
        try:
            files = collab.wait_ready()
        except CollabError as e:
            print(f"collab-agent: {e}", file=sys.stderr)
            return 1

        if args.list:
            print(json.dumps(files) if args.json else "\n".join(files))
            if not args.task:
                return 0

        result = run_agent(
            task=args.task,
            model=args.model,
            endpoint=args.endpoint,
            auth=args.auth,
            tools=build_tools(collab),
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
