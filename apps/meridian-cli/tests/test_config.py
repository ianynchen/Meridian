"""`meridian.toml` loading (journey slice 1, Task 7)."""

from pathlib import Path

import pytest

from meridian.adapters.cli.config import ConfigError, MeridianConfig, load_config

GOOD = """
dsn = "postgresql://localhost/meridian"
operator = "human:yining"
scratch_dir = "{scratch}"

[models]
standard = "claude-sonnet-5-5"
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "meridian.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_happy_path(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, GOOD.format(scratch=tmp_path / "scratch")))
    assert config == MeridianConfig(
        dsn="postgresql://localhost/meridian",
        operator="human:yining",
        scratch_dir=tmp_path / "scratch",
        models={"standard": "claude-sonnet-5-5"},
        portal_origin="http://localhost:3000",
    )


def test_tilde_is_expanded_and_portal_origin_read(tmp_path: Path) -> None:
    text = 'portal_origin = "http://x:1"\n' + GOOD.format(scratch="~/meridian-scratch")
    config = load_config(write(tmp_path, text))
    assert config.scratch_dir == Path("~/meridian-scratch").expanduser()
    assert config.portal_origin == "http://x:1"


def test_missing_dsn(tmp_path: Path) -> None:
    text = GOOD.format(scratch=tmp_path / "s").replace(
        'dsn = "postgresql://localhost/meridian"', ""
    )
    with pytest.raises(ConfigError, match="dsn"):
        load_config(write(tmp_path, text))


def test_missing_standard_model(tmp_path: Path) -> None:
    text = GOOD.format(scratch=tmp_path / "s").replace("standard", "other")
    with pytest.raises(ConfigError, match="standard"):
        load_config(write(tmp_path, text))


def test_operator_must_be_human(tmp_path: Path) -> None:
    text = GOOD.format(scratch=tmp_path / "s").replace("human:yining", "agent:x")
    with pytest.raises(ConfigError, match="operator"):
        load_config(write(tmp_path, text))


def test_scratch_inside_git_repository(tmp_path: Path) -> None:
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    scratch = tmp_path / "repo" / "sub" / "scratch"
    with pytest.raises(ConfigError, match="Git"):
        load_config(write(tmp_path, GOOD.format(scratch=scratch)))


def test_unreadable_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read"):
        load_config(tmp_path / "absent.toml")


def test_scratch_behind_a_symlink_into_a_repository(tmp_path: Path) -> None:
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    (tmp_path / "repo" / "work").mkdir()
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "repo" / "work")
    with pytest.raises(ConfigError, match="Git"):
        load_config(write(tmp_path, GOOD.format(scratch=link / "scratch")))
