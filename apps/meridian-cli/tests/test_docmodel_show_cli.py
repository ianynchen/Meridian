"""`meridian docmodel show` prints the generated artifacts (spec §1)."""

import json

import pytest

from meridian.adapters.cli import main


@pytest.mark.parametrize(
    ("flag", "needle"),
    [
        ("--template", "# Product Requirements Document"),
        ("--checks", "goals: success_metric is required"),
        ("--instructions", "You are writing a Product Requirements Document."),
        ("--schema", '"review_items"'),
    ],
)
def test_show_prints_each_artifact(
    flag: str, needle: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["docmodel", "show", "prd", flag]) == 0
    assert needle in capsys.readouterr().out


def test_schema_output_is_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["docmodel", "show", "frd", "--schema"]) == 0
    json.loads(capsys.readouterr().out)


def test_unknown_type_is_exit_two(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["docmodel", "show", "memo", "--template"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("meridian: ")
    assert "prd, frd" in err


def test_absent_version_is_exit_two(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["docmodel", "show", "prd", "--template", "--declaration-version", "9"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert "version 9: not found" in err


def test_one_artifact_flag_is_required() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["docmodel", "show", "prd"])
    assert excinfo.value.code == 2
