"""The `[sextant]` table of `meridian.toml` (MERIDIAN-139, Systems, Task 2)."""

from pathlib import Path

import pytest

from meridian.adapters.cli.config import ConfigError, parse_config
from meridian.application.systems.model import SextantSettings


def cfg(tmp_path: Path, extra: str, profiles: str = "") -> str:
    return (
        f'dsn = "postgresql://localhost/meridian"\noperator = "human:yining"\n'
        f'scratch_dir = "{tmp_path / "scratch"}"\n'
        '[agents.profiles.sonnet]\nbackend = "claude"\nmodel = "claude-sonnet-5-5"\n'
        f'{profiles}[agents.verbs]\ndefault = "sonnet"\n{extra}'
    )


def parse(tmp_path: Path, extra: str, profiles: str = "") -> SextantSettings | None:
    return parse_config(cfg(tmp_path, extra, profiles), "t").sextant


def test_sextant_is_optional(tmp_path: Path) -> None:
    assert parse(tmp_path, "") is None


def test_sextant_command_is_a_list_of_texts(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="command"):
        parse(tmp_path, '[sextant]\ncommand = "sextant"\n')
    with pytest.raises(ConfigError, match="command"):
        parse(tmp_path, "[sextant]\ncommand = []\n")
    got = parse(tmp_path, '[sextant]\ncommand = ["uv", "run", "sextant"]\n')
    assert got is not None and got.command == ("uv", "run", "sextant")
    got = parse(tmp_path, '[sextant]\ncommand = ["~/bin/sextant"]\n')
    assert got is not None and got.command == (str(Path("~/bin/sextant").expanduser()),)


def test_sextant_refuses_unknown_keys(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown key 'x'"):
        parse(tmp_path, '[sextant]\ncommand = ["s"]\nx = 1\n')


def test_sextant_profile_claude_maps_to_subscription(tmp_path: Path) -> None:
    got = parse(tmp_path, '[sextant]\ncommand = ["s"]\nprofile = "sonnet"\n')
    assert got is not None
    assert (got.auth, got.model, got.api_key) == ("subscription", "claude-sonnet-5-5", None)


@pytest.mark.parametrize("model", ["claude-sonnet-5-5", "anthropic:claude-sonnet-5-5"])
def test_sextant_profile_langchain_anthropic_maps_to_api_key(tmp_path: Path, model: str) -> None:
    key = tmp_path / "key"
    key.write_text("sk-test\n", encoding="utf-8")
    profiles = (
        f'[agents.profiles.lc]\nbackend = "langchain"\nmodel = "{model}"\napi_key_file = "{key}"\n'
    )
    got = parse(tmp_path, '[sextant]\ncommand = ["s"]\nprofile = "lc"\n', profiles)
    assert got is not None
    assert (got.auth, got.model, got.api_key) == ("api-key", model, "sk-test")
    assert "sk-test" not in repr(got)


def test_sextant_profile_other_backend_stops_the_start(tmp_path: Path) -> None:
    profiles = '[agents.profiles.cx]\nbackend = "codex"\nmodel = "gpt-x"\n'
    with pytest.raises(ConfigError, match="profile cx must be a claude profile or a langchain"):
        parse(tmp_path, '[sextant]\ncommand = ["s"]\nprofile = "cx"\n', profiles)
    (tmp_path / "key").write_text("k", encoding="utf-8")
    profiles = (
        f'[agents.profiles.lc]\nbackend = "langchain"\nmodel = "gpt-x"\n'
        f'api_key_file = "{tmp_path / "key"}"\n'
    )
    with pytest.raises(ConfigError, match="profile lc must be"):
        parse(tmp_path, '[sextant]\ncommand = ["s"]\nprofile = "lc"\n', profiles)


def test_sextant_unknown_profile_stops_the_start(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown profile 'nope'"):
        parse(tmp_path, '[sextant]\ncommand = ["s"]\nprofile = "nope"\n')


def test_sextant_without_profile_skips_enrich(tmp_path: Path) -> None:
    got = parse(tmp_path, '[sextant]\ncommand = ["s"]\n')
    assert got is not None and (got.auth, got.model, got.api_key) == (None, None, None)
