"""Human CLI entrypoint stub (C12)."""

from __future__ import annotations

import typer

app = typer.Typer(
    name="circleai",
    help="CircleAI human CLI — RepoPlan control plane (not implemented in C00).",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """CircleAI human CLI stub."""


if __name__ == "__main__":
    app()
