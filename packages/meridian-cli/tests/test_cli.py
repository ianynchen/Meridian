"""The CLI's scaffold grammar, and the one behaviour that matters now.

DEC-0008 makes the CLI the MVP surface, so its exit codes are a contract from
the start: callers (and a future CI step) branch on them. The `decisions lint`
command's own contract is in test_decisions_lint_cli.py.
"""

import pytest

from meridian.adapters.cli import build_parser, main


def test_version_is_the_installed_distribution_version() -> None:
    """`--version` must report what is installed, not a restated literal."""
    from importlib.metadata import version

    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    action = next(a for a in build_parser()._actions if "--version" in a.option_strings)
    assert action.version == version("meridian-cli")


def test_no_subcommand_prints_help_and_succeeds() -> None:
    assert main([]) == 0


def test_an_unknown_subcommand_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["ratify"])
    assert exit_info.value.code == 2
