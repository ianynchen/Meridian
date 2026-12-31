"""`SettingsFile`: `meridian.toml` as the settings page shows it and saves it (settings page,
Tasks 2 and 3)."""

import hashlib
import json
import stat
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from meridian.adapters.api.settings import (
    DevelopmentBody,
    InEffect,
    ProfileBody,
    SettingsConflict,
    SettingsIn,
    SettingsOut,
    SettingsRefused,
    SourceBody,
)
from meridian.adapters.cli.config import (
    MeridianConfig,
    parse_config,
)
from meridian.adapters.cli.settings import SettingsFile, version_of
from meridian.application.assistants.actions.table import agent_types, run_names, session_names
from meridian.application.assistants.engine import AgentProfile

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


async def ignore(_: MeridianConfig) -> None:
    pass


class Applied(list[MeridianConfig]):
    """Records each configuration a save applies."""

    async def __call__(self, config: MeridianConfig) -> None:
        self.append(config)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    out = tmp_path / "meridian.toml"
    out.write_text(TEXT.format(tmp=tmp_path), encoding="utf-8")
    return out


async def read(path: Path) -> SettingsOut:
    return await SettingsFile(path, ignore).read()


async def test_read_holds_no_dsn(path: Path) -> None:
    text = json.dumps((await read(path)).model_dump())
    assert '"dsn"' not in text  # the key; the bare word is in tmp_path (this test's name)
    assert "secret-pw" not in text


async def test_read_shows_operator_and_portal_origin(path: Path) -> None:
    out = await read(path)
    assert (out.operator, out.portal_origin) == ("human:you", "http://x:1")
    path.write_text(path.read_text(encoding="utf-8").replace('portal_origin = "http://x:1"', ""))
    assert (await read(path)).portal_origin == "http://localhost:3000"


# Intent (owner, 2026-12-03): the page groups the verbs under their agent type, so it can say
# which verbs a type covers; the map comes from the reader, not from a copy in the page.
async def test_read_gives_the_agent_type_of_each_verb(path: Path) -> None:
    out = await read(path)
    assert out.verb_types == agent_types()
    assert out.verb_types["rate"] == "reviewer"


async def test_read_gives_each_layer_its_own_values(path: Path) -> None:
    out = await read(path)
    assert out.agents.web_lookups is False
    assert out.shared_limits.tool_calls == 100
    assert out.shared_limits.time_cap_seconds is None
    assert set(out.types) == set(agent_types().values())
    assert out.types["reviewer"].profile == "opus"
    assert out.types["reviewer"].limits is not None
    assert out.types["reviewer"].limits.time_cap_seconds == 900
    assert out.types["drafter"].profile is None
    assert set(out.verbs) == {"default"} | run_names() | session_names()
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
    assert set(out.in_effect) == run_names() | session_names()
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


# --- SettingsFile.save (settings page, Task 3) ---


def edits_of(out: SettingsOut) -> SettingsIn:
    return SettingsIn(
        **out.model_dump(exclude={"operator", "portal_origin", "in_effect", "verb_types"})
    )


async def edits(path: Path) -> SettingsIn:
    return edits_of(await read(path))


async def test_a_save_with_no_edit_leaves_the_bytes(path: Path) -> None:
    before = path.read_bytes()
    applied = Applied()
    await SettingsFile(path, applied).save(await edits(path))
    assert path.read_bytes() == before
    assert len(applied) == 1  # what runs can differ from the file: an edit by hand


async def test_a_save_keeps_every_comment_and_the_layout(path: Path) -> None:
    before = path.read_text(encoding="utf-8")
    applied = Applied()
    e = await edits(path)
    e.agents.web_lookups = True
    await SettingsFile(path, applied).save(e)

    def without(text: str) -> list[str]:
        return [line for line in text.splitlines() if "web_lookups" not in line]

    after = path.read_text(encoding="utf-8")
    assert "web_lookups = true" in after
    assert without(after) == without(before)
    assert [c.web_lookups for c in applied] == [True]


async def test_a_save_writes_the_settings_of_an_improvement(path: Path) -> None:
    applied = Applied()
    e = await edits(path)
    assert (e.agents.improve_after, e.agents.improve_rounds) == (10, 12)
    assert e.agents.improve_start == "manual"
    e.agents.improve_after, e.agents.improve_start = 5, "automatic"
    out = await SettingsFile(path, applied).save(e)
    assert (out.agents.improve_after, out.agents.improve_rounds) == (5, 12)
    assert [(c.improve_after, c.improve_start) for c in applied] == [(5, "automatic")]
    assert (await read(path)).agents.improve_start == "automatic"
    text = path.read_text(encoding="utf-8")
    assert "improve_after = 5" in text
    assert "improve_rounds" not in text  # a default that nobody changed stays out of the file


async def test_a_save_turns_the_examples_off(path: Path) -> None:
    applied = Applied()
    e = await edits(path)
    assert e.agents.examples_pass is True
    e.agents.examples_pass = False
    out = await SettingsFile(path, applied).save(e)
    assert out.agents.examples_pass is False
    assert [c.examples_pass for c in applied] == [False]
    assert "examples_pass = false" in path.read_text(encoding="utf-8")


async def test_a_limit_takes_three_states(path: Path) -> None:
    async def save_tool_calls(value: int | str | None) -> str:
        e = await edits(path)
        e.shared_limits.tool_calls = value  # type: ignore[assignment]
        await SettingsFile(path, ignore).save(e)
        return path.read_text(encoding="utf-8")

    assert 'tool_calls = "none"' in await save_tool_calls("none")
    text = await save_tool_calls(None)
    assert "# all verbs" not in text
    assert (await read(path)).shared_limits.tool_calls is None
    assert "tool_calls = 7" in await save_tool_calls(7)
    assert (await read(path)).shared_limits.tool_calls == 7


async def test_a_string_verb_with_a_limit_becomes_a_table(path: Path) -> None:
    e = await edits(path)
    assert e.verbs["research"].limits is not None
    e.verbs["research"].limits.tool_calls = 40
    await SettingsFile(path, ignore).save(e)
    text = path.read_text(encoding="utf-8")
    cfg = parse_config(text, str(path))
    assert cfg.verbs["research"] == "sonnet"
    assert cfg.limits["research"].tool_calls == 40
    assert "[agents.verbs.research]" in text


def _skip_assist(e: SettingsIn, _: Path) -> None:
    e.agents = e.agents.model_copy(update={"research_skip": "assist"})  # bypasses the model


def _too_many_rounds(e: SettingsIn, _: Path) -> None:
    e.agents.improve_rounds = 51


def _start_after_zero(e: SettingsIn, _: Path) -> None:
    e.agents.improve_after = 0


def _negative_limit(e: SettingsIn, _: Path) -> None:
    e.shared_limits.tool_calls = -1


def _verb_names_nope(e: SettingsIn, _: Path) -> None:
    e.verbs["draft"].profile = "nope"


def _remove_opus(e: SettingsIn, _: Path) -> None:
    e.profiles = [p for p in e.profiles if p.name != "opus"]


def _source_with_no_git(e: SettingsIn, tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    e.sources[0].path = str(tmp_path / "plain")


def _two_profiles_named_opus(e: SettingsIn, _: Path) -> None:
    e.profiles.append(ProfileBody(name="opus", backend="claude", model="m"))


def _scratch_under_a_file(e: SettingsIn, tmp_path: Path) -> None:
    (tmp_path / "a-file").write_text("x", encoding="utf-8")
    e.scratch_dir = str(tmp_path / "a-file" / "scratch")


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (_skip_assist, "research_skip"),
        (_too_many_rounds, "improve_rounds"),
        (_start_after_zero, "improve_after"),
        (_negative_limit, "positive integer"),
        (_verb_names_nope, "unknown profile"),
        (_remove_opus, "unknown profile"),
        (_source_with_no_git, "not the top of a Git repository"),
        (_two_profiles_named_opus, "two profiles are named opus"),
        (_scratch_under_a_file, "scratch_dir .* cannot be made"),
    ],
)
async def test_an_invalid_value_is_refused_and_the_file_stays(
    path: Path, tmp_path: Path, edit: Callable[[SettingsIn, Path], None], message: str
) -> None:
    before = path.read_bytes()
    applied = Applied()
    e = await edits(path)
    edit(e, tmp_path)
    with pytest.raises(SettingsRefused, match=message):
        await SettingsFile(path, applied).save(e)
    assert path.read_bytes() == before
    assert applied == []


async def test_a_hand_edit_since_the_read_is_a_conflict(path: Path) -> None:
    e = await edits(path)
    with path.open("a", encoding="utf-8") as file:
        file.write("# hand edit\n")
    e.agents.web_lookups = True
    with pytest.raises(SettingsConflict):
        await SettingsFile(path, ignore).save(e)
    assert path.read_text(encoding="utf-8").endswith("# hand edit\n")


@pytest.mark.parametrize("mode", [0o600, 0o644])
async def test_a_save_keeps_the_file_mode(path: Path, mode: int) -> None:
    path.chmod(mode)
    e = await edits(path)
    e.agents.web_lookups = True
    await SettingsFile(path, ignore).save(e)
    assert "web_lookups = true" in path.read_text(encoding="utf-8")
    assert stat.S_IMODE(path.stat().st_mode) == mode


async def test_a_save_through_a_symlink_keeps_the_link(path: Path, tmp_path: Path) -> None:
    real = path.rename(tmp_path / "real.toml")
    link = tmp_path / "link.toml"
    link.symlink_to(real)
    e = await edits(link)
    e.agents.web_lookups = True
    await SettingsFile(link, ignore).save(e)
    assert link.is_symlink()
    assert "web_lookups = true" in real.read_text(encoding="utf-8")


async def test_profiles_and_sources_are_added_and_removed(path: Path) -> None:
    applied = Applied()
    e = await edits(path)
    e.profiles.append(ProfileBody(name="haiku", backend="claude", model="m", effort="low"))
    e.sources = []
    await SettingsFile(path, applied).save(e)
    cfg = parse_config(path.read_text(encoding="utf-8"), str(path))
    assert cfg.profiles["haiku"] == AgentProfile("claude", "m", None, "low")
    assert cfg.sources == {}
    assert [c.sources for c in applied] == [{}]


async def test_a_source_ref_is_written_only_when_not_main(path: Path, tmp_path: Path) -> None:
    (tmp_path / "two" / ".git").mkdir(parents=True)
    e = await edits(path)
    e.sources.append(SourceBody(name="two", path=str(tmp_path / "two"), ref="dev"))
    await SettingsFile(path, ignore).save(e)
    text = path.read_text(encoding="utf-8")
    assert text.count("ref = ") == 1
    assert 'ref = "dev"' in text
    assert parse_config(text, str(path)).source_refs == {"svc": "main", "two": "dev"}


async def test_the_returned_settings_have_the_new_version(path: Path) -> None:
    e = await edits(path)
    e.agents.web_lookups = True
    out = await SettingsFile(path, ignore).save(e)
    assert out.version == version_of(path.read_bytes())


async def test_a_type_table_is_made_and_loads(path: Path) -> None:
    e = await edits(path)
    e.types["drafter"].profile = "opus"
    await SettingsFile(path, ignore).save(e)
    text = path.read_text(encoding="utf-8")
    assert "[agents.types.drafter]" in text
    assert parse_config(text, str(path)).verbs["draft"] == "opus"


async def test_a_verb_table_emptied_is_removed(path: Path) -> None:
    e = await edits(path)
    assert e.verbs["describe"].limits is not None
    e.verbs["describe"].limits.tool_calls = None
    await SettingsFile(path, ignore).save(e)
    text = path.read_text(encoding="utf-8")
    assert "[agents.verbs.describe]" not in text
    assert parse_config(text, str(path)).limits["describe"].tool_calls == 100


async def test_a_profile_field_set_to_none_is_removed(path: Path) -> None:
    e = await edits(path)
    e.profiles = [p.model_copy(update={"effort": None}) for p in e.profiles]
    await SettingsFile(path, ignore).save(e)
    text = path.read_text(encoding="utf-8")
    assert "effort" not in text
    assert parse_config(text, str(path)).profiles["opus"].effort is None


async def test_a_new_table_ends_with_a_blank_line(path: Path) -> None:
    e = await edits(path)
    e.profiles.append(ProfileBody(name="haiku", backend="claude", model="m"))
    e.types["drafter"].profile = "opus"
    await SettingsFile(path, ignore).save(e)
    text = path.read_text(encoding="utf-8")
    assert 'model = "m"\n\n[agents]\n' in text
    assert '[agents.types.drafter]\nprofile = "opus"\n\n[agents.verbs]\n' in text


async def test_a_save_keeps_the_sextant_table(path: Path) -> None:
    sextant = '\n[sextant]\ncommand = ["uv", "run", "sextant"]  # the scanner\n'
    path.write_text(path.read_text(encoding="utf-8") + sextant, encoding="utf-8")
    e = await edits(path)
    e.agents.web_lookups = True
    await SettingsFile(path, ignore).save(e)
    assert sextant in path.read_text(encoding="utf-8")


async def test_a_save_keeps_the_development_tables(path: Path) -> None:
    development = (
        f'\n[development]\nwork_dir = "{path.parent}/./work"  # the clones\nparallel=1\n'
        '\n[development.coder]  # by tier\nsmall = "sonnet"\nstandard = "sonnet"\n'
        'complex   = "opus"\n'
    )
    path.write_text(path.read_text(encoding="utf-8") + development, encoding="utf-8")
    e = await edits(path)
    e.agents.web_lookups = True
    applied = Applied()
    await SettingsFile(path, applied).save(e)
    assert path.read_text(encoding="utf-8").endswith(development)
    assert applied[0].development is not None and applied[0].development.parallel == 1


async def test_a_save_keeps_the_trackers_tables(path: Path) -> None:
    (path.parent / "gh.token").write_text("tok", encoding="utf-8")
    trackers = (
        '\n[[trackers]]\nhost = "github.com"\nkind = "github"\n'
        f'token_file = "{path.parent / "gh.token"}"  # gh\n'
    )
    path.write_text(path.read_text(encoding="utf-8") + trackers, encoding="utf-8")
    e = await edits(path)
    e.agents.web_lookups = True
    await SettingsFile(path, ignore).save(e)
    assert trackers in path.read_text(encoding="utf-8")


async def test_a_read_and_a_save_do_not_run_a_token_command(path: Path) -> None:
    counter = path.parent / "count"
    code = f"open({str(counter)!r}, 'a').write('x'); print('tok')"
    trackers = (
        '\n[[trackers]]\nhost = "github.com"\nkind = "github"\n'
        f'token_command = ["{sys.executable}", "-c", "{code}"]\n'
    )
    path.write_text(path.read_text(encoding="utf-8") + trackers, encoding="utf-8")
    e = await edits(path)
    e.agents.web_lookups = True
    await SettingsFile(path, ignore).save(e)
    await edits(path)
    assert not counter.exists()


# Intent (MERIDIAN-278): the owner can switch off, on the page, the one permission that Swift
# needs. The other keys of `[development]` stay in the file only, so the owner's text stays.
DEVELOPMENT = """
[development]
work_dir = "{tmp}/work"   # the clones
parallel = 3

# the profile of each tier
[development.coder]
small = "sonnet"
standard = "sonnet"
complex = "opus"

# --- the last part ---
[development.planted_bugs]
max_bugs = 5   # few
"""


@pytest.fixture
def with_development(path: Path, tmp_path: Path) -> Path:
    with path.open("a", encoding="utf-8") as file:
        file.write(DEVELOPMENT.replace("{tmp}", str(tmp_path)))
    return path


def body(*, swift: bool = True, app_tests: bool = False, services: bool = False) -> DevelopmentBody:
    return DevelopmentBody(
        swift_temp_folder=swift, app_tests_outside_sandbox=app_tests, local_services=services
    )


async def test_the_swift_switch_is_on_when_the_file_does_not_name_it(
    with_development: Path,
) -> None:
    assert (await read(with_development)).development == body(swift=True)


async def test_the_swift_switch_off_is_one_new_line_in_the_file(with_development: Path) -> None:
    before = with_development.read_text(encoding="utf-8")
    applied = Applied()
    e = await edits(with_development)
    e.development = DevelopmentBody(swift_temp_folder=False)
    out = await SettingsFile(with_development, applied).save(e)
    assert out.development == body(swift=False)
    after = with_development.read_text(encoding="utf-8")
    lines = [line for line in after.splitlines() if line]  # tomlkit can move a blank line
    lines.remove("swift_temp_folder = false")
    assert lines == [line for line in before.splitlines() if line]
    assert [c.development.swift_temp_folder for c in applied if c.development] == [False]


async def test_the_swift_switch_on_again_keeps_the_comment_of_its_line(
    with_development: Path,
) -> None:
    text = with_development.read_text(encoding="utf-8")
    off = text.replace("parallel = 3\n", "swift_temp_folder = false   # mine\nparallel = 3\n")
    with_development.write_text(off, encoding="utf-8")
    e = await edits(with_development)
    assert e.development == body(swift=False)
    e.development = DevelopmentBody(swift_temp_folder=True)
    await SettingsFile(with_development, ignore).save(e)
    assert with_development.read_text(encoding="utf-8") == off.replace(
        "swift_temp_folder = false", "swift_temp_folder = true"
    )


@pytest.mark.parametrize("same", [None, DevelopmentBody(swift_temp_folder=True)])
async def test_no_swift_value_or_the_same_value_changes_nothing(
    with_development: Path, same: DevelopmentBody | None
) -> None:
    before = with_development.read_bytes()
    applied = Applied()
    e = await edits(with_development)
    e.development = same
    await SettingsFile(with_development, applied).save(e)
    assert with_development.read_bytes() == before
    assert [c.development.swift_temp_folder for c in applied if c.development] == [True]


# With no value, "off" in the file stays off: an older client must not switch it on.
async def test_a_save_with_no_swift_value_keeps_the_switch_off(with_development: Path) -> None:
    text = with_development.read_text(encoding="utf-8")
    with_development.write_text(
        text.replace("parallel = 3\n", "swift_temp_folder = false\n"), encoding="utf-8"
    )
    e = await edits(with_development)
    e.development = None
    e.agents.web_lookups = True
    out = await SettingsFile(with_development, ignore).save(e)
    assert out.development == body(swift=False)


async def test_the_swift_switch_needs_a_development_table(path: Path) -> None:
    before = path.read_bytes()
    applied = Applied()
    e = await edits(path)
    assert e.development is None
    e.development = DevelopmentBody(swift_temp_folder=True)
    with pytest.raises(SettingsRefused, match="^development is not set up in meridian.toml$"):
        await SettingsFile(path, applied).save(e)
    assert path.read_bytes() == before
    assert applied == []


# Intent (MERIDIAN-280): the owner turns the app tests on, on the page; nothing else changes.
async def test_the_app_test_switch_on_is_one_new_line_in_the_file(with_development: Path) -> None:
    before = with_development.read_text(encoding="utf-8")
    applied = Applied()
    e = await edits(with_development)
    assert e.development == body(app_tests=False)
    e.development = body(app_tests=True)
    out = await SettingsFile(with_development, applied).save(e)
    assert out.development == body(app_tests=True)
    lines = [x for x in with_development.read_text(encoding="utf-8").splitlines() if x]
    lines.remove("app_tests_outside_sandbox = true")
    assert lines == [line for line in before.splitlines() if line]
    assert [c.development.app_tests_outside_sandbox for c in applied if c.development] == [True]


# Intent (MERIDIAN-158): the owner turns Docker and local services on, on the page.
async def test_the_services_switch_on_is_one_new_line_in_the_file(with_development: Path) -> None:
    before = with_development.read_text(encoding="utf-8")
    applied = Applied()
    e = await edits(with_development)
    assert e.development == body(services=False)
    e.development = body(services=True)
    out = await SettingsFile(with_development, applied).save(e)
    assert out.development == body(services=True)
    lines = [x for x in with_development.read_text(encoding="utf-8").splitlines() if x]
    lines.remove("local_services = true")
    assert lines == [line for line in before.splitlines() if line]
    assert [c.development.local_services for c in applied if c.development] == [True]


@pytest.mark.parametrize("on", [True, False])
async def test_a_save_with_no_services_value_keeps_the_switch_and_its_comment(
    with_development: Path, on: bool
) -> None:
    text = with_development.read_text(encoding="utf-8")
    line = f"local_services = {str(on).lower()}   # mine\n"
    text = text.replace("parallel = 3\n", line)
    with_development.write_text(text, encoding="utf-8")
    e = await edits(with_development)
    e.development = DevelopmentBody(swift_temp_folder=False)
    out = await SettingsFile(with_development, ignore).save(e)
    assert out.development == body(swift=False, services=on)
    assert line in with_development.read_text(encoding="utf-8")


# A client from before the switch sends only the Swift value.
@pytest.mark.parametrize("on", [True, False])
async def test_a_save_with_only_the_swift_value_keeps_the_app_test_switch(
    with_development: Path, on: bool
) -> None:
    text = with_development.read_text(encoding="utf-8")
    line = f"app_tests_outside_sandbox = {str(on).lower()}   # mine\n"
    text = text.replace("parallel = 3\n", line)
    with_development.write_text(text, encoding="utf-8")
    e = await edits(with_development)
    e.development = DevelopmentBody(swift_temp_folder=False)
    out = await SettingsFile(with_development, ignore).save(e)
    assert out.development == body(swift=False, app_tests=on)
    assert line in with_development.read_text(encoding="utf-8")
