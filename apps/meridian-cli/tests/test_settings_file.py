"""`SettingsFile.read`: `meridian.toml` as the settings page shows it (settings page, Task 2)."""

import hashlib
import json
from pathlib import Path

import pytest

from meridian.adapters.api.settings import InEffect, SettingsOut
from meridian.adapters.cli.config import AGENT_TYPES, RUN_VERBS, SESSION_VERBS
from meridian.adapters.cli.settings import SettingsFile

# Paths with "/./" in them: the reader's Path() drops it, so a match proves the file's string.
TEXT = """# the owner's comment
dsn = "postgresql://u:secret-pw@h/db_test"
operator = "human:you"
scratch_dir = "{tmp}/./scratch"
portal_origin = "http://x:1"

[[sources]]
name = "svc"
path = "{tmp}/./repo"

[agents.profiles.sonnet]
backend = "claude"
model = "claude-sonnet-5-5"

[agents.profiles.opus]
backend = "claude"
model = "claude-opus-5-5"
effort = "high"

[agents]
web_lookups = false
tool_calls = 100   # all verbs

[agents.types.reviewer]
profile = "opus"
time_cap_seconds = 900

[agents.verbs]
default = "sonnet"
research = "sonnet"

[agents.verbs.describe]
tool_calls = 150
"""


@pytest.fixture
def path(tmp_path: Path) -> Path:
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    out = tmp_path / "meridian.toml"
    out.write_text(TEXT.format(tmp=tmp_path), encoding="utf-8")
    return out


async def read(path: Path) -> SettingsOut:
    return await SettingsFile(path, lambda _: None).read()


async def test_read_holds_no_dsn(path: Path) -> None:
    text = json.dumps((await read(path)).model_dump())
    assert '"dsn"' not in text  # the key; the bare word is in tmp_path (this test's name)
    assert "secret-pw" not in text


async def test_read_shows_operator_and_portal_origin(path: Path) -> None:
    out = await read(path)
    assert (out.operator, out.portal_origin) == ("human:you", "http://x:1")
    path.write_text(path.read_text(encoding="utf-8").replace('portal_origin = "http://x:1"', ""))
    assert (await read(path)).portal_origin == "http://localhost:3000"


async def test_read_gives_each_layer_its_own_values(path: Path) -> None:
    out = await read(path)
    assert out.agents.web_lookups is False
    assert out.shared_limits.tool_calls == 100
    assert out.shared_limits.time_cap_seconds is None
    assert set(out.types) == AGENT_TYPES
    assert out.types["reviewer"].profile == "opus"
    assert out.types["reviewer"].limits is not None
    assert out.types["reviewer"].limits.time_cap_seconds == 900
    assert out.types["drafter"].profile is None
    assert set(out.verbs) == {"default"} | RUN_VERBS | SESSION_VERBS
    assert out.verbs["default"].profile == "sonnet"
    assert out.verbs["research"].profile == "sonnet"
    assert out.verbs["describe"].limits is not None
    assert out.verbs["describe"].limits.tool_calls == 150
    assert out.verbs["review"].profile is None
    assert out.verbs["default"].limits is None
    assert out.verbs["rate"].limits is None
    assert [(p.name, p.backend, p.model, p.effort) for p in out.profiles] == [
        ("sonnet", "claude", "claude-sonnet-5-5", None),
        ("opus", "claude", "claude-opus-5-5", "high"),
    ]


async def test_read_shows_what_is_in_effect_and_from_where(path: Path) -> None:
    out = await read(path)
    assert set(out.in_effect) == RUN_VERBS | SESSION_VERBS
    assert out.in_effect["review"].profile == InEffect(value="opus", source="type reviewer")
    assert out.in_effect["draft"].profile == InEffect(value="sonnet", source="default")
    assert out.in_effect["research"].profile.source == "verb"
    assert out.in_effect["describe"].limits["tool_calls"] == InEffect(value="150", source="verb")
    assert out.in_effect["review"].limits["time_cap_seconds"] == InEffect(
        value="900", source="type reviewer"
    )
    assert out.in_effect["draft"].limits["tool_calls"] == InEffect(value="100", source="[agents]")
    assert out.in_effect["draft"].limits["max_attempts"] == InEffect(value="3", source="shipped")
    assert out.in_effect["draft"].limits["time_cap_seconds"] == InEffect(
        value="1800", source="shipped"
    )
    assert out.in_effect["draft"].limits["input_tokens"] == InEffect(
        value="no limit", source="shipped"
    )


async def test_read_keeps_the_file_strings_of_paths(path: Path, tmp_path: Path) -> None:
    out = await read(path)
    assert out.scratch_dir == f"{tmp_path}/./scratch"
    assert [(s.name, s.path, s.ref) for s in out.sources] == [("svc", f"{tmp_path}/./repo", "main")]


async def test_the_version_is_the_hash_of_the_bytes(path: Path) -> None:
    assert (await read(path)).version == hashlib.sha256(path.read_bytes()).hexdigest()


async def test_a_bad_file_is_refused_with_the_readers_message(path: Path) -> None:
    from meridian.adapters.api.settings import SettingsRefused

    path.write_text(path.read_text(encoding="utf-8").replace("tool_calls = 100", "tool_calls = 0"))
    with pytest.raises(SettingsRefused, match=r"\[agents\] tool_calls"):
        await read(path)


async def test_an_older_models_file_reads(tmp_path: Path) -> None:
    path = tmp_path / "meridian.toml"
    path.write_text(
        f'dsn = "d"\noperator = "human:you"\nscratch_dir = "{tmp_path}/s"\n'
        '[models]\nstandard = "claude-sonnet-5-5"\n',
        encoding="utf-8",
    )
    out = await read(path)
    assert [(p.name, p.model) for p in out.profiles] == [("default", "claude-sonnet-5-5")]
    assert out.verbs["default"].profile is None
    assert out.in_effect["draft"].profile == InEffect(value="default", source="default")
