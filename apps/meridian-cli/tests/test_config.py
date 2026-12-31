"""`meridian.toml` loading (journey slice 1, Task 7)."""

import re
from pathlib import Path

import pytest

from meridian.adapters.cli.config import (
    BACKENDS,
    EFFORTS,
    TOOL_LIMIT_KEYS,
    TOOLS,
    WEB_TOOLS,
    ConfigError,
    MeridianConfig,
    load_config,
    parse_config,
)
from meridian.adapters.cli.config import LIMIT_KEYS as CONFIG_LIMIT_KEYS
from meridian.application.assistants.actions.table import agent_types, run_names, session_names
from meridian.application.assistants.budget import (
    DEFAULT_PROMPT_CHARS,
    DEFAULT_READ_CHARS,
    Limits,
    ToolLimits,
)
from meridian.application.assistants.engine import AgentProfile
from meridian.application.development.settings import DevelopmentSettings, PlantedBugsSettings
from meridian.application.docmodel.queue import TIERS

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
        profiles={"default": AgentProfile("claude", "claude-sonnet-5-5")},
        verbs={"default": "default"},
        portal_origin="http://localhost:3000",
        limits={
            verb: Limits(
                1800.0, 150 if verb in ("describe", "design", "low-level-design") else 60, 3
            )
            for verb in run_names() | session_names() | {"default"}
        }
        | {"code": Limits(3600.0, 400, 3)},
    )
    assert config.development is None  # optional: without the table it is not set up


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


def _repo(tmp_path: Path, name: str = "repo") -> Path:
    path = tmp_path / name
    (path / ".git").mkdir(parents=True)
    return path


def test_sources_parse(tmp_path: Path) -> None:
    a, b = _repo(tmp_path, "a"), _repo(tmp_path, "b")
    text = GOOD.format(scratch=tmp_path / "s") + (
        f'\n[[sources]]\nname = "api"\npath = "{a}"\n[[sources]]\nname = "web-2"\npath = "{b}"\n'
    )
    assert load_config(write(tmp_path, text)).sources == {"api": a, "web-2": b}


def test_source_ref_defaults_to_main_and_is_read(tmp_path: Path) -> None:
    a, b = _repo(tmp_path, "a"), _repo(tmp_path, "b")
    text = GOOD.format(scratch=tmp_path / "s") + (
        f'\n[[sources]]\nname = "api"\npath = "{a}"\n'
        f'[[sources]]\nname = "web"\npath = "{b}"\nref = "release"\n'
    )
    assert load_config(write(tmp_path, text)).source_refs == {"api": "main", "web": "release"}


@pytest.mark.parametrize("ref", ["3", "true", '""', '"-x"', '"a:b"'])
def test_bad_source_ref_is_refused(tmp_path: Path, ref: str) -> None:
    text = GOOD.format(scratch=tmp_path / "s") + (
        f'\n[[sources]]\nname = "api"\npath = "{_repo(tmp_path)}"\nref = {ref}\n'
    )
    with pytest.raises(ConfigError, match="ref must be a branch name"):
        load_config(write(tmp_path, text))


def test_no_sources_is_allowed(tmp_path: Path) -> None:
    assert load_config(write(tmp_path, GOOD.format(scratch=tmp_path / "s"))).sources == {}


def test_source_not_a_git_top_is_refused(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    text = (
        GOOD.format(scratch=tmp_path / "s")
        + f'\n[[sources]]\nname = "x"\npath = "{tmp_path / "plain"}"\n'
    )
    with pytest.raises(ConfigError, match="is not the top of a Git repository"):
        load_config(write(tmp_path, text))


@pytest.mark.parametrize("names", [["Bad"], ["-x"], ["a", "a"]])
def test_bad_source_name_is_refused(tmp_path: Path, names: list[str]) -> None:
    repo = _repo(tmp_path)
    entries = "".join(f'\n[[sources]]\nname = "{n}"\npath = "{repo}"\n' for n in names)
    with pytest.raises(ConfigError, match=r"must match \[a-z0-9\]\[a-z0-9-\]\* and be unique"):
        load_config(write(tmp_path, GOOD.format(scratch=tmp_path / "s") + entries))


HEAD = GOOD.split("[models]")[0]


def load(tmp_path: Path, tail: str) -> MeridianConfig:
    return load_config(write(tmp_path, HEAD.format(scratch=tmp_path / "s") + tail))


TWO = """
[agents.profiles.sonnet]
backend = "claude"
model = "m1"
[agents.profiles.codex]
backend = "codex"
model = "m2"
"""


def test_two_profiles_read_as_written(tmp_path: Path) -> None:
    config = load(tmp_path, TWO + '[agents.verbs]\ndefault = "sonnet"\nreview = "codex"\n')
    assert config.profiles["codex"] == AgentProfile("codex", "m2")
    assert config.verbs == {"default": "sonnet", "review": "codex"}


def test_one_profile_is_default(tmp_path: Path) -> None:
    config = load(tmp_path, '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n')
    assert config.verbs == {"default": "only"}


@pytest.mark.parametrize(
    ("tail", "match"),
    [
        ("", "agents.profiles"),
        ('[models]\nstandard = "m"\n[agents.verbs]\ndefault = "x"\n', "needs .agents.profiles"),
        ('[models]\nstandard = "m"\n' + TWO, "keep one"),
        ('[agents.profiles.x]\nbackend = "gemini"\nmodel = "m"\n', "x.*gemini"),
        ('[agents.profiles.x]\nbackend = "claude"\n', r"profiles\.x.*model"),
        (TWO + '[agents.verbs]\ndefault = "sonnet"\nreveiw = "codex"\n', "reveiw"),
        (TWO + '[agents.verbs]\ndefault = "nope"\n', "nope"),
        (TWO, "default is required"),
        (
            '[agents.profiles.c]\nbackend = "claude"\nmodel = "m"\napi_key_file = "k"\n',
            "c.*langchain only",
        ),
        (
            '[agents.profiles.cur]\nbackend = "cursor"\nmodel = "m"\n',
            r"profiles\.cur.*cursor.*not supported yet.*structured output",
        ),
        (
            '[agents.profiles.c]\nbackend = "codex"\nmodel = "m"\napi_key_file = "k"\n',
            "langchain only",
        ),
        ('[agents.profiles.l]\nbackend = "langchain"\nmodel = "m"\n', "l.*needs api_key_file"),
    ],
)
def test_config_errors(tmp_path: Path, tail: str, match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        load(tmp_path, tail)


def lc(key_path: Path) -> str:
    return f'[agents.profiles.l]\nbackend = "langchain"\nmodel = "m"\napi_key_file = "{key_path}"\n'


def test_langchain_key_read_and_hidden(tmp_path: Path) -> None:
    key = tmp_path / "key"
    key.write_text("sekret-key-1\n", encoding="utf-8")
    config = load(tmp_path, lc(key))
    assert config.profiles["l"].api_key == "sekret-key-1"
    assert "sekret-key-1" not in repr(config)
    wrong = lc(key).replace("langchain", "claude")
    with pytest.raises(ConfigError, match="langchain only") as error:
        load(tmp_path, wrong)
    assert "sekret-key-1" not in str(error.value)


def test_key_path_tilde_expanded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "key").write_text("k", encoding="utf-8")
    assert load(tmp_path, lc(Path("~/key"))).profiles["l"].api_key == "k"


def test_missing_and_empty_key_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="l.*cannot read"):
        load(tmp_path, lc(tmp_path / "none"))
    (tmp_path / "e").write_text("\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="l.*empty"):
        load(tmp_path, lc(tmp_path / "e"))


def test_web_lookups_is_on_unless_false(tmp_path: Path) -> None:
    # owner ruling 2026-12-01 (docs/components/research.md §2, ruling 7): the default is on
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    assert load(tmp_path, one).web_lookups is True
    assert load(tmp_path, "[agents]\nweb_lookups = false\n" + one).web_lookups is False
    assert load(tmp_path, "[agents]\nweb_lookups = true\n" + one).web_lookups is True
    with pytest.raises(ConfigError, match=r"web_lookups: true or false"):
        load(tmp_path, '[agents]\nweb_lookups = "yes"\n' + one)


def test_delete_transcripts_is_off_unless_true(tmp_path: Path) -> None:
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    assert load(tmp_path, one).delete_transcripts is False
    assert load(tmp_path, "[agents]\ndelete_transcripts = true\n" + one).delete_transcripts
    with pytest.raises(ConfigError, match=r"delete_transcripts: true or false"):
        load(tmp_path, '[agents]\ndelete_transcripts = "yes"\n' + one)


def test_prompt_and_read_chars_default_and_need_a_positive_integer(tmp_path: Path) -> None:
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    cfg = load(tmp_path, one)
    assert (cfg.prompt_chars, cfg.read_chars) == (DEFAULT_PROMPT_CHARS, DEFAULT_READ_CHARS)
    cfg = load(tmp_path, "[agents]\nprompt_chars = 5\nread_chars = 7\n" + one)
    assert (cfg.prompt_chars, cfg.read_chars) == (5, 7)
    for bad in ("0", "-1", '"x"', "true"):
        with pytest.raises(ConfigError, match=r"\[agents\] prompt_chars: a positive integer"):
            load(tmp_path, f"[agents]\nprompt_chars = {bad}\n" + one)


ONE = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
LIMIT_KEYS = ("time_cap_seconds", "tool_calls", "max_attempts", "prompt_chars", "read_chars")


def test_limits_default_to_the_shipped_values(tmp_path: Path) -> None:
    cfg = load(tmp_path, ONE)
    assert cfg.limits["draft"] == Limits(1800.0, 60, 3)
    for verb in ("describe", "design", "low-level-design"):
        assert cfg.limits[verb] == Limits(1800.0, 150, 3)
    assert cfg.limits["code"] == Limits(3600.0, 400, 3)  # 60 minutes, 400 tool calls


@pytest.mark.parametrize("key", LIMIT_KEYS)
def test_every_limit_accepts_an_integer_none_or_nothing(tmp_path: Path, key: str) -> None:
    for text, expected in (("5", 5), ('"none"', None)):
        cfg = load(tmp_path, f"[agents]\n{key} = {text}\n" + ONE)
        if key in ("prompt_chars", "read_chars"):
            assert getattr(cfg, key) == expected
        else:
            assert getattr(cfg.limits["draft"], key) == expected


@pytest.mark.parametrize("key", LIMIT_KEYS)
@pytest.mark.parametrize("bad", ["0", "-1", "true", '"fast"', "1.5"])
def test_every_limit_refuses_anything_else(tmp_path: Path, key: str, bad: str) -> None:
    with pytest.raises(ConfigError, match=rf'\[agents\] {key}: a positive integer or "none" is'):
        load(tmp_path, f"[agents]\n{key} = {bad}\n" + ONE)


def test_a_verb_table_overrides_agents_and_keeps_its_profile(tmp_path: Path) -> None:
    text = (
        "[agents]\ntool_calls = 40\nmax_attempts = 4\n"
        + TWO
        + '[agents.verbs]\ndefault = "sonnet"\nreview = "codex"\n'
        + '[agents.verbs.describe]\ntool_calls = "none"\nmax_attempts = 9\nprofile = "codex"\n'
        + "[agents.verbs.design]\ntime_cap_seconds = 60\n"
    )
    cfg = load(tmp_path, text)
    assert cfg.verbs == {"default": "sonnet", "review": "codex", "describe": "codex"}
    assert cfg.limits["describe"] == Limits(1800.0, None, 9)
    assert cfg.limits["design"] == Limits(60, 40, 4)  # [agents] beats the shipped 150
    assert cfg.limits["draft"] == Limits(1800.0, 40, 4)


@pytest.mark.parametrize("bad", ["0", "-1", "true", '"fast"'])
def test_a_verb_limit_refuses_a_bad_value(tmp_path: Path, bad: str) -> None:
    text = ONE + f"[agents.verbs.describe]\nmax_attempts = {bad}\n"
    with pytest.raises(ConfigError, match=r'describe\] max_attempts: a positive integer or "none"'):
        load(tmp_path, text)


def test_a_verb_table_refuses_an_unknown_key_and_a_default_table(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="describe.*tool_call"):
        load(tmp_path, ONE + "[agents.verbs.describe]\ntool_call = 3\n")
    with pytest.raises(ConfigError, match="default"):
        load(tmp_path, ONE + "[agents.verbs.default]\ntool_calls = 3\n")


def test_a_verb_table_for_an_unknown_verb_refuses_the_start(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown verb 'descibe'"):
        load(tmp_path, ONE + "[agents.verbs.descibe]\ntool_calls = 3\n")


def test_the_builder_verb_takes_a_profile_and_limits(tmp_path: Path) -> None:
    cfg = load(
        tmp_path,
        TWO
        + '[agents.verbs]\ndefault = "sonnet"\n'
        + '[agents.verbs.builder]\ntool_calls = 9\nprofile = "codex"\n',
    )
    assert cfg.verbs["builder"] == "codex"
    assert cfg.limits["builder"] == Limits(1800.0, 9, 3)


def test_consistency_pass_defaults_to_true_and_reads_false(tmp_path: Path) -> None:
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    assert load(tmp_path, one).consistency_pass is True
    assert load(tmp_path, "[agents]\nconsistency_pass = false\n" + one).consistency_pass is False
    with pytest.raises(ConfigError, match=r"\[agents\] consistency_pass"):
        load(tmp_path, '[agents]\nconsistency_pass = "no"\n' + one)


def test_a_consistency_verb_table_is_accepted(tmp_path: Path) -> None:
    cfg = load(tmp_path, ONE + "[agents.verbs.consistency]\ntime_cap_seconds = 600\n")
    assert cfg.limits["consistency"].time_cap_seconds == 600


def test_rating_pass_defaults_to_false_and_reads_true(tmp_path: Path) -> None:
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    assert load(tmp_path, one).rating_pass is False
    assert load(tmp_path, "[agents]\nrating_pass = true\n" + one).rating_pass is True
    with pytest.raises(ConfigError, match=r"\[agents\] rating_pass"):
        load(tmp_path, '[agents]\nrating_pass = "yes"\n' + one)


def test_rate_takes_a_profile_name_but_no_table(tmp_path: Path) -> None:
    """`rate` is a session verb of the review run (rating-pass §3.1): a profile, and no table of its own."""
    cfg = load(tmp_path, TWO + '[agents.verbs]\ndefault = "sonnet"\nrate = "codex"\n')
    assert cfg.verbs["rate"] == "codex"
    # no table of its own: it has the limits of its agent type (here the defaults)
    assert cfg.limits["rate"] == Limits()
    with pytest.raises(ConfigError, match=r"\[agents\.verbs\.rate\]: rate is a profile name"):
        load(
            tmp_path,
            TWO + '[agents.verbs]\ndefault = "sonnet"\n[agents.verbs.rate]\nprofile = "codex"\n',
        )


def test_explain_pass_defaults_to_false_and_reads_true(tmp_path: Path) -> None:
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    assert load(tmp_path, one).explain_pass is False
    assert load(tmp_path, "[agents]\nexplain_pass = true\n" + one).explain_pass is True
    with pytest.raises(ConfigError, match=r"\[agents\] explain_pass"):
        load(tmp_path, '[agents]\nexplain_pass = "yes"\n' + one)


def test_explain_takes_a_profile_name_but_no_table(tmp_path: Path) -> None:
    """`explain` is a session verb of the review run (readable-items §3.1): a profile only."""
    cfg = load(tmp_path, TWO + '[agents.verbs]\ndefault = "sonnet"\nexplain = "codex"\n')
    assert cfg.verbs["explain"] == "codex"
    # no table of its own: it has the limits of its agent type (here the defaults)
    assert cfg.limits["explain"] == Limits()
    with pytest.raises(ConfigError, match=r"\[agents\.verbs\.explain\]: explain is a profile"):
        load(
            tmp_path,
            TWO + '[agents.verbs]\ndefault = "sonnet"\n[agents.verbs.explain]\nprofile = "codex"\n',
        )


def test_completeness_pass_defaults_to_false_and_reads_true(tmp_path: Path) -> None:
    """Off until the measure of completeness-pass §4 passes."""
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    assert load(tmp_path, one).completeness_pass is False
    assert load(tmp_path, "[agents]\ncompleteness_pass = true\n" + one).completeness_pass is True
    with pytest.raises(ConfigError, match=r"\[agents\] completeness_pass"):
        load(tmp_path, '[agents]\ncompleteness_pass = "yes"\n' + one)


def test_complete_takes_a_profile_name_but_no_table(tmp_path: Path) -> None:
    """`complete` is a session verb of the review run (completeness-pass §3.1): a profile only."""
    cfg = load(tmp_path, TWO + '[agents.verbs]\ndefault = "sonnet"\ncomplete = "codex"\n')
    assert cfg.verbs["complete"] == "codex"
    # no table of its own: it has the limits of its agent type (here the defaults)
    assert cfg.limits["complete"] == Limits()
    with pytest.raises(ConfigError, match=r"\[agents\.verbs\.complete\]: complete is a profile"):
        load(
            tmp_path,
            TWO
            + '[agents.verbs]\ndefault = "sonnet"\n[agents.verbs.complete]\nprofile = "codex"\n',
        )


def test_research_skip_defaults_to_ask(tmp_path: Path) -> None:
    assert load(tmp_path, ONE).research_skip == "ask"


def test_research_skip_reads_rule_and_assisted(tmp_path: Path) -> None:
    for mode in ("ask", "rule", "assisted"):
        assert load(tmp_path, f'[agents]\nresearch_skip = "{mode}"\n' + ONE).research_skip == mode


def test_research_skip_refuses_an_unknown_value(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"research_skip.*ask.*rule.*assisted"):
        load(tmp_path, '[agents]\nresearch_skip = "assist"\n' + ONE)


def test_research_skip_verb_takes_limits(tmp_path: Path) -> None:
    text = ONE + "[agents.verbs.research-skip]\ntime_cap_seconds = 60\n"
    assert load(tmp_path, text).limits["research-skip"].time_cap_seconds == 60


def test_owner_brief_pass_defaults_to_true_and_reads_false(tmp_path: Path) -> None:
    """On by default since the owner's reading test (owner-brief §3.7); `false` turns it off."""
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    assert load(tmp_path, one).owner_brief_pass is True
    assert load(tmp_path, "[agents]\nowner_brief_pass = false\n" + one).owner_brief_pass is False
    with pytest.raises(ConfigError, match=r"\[agents\] owner_brief_pass"):
        load(tmp_path, '[agents]\nowner_brief_pass = "yes"\n' + one)


def test_examples_pass_defaults_to_true_and_reads_false(tmp_path: Path) -> None:
    """On by default (MERIDIAN-295); `false` turns it off."""
    assert load(tmp_path, ONE).examples_pass is True
    assert load(tmp_path, "[agents]\nexamples_pass = false\n" + ONE).examples_pass is False
    for wrong in ('"yes"', "1"):
        with pytest.raises(
            ConfigError, match=r"\[agents\] examples_pass: true or false is required"
        ):
            load(tmp_path, f"[agents]\nexamples_pass = {wrong}\n" + ONE)


def test_appraisal_defaults_to_true_and_reads_false(tmp_path: Path) -> None:
    """On by default: without data there is no improvement (MERIDIAN-256)."""
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    assert load(tmp_path, one).appraisal is True
    assert load(tmp_path, "[agents]\nappraisal = false\n" + one).appraisal is False
    with pytest.raises(ConfigError, match=r"\[agents\] appraisal"):
        load(tmp_path, '[agents]\nappraisal = "yes"\n' + one)


def test_the_settings_of_an_improvement(tmp_path: Path) -> None:
    cfg = load(tmp_path, ONE)
    assert (cfg.improve_start, cfg.improve_after, cfg.improve_rounds) == ("manual", 10, 12)
    text = '[agents]\nimprove_start = "automatic"\n'
    assert load(tmp_path, text + ONE).improve_start == "automatic"
    for after, rounds in ((1, 1), (1000, 50)):
        text = f"[agents]\nimprove_after = {after}\nimprove_rounds = {rounds}\n"
        cfg = load(tmp_path, text + ONE)
        assert (cfg.improve_after, cfg.improve_rounds) == (after, rounds)


def test_an_unknown_start_of_an_improvement_is_refused(tmp_path: Path) -> None:
    message = r"\[agents\] improve_start: one of manual, automatic is required"
    with pytest.raises(ConfigError, match=message):
        load(tmp_path, '[agents]\nimprove_start = "sometimes"\n' + ONE)


@pytest.mark.parametrize(
    ("key", "value", "most"),
    [
        ("improve_after", "0", 1000),
        ("improve_after", "1001", 1000),
        ("improve_rounds", "0", 50),
        ("improve_rounds", "51", 50),
        ("improve_rounds", '"many"', 50),
        ("improve_rounds", "true", 50),
        ("improve_rounds", "2.5", 50),
    ],
)
def test_a_wrong_setting_of_an_improvement_is_refused(
    tmp_path: Path, key: str, value: str, most: int
) -> None:
    message = rf"\[agents\] {key}: a whole number from 1 to {most} is required"
    with pytest.raises(ConfigError, match=message):
        load(tmp_path, f"[agents]\n{key} = {value}\n" + ONE)


def test_owner_brief_takes_a_profile_name_but_no_table(tmp_path: Path) -> None:
    """`owner_brief` is a session verb of the review run (owner-brief §3.1): a profile only."""
    cfg = load(tmp_path, TWO + '[agents.verbs]\ndefault = "sonnet"\nowner_brief = "codex"\n')
    assert cfg.verbs["owner_brief"] == "codex"
    # no table of its own: it has the limits of its agent type (here the defaults)
    assert cfg.limits["owner_brief"] == Limits()


def test_the_code_verb_is_a_coder_and_takes_limits(tmp_path: Path) -> None:
    assert agent_types()["code"] == "coder"
    cfg = load(tmp_path, ONE + "[agents.verbs.code]\ntool_calls = 200\n")
    assert cfg.limits["code"] == Limits(3600.0, 200, 3)


def test_a_type_table_sets_the_profile_and_the_limits_of_its_verbs(tmp_path: Path) -> None:
    text = (
        "[agents]\nmax_attempts = 4\n"
        + TWO
        + '[agents.verbs]\ndefault = "sonnet"\nbuilder = "sonnet"\n'
        + '[agents.types.reviewer]\nprofile = "codex"\ntime_cap_seconds = 600\ntool_calls = 20\n'
        + "[agents.verbs.consistency]\ntime_cap_seconds = 60\n"
    )
    cfg = load(tmp_path, text)
    # each verb of the type, a session verb too; a verb entry of its own wins
    assert {v: p for v, p in cfg.verbs.items() if p == "codex"} == {
        "review": "codex", "consistency": "codex", "system-review": "codex", "rate": "codex",
        "complete": "codex", "appraise": "codex", "match-defects": "codex",
        "executor": "codex", "examples": "codex",
    }  # fmt: skip
    assert cfg.verbs["builder"] == "sonnet" and "design" not in cfg.verbs
    assert cfg.limits["review"] == Limits(600, 20, 4)  # the type, then [agents]
    assert cfg.limits["consistency"] == Limits(60, 20, 4)  # the verb table wins
    assert cfg.limits["design"] == Limits(1800.0, 150, 4)  # another type: not changed


@pytest.mark.parametrize(
    ("tail", "match"),
    [
        ("[agents.types.writer]\ntool_calls = 5\n", "unknown agent type"),
        ("[agents.types.reviewer]\ncost = 5\n", "unknown key 'cost'"),
        ('[agents.types.reviewer]\nprofile = "nobody"\n', "unknown profile 'nobody'"),
        ("[agents.types.reviewer]\nmax_attempts = 0\n", "a positive integer"),
        ('[agents.types.reviewer]\nprofile = ["only"]\n', "unknown profile"),
        ('[agents]\ntypes = "reviewer"\n', "a table of agent type tables"),
    ],
)
def test_a_bad_type_table_refuses_the_start(tmp_path: Path, tail: str, match: str) -> None:
    with pytest.raises(ConfigError, match=match):
        load(tmp_path, ONE + tail)


def test_a_verb_entry_and_a_none_limit_win_over_the_type(tmp_path: Path) -> None:
    text = (
        TWO
        + '[agents.verbs]\ndefault = "sonnet"\nrate = "sonnet"\n'
        + '[agents.types.reviewer]\nprofile = "codex"\n'
        + '[agents.types.researcher]\ntool_calls = "none"\n'
    )
    cfg = load(tmp_path, text)
    assert (cfg.verbs["rate"], cfg.verbs["complete"]) == ("sonnet", "codex")
    # one limit for the type: the shipped 150 of `describe` and the 60 of `lookup` both go
    assert cfg.limits["describe"].tool_calls is None and cfg.limits["lookup"].tool_calls is None


def test_a_profile_on_each_type_does_not_replace_the_default(tmp_path: Path) -> None:
    types = "".join(
        f'[agents.types.{kind}]\nprofile = "codex"\n'
        for kind in sorted(set(agent_types().values()))
    )
    with pytest.raises(ConfigError, match="default is required"):
        load(tmp_path, TWO + types)


# Intent (owner, 2026-12-01): the owner sets the thinking depth of a model in the
# configuration. Tradewind passes it to Claude and to Codex; it has no effect on a
# LangChain model, so a setting there must refuse the start and not look active.
PROFILE = '[agents.profiles.only]\nbackend = "{backend}"\nmodel = "m"\n'


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh", "max"])
def test_a_profile_takes_the_thinking_depth(tmp_path: Path, effort: str) -> None:
    cfg = load(tmp_path, PROFILE.format(backend="claude") + f'effort = "{effort}"\n')
    assert cfg.profiles["only"] == AgentProfile("claude", "m", effort=effort)


def test_a_profile_with_no_effort_leaves_the_default_of_the_model(tmp_path: Path) -> None:
    assert load(tmp_path, PROFILE.format(backend="codex")).profiles["only"].effort is None


@pytest.mark.parametrize(
    ("backend", "tail", "match"),
    [
        ("claude", 'effort = "deep"\n', "effort must be one of"),
        ("claude", "effort = 3\n", "effort must be one of"),
        (
            "langchain",
            'effort = "high"\napi_key_file = "{key}"\n',
            "effort has no effect on a langchain profile",
        ),
    ],
)
def test_a_bad_effort_refuses_the_start(
    tmp_path: Path, backend: str, tail: str, match: str
) -> None:
    key = tmp_path / "key"
    key.write_text("k", encoding="utf-8")
    with pytest.raises(ConfigError, match=match):
        load(tmp_path, PROFILE.format(backend=backend) + tail.replace("{key}", str(key)))


# Intent (owner, 2026-12-01): one example file shows each possible setting, and it cannot
# go out of date: it loads with the real reader, and it names each verb, each agent type,
# each limit, each backend and each thinking depth that the code knows.
EXAMPLE = Path(__file__).parents[3] / "docs" / "meridian.example.toml"


def example_text(tmp_path: Path) -> str:
    """The example with its paths on this machine: a scratch folder, a key file and a
    source repository that exist."""
    key = tmp_path / "key"
    key.write_text("k", encoding="utf-8")
    source = tmp_path / "source"
    (source / ".git").mkdir(parents=True)
    text = EXAMPLE.read_text(encoding="utf-8")
    for shown, real in (
        ("~/meridian-scratch", str(tmp_path / "s")),
        ("~/meridian-work", str(tmp_path / "w")),
        ("~/.config/meridian/anthropic.key", str(key)),
        ("~/code/my-service", str(source)),
    ):
        assert shown in text, shown
        text = text.replace(shown, real)
    return text


def test_the_example_file_loads(tmp_path: Path) -> None:
    cfg = load_config(write(tmp_path, example_text(tmp_path)))
    assert {p.backend for p in cfg.profiles.values()} == BACKENDS
    assert cfg.verbs["default"] in cfg.profiles
    # the switches and the two sizes in the example are the defaults: a copy changes nothing
    plain = load(tmp_path, ONE)
    for key in ("web_lookups", "delete_transcripts", "consistency_pass", "rating_pass",
                "explain_pass", "completeness_pass", "examples_pass", "owner_brief_pass", "appraisal",
                "prompt_chars", "read_chars", "portal_origin"):  # fmt: skip
        assert getattr(cfg, key) == getattr(plain, key), key
    for key in CONFIG_LIMIT_KEYS:
        assert getattr(cfg.limits["code"], key) == getattr(plain.limits["code"], key), key
    assert cfg.development == DevelopmentSettings(
        tmp_path / "w", {"small": "haiku", "standard": "sonnet", "complex": "opus"}
    )
    # the type tables are in use: the example does not override them verb by verb
    assert cfg.verbs["review"] == cfg.verbs["rate"] != cfg.verbs["draft"]
    # a model can favour its own work, so the appraisal has another one than the review
    judge, reviewer = (cfg.profiles[cfg.verbs[v]] for v in ("appraise", "review"))
    assert judge.model != reviewer.model


def test_parse_config_reads_text_as_load_config_reads_the_file(tmp_path: Path) -> None:
    text = example_text(tmp_path)
    assert parse_config(text, "x") == load_config(write(tmp_path, text))


# Intent (owner, 2026-12-03): the research-skip check only judges need, so it gets its own small
# limits, not the researcher's: 300 s, 40 tool calls, 200,000 read characters.
def test_the_example_gives_the_research_skip_check_its_own_limits(tmp_path: Path) -> None:
    limits = load_config(write(tmp_path, example_text(tmp_path))).limits["research-skip"]
    assert (limits.time_cap_seconds, limits.tool_calls, limits.read_chars) == (300, 40, 200_000)


def test_the_example_file_names_each_setting_that_the_code_knows(tmp_path: Path) -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    for verb in sorted(run_names() | session_names()):
        # an active entry, a commented entry, or a verb table
        entry = rf"^#? ?{re.escape(verb)} = |^\[agents\.verbs\.{re.escape(verb)}\]"
        assert re.search(entry, text, re.MULTILINE), f"the example does not show the verb {verb}"
    for kind in sorted(set(agent_types().values())):
        assert f"[agents.types.{kind}]" in text, f"the example does not show the type {kind}"
    for key in (*CONFIG_LIMIT_KEYS, "prompt_chars", "read_chars", "web_lookups",
                "delete_transcripts", "consistency_pass", "rating_pass", "explain_pass",
                "completeness_pass", "examples_pass", "owner_brief_pass", "appraisal", "portal_origin",
                "api_key_file", "ref"):  # fmt: skip
        assert re.search(rf"^{key} = ", text, re.MULTILINE), f"the example does not set {key}"
    assert "[[sources]]" in text
    assert "[development.planted_bugs]" in text
    for key in ("work_dir", "parallel", "allowed_domains", *TIERS,
                "severity", "max_minutes", "max_bugs", "max_findings_per_file"):  # fmt: skip
        assert re.search(rf"^{key} = ", text, re.MULTILINE), f"the example does not show {key}"
    assert re.search(r"^\[sextant\]\ncommand = .*\nprofile = ", text, re.MULTILINE), "no [sextant]"
    for backend in sorted(BACKENDS):
        assert f'backend = "{backend}"' in text, f"the example has no {backend} profile"
    for effort in EFFORTS:
        assert f'"{effort}"' in text, f"the example does not show the effort {effort}"


# Intent: the documents say that an unknown key stops the start. A wrong spelling of the new
# key `effort`, or of a switch, must not load in silence.
@pytest.mark.parametrize(
    ("tail", "match"),
    [
        ('[agents.profiles.only]\nbackend = "claude"\nmodel = "m"\nefort = "high"\n',
         r"\[agents.profiles.only\]: unknown key 'efort'"),
        (ONE + "[agents]\nexplain_pas = true\n", r"\[agents\]: unknown key 'explain_pas'"),
    ],
)  # fmt: skip
def test_an_unknown_key_of_a_profile_or_of_agents_refuses_the_start(
    tmp_path: Path, tail: str, match: str
) -> None:
    with pytest.raises(ConfigError, match=match):
        load(tmp_path, tail)


# Intent (MERIDIAN-25): the two sizes are limits as the other limits are: the owner sets them
# for all agents, for an agent type, or for one verb, and the verb wins over its type.
def test_the_two_sizes_are_set_for_a_type_and_for_a_verb(tmp_path: Path) -> None:
    text = (
        ONE
        + "[agents]\nread_chars = 1000\n"
        + '[agents.types.reviewer]\nread_chars = 200\nprompt_chars = "none"\n'
        + "[agents.verbs.builder]\nread_chars = 50\n"
    )
    cfg = load(tmp_path, text)
    assert (cfg.limits["review"].read_chars, cfg.limits["review"].prompt_chars) == (200, None)
    assert cfg.limits["builder"].read_chars == 50  # the verb wins over its type
    assert cfg.limits["draft"].read_chars == 1000  # another type: the value of [agents]
    assert cfg.limits["draft"].prompt_chars == DEFAULT_PROMPT_CHARS


def test_a_session_verb_takes_the_limits_of_its_type(tmp_path: Path) -> None:
    # `rate` and `explain` have no table of their own, but their type sets their sizes
    cfg = load(tmp_path, ONE + "[agents.types.reviewer]\nread_chars = 200\n")
    assert cfg.limits["rate"].read_chars == 200
    assert cfg.limits["explain"].read_chars == DEFAULT_READ_CHARS  # a recorder


# Intent (MERIDIAN-25): the owner sets, for all agents, for an agent type or for one verb:
# the soft token caps, the tools that are allowed, and the limits of each tool. With no such
# key nothing is limited: no cap, each tool allowed, no limit of a tool.
def test_with_no_key_there_is_no_token_cap_and_no_tool_rule(tmp_path: Path) -> None:
    limits = load(tmp_path, ONE).limits["review"]
    assert (limits.input_tokens, limits.output_tokens) == (None, None)
    assert limits.allowed_tools is None and limits.tool_limits == {}


def test_the_token_caps_and_the_tool_rules_of_a_type_and_a_verb(tmp_path: Path) -> None:
    text = (
        ONE
        + "[agents]\noutput_tokens = 9000\n"
        + "[agents.types.reviewer]\ninput_tokens = 200000\n"
        + 'allowed_tools = ["read_items", "read_file"]\n'
        + "[agents.types.reviewer.tools.read_file]\nmax_calls = 30\nresult_chars = 20000\n"
        + 'timeout_seconds = "none"\n'
        + '[agents.verbs.builder]\nallowed_tools = ["read_items"]\n'
        + "[agents.verbs.builder.tools.read_items]\ntimeout_seconds = 5\n"
    )
    cfg = load(tmp_path, text)
    review, builder, draft = cfg.limits["review"], cfg.limits["builder"], cfg.limits["draft"]
    assert (review.input_tokens, review.output_tokens) == (200000, 9000)
    assert review.allowed_tools == frozenset({"read_items", "read_file"})
    assert review.tool_limits == {"read_file": ToolLimits(30, 20000, None)}
    # the verb wins over its type, key by key and tool by tool
    assert builder.allowed_tools == frozenset({"read_items"})
    assert builder.tool_limits == {
        "read_file": ToolLimits(30, 20000, None),
        "read_items": ToolLimits(timeout_seconds=5),
    }
    assert builder.input_tokens == 200000
    # another type: only the value of [agents]
    assert (draft.input_tokens, draft.output_tokens, draft.allowed_tools) == (None, 9000, None)


@pytest.mark.parametrize(
    ("tail", "match"),
    [
        ('[agents.types.reviewer]\nallowed_tools = ["write_file"]\n', "unknown tool 'write_file'"),
        ('[agents.types.reviewer]\nallowed_tools = "read_file"\n', "a list of tool names"),
        ("[agents.types.reviewer.tools.write_file]\nmax_calls = 1\n", "unknown tool 'write_file'"),
        ("[agents.types.reviewer.tools.read_file]\nretries = 1\n", "unknown key 'retries'"),
        ("[agents.types.reviewer.tools.read_file]\nmax_calls = -1\n", "a positive integer"),
        ("[agents.types.reviewer.tools.web_search]\nmax_calls = 1\n",
         "the web tools have no limits of their own"),
        ("[agents]\ninput_tokens = 0\n", "a positive integer"),
    ],
)  # fmt: skip
def test_a_bad_tool_rule_or_token_cap_refuses_the_start(
    tmp_path: Path, tail: str, match: str
) -> None:
    with pytest.raises(ConfigError, match=match):
        load(tmp_path, ONE + tail)


# Intent (owner, 2026-12-01): the example shows "all allowed tools" and each new limit, in
# the same change that adds them. So the example must set each tool rule that the code knows.
def test_the_example_file_shows_each_tool_and_each_tool_limit() -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    listed = re.search(r"^allowed_tools = \[([^\]]*)\]", text, re.MULTILINE)
    assert listed, "the example does not set allowed_tools"
    for tool in TOOLS:
        assert f'"{tool}"' in text, f"the example does not name the tool {tool}"
    for tool in sorted(set(TOOLS) - set(WEB_TOOLS)):
        table = rf"^\[agents\.(types|verbs)\.[a-z_-]+\.tools\.{re.escape(tool)}\]|^\[agents\.tools\.{re.escape(tool)}\]"
        assert re.search(table, text, re.MULTILINE), f"the example has no limits table for {tool}"
    for key in TOOL_LIMIT_KEYS:
        assert re.search(rf"^{key} = ", text, re.MULTILINE), f"the example does not set {key}"


def test_the_token_caps_and_the_tool_rules_are_keys_of_agents(tmp_path: Path) -> None:
    text = (
        ONE
        + '[agents]\ninput_tokens = 5\noutput_tokens = "none"\nallowed_tools = ["read_items"]\n'
        + "[agents.tools.read_items]\nmax_calls = 3\n"
    )
    limits = load(tmp_path, text).limits["draft"]
    assert (limits.input_tokens, limits.output_tokens) == (5, None)
    assert limits.allowed_tools == frozenset({"read_items"})
    assert limits.tool_limits == {"read_items": ToolLimits(max_calls=3)}


# The ticket: "none" means no limit. A verb must be able to take away the list of its type
# without naming each tool.
def test_none_for_allowed_tools_means_each_tool(tmp_path: Path) -> None:
    text = (
        ONE
        + '[agents.types.reviewer]\nallowed_tools = ["read_items"]\n'
        + '[agents.verbs.builder]\nallowed_tools = "none"\n'
    )
    cfg = load(tmp_path, text)
    assert cfg.limits["review"].allowed_tools == frozenset({"read_items"})
    assert cfg.limits["builder"].allowed_tools is None


def test_research_is_a_run_verb_of_the_researcher(tmp_path: Path) -> None:
    # a research run has a run row and its own limits (docs/components/research.md §5)
    config = load(
        tmp_path,
        '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
        "[agents.types.researcher]\ntool_calls = 7\n"
        "[agents.verbs.research]\ntime_cap_seconds = 60\n",
    )
    assert config.limits["research"].tool_calls == 7
    assert config.limits["research"].time_cap_seconds == 60


# Intent (MERIDIAN-153): `[development]` says where the clones are and which profile codes a
# work order of each tier. A wrong value stops the start, with the key in the message.
CODERS = (
    '[agents.profiles.haiku]\nbackend = "claude"\nmodel = "h"\n'
    '[agents.profiles.codex]\nbackend = "codex"\nmodel = "c"\n'
    '[agents.verbs]\ndefault = "haiku"\n'
)
TIER_PROFILES = {"small": "haiku", "standard": "haiku", "complex": "haiku"}


def development(table: str, **coder: str) -> str:
    tiers = "".join(f'{tier} = "{name}"\n' for tier, name in (TIER_PROFILES | coder).items())
    return f"{CODERS}[development]\n{table}\n[development.coder]\n{tiers}"


def test_development_has_defaults(tmp_path: Path) -> None:
    assert load(tmp_path, development('work_dir = "~/meridian-work"')).development == (
        DevelopmentSettings(
            work_dir=Path("~/meridian-work").expanduser(),
            coder=TIER_PROFILES,  # type: ignore[arg-type]
            parallel=2,
            allowed_domains=(
                "pypi.org",
                "files.pythonhosted.org",
                "registry.npmjs.org",
                "repo.maven.apache.org",
                "services.gradle.org",
                "plugins.gradle.org",
                "plugins-artifacts.gradle.org",
                "github.com",
                "release-assets.githubusercontent.com",
                "proxy.golang.org",
                "sum.golang.org",
                "index.crates.io",
                "static.crates.io",
                "api.nuget.org",
            ),
        )
    )


def test_development_takes_its_own_values(tmp_path: Path) -> None:
    table = f'work_dir = "{tmp_path}/w"\nparallel = 1\nallowed_domains = ["pypi.org"]'
    found = load(tmp_path, development(table)).development
    assert found is not None
    assert (found.work_dir, found.parallel) == (tmp_path / "w", 1)
    assert found.allowed_domains == ("pypi.org",)


# Intent (MERIDIAN-278, owner 2026-12-27): "a setting that can be switched, default is enabled".
@pytest.mark.parametrize(
    ("line", "on"),
    [("", True), ("swift_temp_folder = true", True), ("swift_temp_folder = false", False)],
)
def test_the_swift_switch_is_on_until_the_file_says_off(
    tmp_path: Path, line: str, on: bool
) -> None:
    found = load(tmp_path, development(f'work_dir = "{tmp_path}/w"\n{line}')).development
    assert found is not None
    assert found.swift_temp_folder is on


# Intent (MERIDIAN-280, owner 2026-12-28): "a switch on the Settings page that is off by default".
@pytest.mark.parametrize(
    ("line", "on"),
    [
        ("", False),
        ("app_tests_outside_sandbox = true", True),
        ("app_tests_outside_sandbox = false", False),
    ],
)
def test_the_app_test_switch_is_off_until_the_file_says_on(
    tmp_path: Path, line: str, on: bool
) -> None:
    found = load(tmp_path, development(f'work_dir = "{tmp_path}/w"\n{line}')).development
    assert found is not None
    assert found.app_tests_outside_sandbox is on
    assert found.swift_temp_folder is True


# Intent (MERIDIAN-158, owner 2026-12-29): one switch for Docker and local services, off by default.
@pytest.mark.parametrize(
    ("line", "on"),
    [("", False), ("local_services = true", True), ("local_services = false", False)],
)
def test_the_services_switch_is_off_until_the_file_says_on(
    tmp_path: Path, line: str, on: bool
) -> None:
    found = load(tmp_path, development(f'work_dir = "{tmp_path}/w"\n{line}')).development
    assert found is not None
    assert found.local_services is on
    assert found.app_tests_outside_sandbox is False


@pytest.mark.parametrize(
    ("text", "match"),
    [
        (development("parallel = 2"), r"\[development\] work_dir: a non-empty string"),
        (development('work_dir = "work"'), r"\[development\] work_dir: .* absolute"),
        (development('work_dir = "{tmp}/repo/w"'), r"\[development\] work_dir .*Git repository"),
        (development('work_dir = "{tmp}/w"\nparallel = 0'), r"\[development\] parallel"),
        (development('work_dir = "{tmp}/w"\nparallel = true'), r"\[development\] parallel"),
        (development('work_dir = "{tmp}/w"\nparallel = "none"'), r"\[development\] parallel"),
        (development('work_dir = "{tmp}/w"\nslots = 2'), r"\[development\]: unknown key 'slots'"),
        (
            development('work_dir = "{tmp}/w"\nswift_temp_folder = "no"'),
            r"\[development\] swift_temp_folder: true or false is required",
        ),
        (
            development('work_dir = "{tmp}/w"\napp_tests_outside_sandbox = "yes"'),
            r"\[development\] app_tests_outside_sandbox: true or false is required",
        ),
        (
            development('work_dir = "{tmp}/w"\napp_tests_outside_sandbox = 1'),
            r"\[development\] app_tests_outside_sandbox: true or false is required",
        ),
        (
            development('work_dir = "{tmp}/w"\nlocal_services = "yes"'),
            r"\[development\] local_services: true or false is required",
        ),
        (
            development('work_dir = "{tmp}/w"\nlocal_services = 1'),
            r"\[development\] local_services: true or false is required",
        ),
        (
            development('work_dir = "{tmp}/w"\nswift_temp_folder = 0'),
            r"\[development\] swift_temp_folder: true or false is required",
        ),
        (
            development('work_dir = "{tmp}/w"\nallowed_domains = "pypi.org"'),
            r"\[development\] allowed_domains: a list",
        ),
        (
            development('work_dir = "{tmp}/w"\nallowed_domains = [""]'),
            r"\[development\] allowed_domains: a list",
        ),
        (
            development('work_dir = "{tmp}/w"').replace('standard = "haiku"\n', ""),
            r"\[development.coder\] standard: a profile name",
        ),
        (
            CODERS + '[development]\nwork_dir = "{tmp}/w"\n',
            r"\[development.coder\]: a table",
        ),
        (
            development('work_dir = "{tmp}/w"', small="nobody"),
            r"\[development.coder\] small: unknown profile 'nobody'",
        ),
        (
            development('work_dir = "{tmp}/w"', complex="codex"),
            r"\[development.coder\] complex: .*codex.* claude",
        ),
        (
            development('work_dir = "{tmp}/w"', huge="haiku"),
            r"\[development.coder\]: unknown key 'huge'",
        ),
        ("development = 3\n" + CODERS, r"\[development\]: a table"),
    ],
)
def test_a_bad_development_table_refuses_the_start(tmp_path: Path, text: str, match: str) -> None:
    _repo(tmp_path)
    with pytest.raises(ConfigError, match=match):
        load(tmp_path, text.replace("{tmp}", str(tmp_path)))


# Intent (MERIDIAN-240): `[development.planted_bugs]` bounds the planted bugs of the gate.
def planted(table: str) -> str:
    return development('work_dir = "~/w"') + f"[development.planted_bugs]\n{table}\n"


def test_planted_bugs_have_defaults(tmp_path: Path) -> None:
    found = load(tmp_path, development('work_dir = "~/w"')).development
    assert found is not None
    assert found.planted_bugs == PlantedBugsSettings("important", 10, 100, 7)


def test_planted_bugs_take_their_own_values(tmp_path: Path) -> None:
    found = load(tmp_path, planted('severity = "nit"\nmax_minutes = 3')).development
    assert found is not None
    assert found.planted_bugs == PlantedBugsSettings("nit", 3, 100, 7)


@pytest.mark.parametrize(
    ("table", "key"),
    [
        ("max_bug = 1", "unknown key 'max_bug'"),
        ('severity = "high"', "severity"),
        ("max_bugs = 0", "max_bugs"),
        ("max_minutes = true", "max_minutes"),
        ('max_findings_per_file = "7"', "max_findings_per_file"),
    ],
)
def test_a_bad_planted_bugs_table_refuses_the_start(tmp_path: Path, table: str, key: str) -> None:
    with pytest.raises(ConfigError, match=rf"\[development.planted_bugs\].*{key}"):
        load(tmp_path, planted(table))


def test_planted_bugs_must_be_a_table(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"\[development.planted_bugs\]: a table"):
        load(tmp_path, development('work_dir = "~/w"\nplanted_bugs = 3'))
