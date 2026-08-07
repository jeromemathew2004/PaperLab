"""The ``rag`` Typer application and its command registry.

Adding a command means writing ``cli/commands/<name>.py`` exposing
``register(app)``, then adding its name to :data:`COMMAND_MODULES`. Nothing
else changes -- no existing command is touched, and no shared dispatch table
grows a branch.

Registration is an explicit list rather than scanning the package for modules.
Auto-discovery would remove the one-line edit, but a mistyped filename would
then silently produce a CLI missing a command, and import order would depend on
directory listing. A list that fails loudly at startup is worth more than the
line it saves, and the failure mode of the alternative is a missing feature
rather than an error.
"""

from __future__ import annotations

import importlib

import typer

__all__ = ["COMMAND_MODULES", "build_app", "main"]

COMMAND_MODULES = (
    "ingest",
    "ask",
    "worker",
    "benchmark",
)
"""Command modules under ``cli.commands``, in the order they appear in ``--help``.

Planned additions -- ``papers``, ``stats``, ``evaluate``, ``compare``,
``review`` -- each land as one module plus one entry here.
"""


def build_app() -> typer.Typer:
    """Construct the CLI with every registered command attached.

    Returns:
        The Typer application. Built by a function rather than at import time so
        tests can construct an isolated instance, and so importing this module
        never has the side effect of loading every command's dependencies.
    """
    app = typer.Typer(
        name="rag",
        help=(
            "PaperLab — an AI research platform for scientific literature.\n\n"
            "Ingest papers, ask questions against them, and measure the pipeline "
            "that answered."
        ),
        no_args_is_help=True,
        add_completion=False,
    )
    for module_name in COMMAND_MODULES:
        module = importlib.import_module(f"cli.commands.{module_name}")
        module.register(app)
    return app


def main() -> None:
    """Console-script entry point for ``rag`` (see ``[project.scripts]``)."""
    build_app()()
