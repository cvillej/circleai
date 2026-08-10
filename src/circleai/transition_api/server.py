"""Stdio MCP server entrypoint stub (C11)."""

from __future__ import annotations

import sys


def main() -> None:
    """Run the CircleAI MCP server (not implemented in C00)."""
    if "--help" in sys.argv or "-h" in sys.argv:
        print("circleai-mcp — CircleAI stdio MCP server (not implemented)")
        raise SystemExit(0)
    print("circleai-mcp: not implemented", file=sys.stderr)
    raise SystemExit(0)


if __name__ == "__main__":
    main()
