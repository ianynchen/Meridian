"""The `meridian` command (DEC-0008).

An adapter over the application layer, exactly as `meridian-router` is. It
holds no gate logic, no lint logic and no data access of its own; everything it
does, the router can do too.

Scaffold: `--version`, and a `lint` subcommand that is declared but not
implemented.
"""

import argparse
import sys
from collections.abc import Sequence
from importlib.metadata import version

#: Returned by a subcommand that is declared but not implemented. Distinct from
#: 1 (a real failure the user caused) and from argparse's 2 (a usage error), so
#: a script can tell "Meridian cannot do this yet" from "Meridian says no".
EXIT_NOT_IMPLEMENTED = 3

__all__ = ["EXIT_NOT_IMPLEMENTED", "build_parser", "main"]

__version__ = version("meridian-cli")


def build_parser() -> argparse.ArgumentParser:
    """The command's full argument surface.

    Exposed separately from `main` so tests address the grammar directly
    instead of through process exit codes.
    """
    parser = argparse.ArgumentParser(
        prog="meridian",
        description="Meridian — the document pipeline and portal.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    subcommands = parser.add_subparsers(dest="command")
    subcommands.add_parser(
        "lint",
        help="Run the deterministic document lints (not implemented yet).",
        description=(
            "Placeholder. The lints are deterministic rules over the structured "
            "part of a document (P-2, FR-1.9) and land with DEC-0008 step 1."
        ),
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command. Returns the process exit code.

    `--version` and `--help` are handled by argparse, which exits directly.
    """
    args = build_parser().parse_args(argv)
    if args.command is None:
        build_parser().print_help()
        return 0
    if args.command == "lint":
        # P-1: a gate reports a pass only when it ran. A placeholder that
        # printed nothing and exited 0 would be indistinguishable from a clean
        # lint, which is the one answer it must never give.
        print(
            "meridian lint: not implemented yet (DEC-0008 step 1). No documents were checked.",
            file=sys.stderr,
        )
        return EXIT_NOT_IMPLEMENTED
    raise AssertionError(f"unreachable: argparse accepted an unhandled command {args.command!r}")
