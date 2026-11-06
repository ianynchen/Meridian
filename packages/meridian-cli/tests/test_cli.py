"""The CLI's scaffold grammar, and the one behaviour that matters now.

DEC-0008 makes the CLI the MVP surface, so its exit codes are a contract from
the start: callers (and a future CI step) branch on them. The `lint`
placeholder's non-zero exit is the load-bearing assertion — P-1 says a gate
reports a pass only when it ran, and an exit code of 0 from an unimplemented
lint is exactly the false pass that principle forbids.
"""

import pytest

from meridian.adapters.cli import EXIT_NOT_IMPLEMENTED, build_parser, main


def test_version_is_the_installed_distribution_version() -> None:
    """`--version` must report what is installed, not a restated literal."""
    from importlib.metadata import version

    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    action = next(a for a in build_parser()._actions if "--version" in a.option_strings)
    assert action.version == version("meridian-cli")


def test_lint_refuses_rather_than_reporting_a_pass_it_did_not_earn(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["lint"]) == EXIT_NOT_IMPLEMENTED
    assert EXIT_NOT_IMPLEMENTED != 0
    stderr = capsys.readouterr().err
    assert "not implemented" in stderr
    assert "No documents were checked" in stderr


def test_no_subcommand_prints_help_and_succeeds() -> None:
    assert main([]) == 0


def test_an_unknown_subcommand_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["ratify"])
    assert exit_info.value.code == 2
