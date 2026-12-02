"""`meridian.toml` loading (journey slice 1, Task 7)."""

from pathlib import Path

import pytest

from meridian.adapters.cli.config import (
    RUN_VERBS,
    SESSION_VERBS,
    VERB_TYPES,
    ConfigError,
    MeridianConfig,
    load_config,
)
from meridian.application.assistants.budget import (
    DEFAULT_PROMPT_CHARS,
    DEFAULT_READ_CHARS,
    Limits,
)
from meridian.application.assistants.engine import AgentProfile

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
            for verb in RUN_VERBS | {"default"}
        },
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


def test_web_lookups_is_off_unless_true(tmp_path: Path) -> None:
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    assert load(tmp_path, one).web_lookups is False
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
    """`rate` is a session verb of the review run (rating-pass §3.1): a profile, no limits."""
    cfg = load(tmp_path, TWO + '[agents.verbs]\ndefault = "sonnet"\nrate = "codex"\n')
    assert cfg.verbs["rate"] == "codex"
    assert "rate" not in cfg.limits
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
    assert "explain" not in cfg.limits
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
    assert "complete" not in cfg.limits
    with pytest.raises(ConfigError, match=r"\[agents\.verbs\.complete\]: complete is a profile"):
        load(
            tmp_path,
            TWO
            + '[agents.verbs]\ndefault = "sonnet"\n[agents.verbs.complete]\nprofile = "codex"\n',
        )


def test_owner_brief_pass_defaults_to_true_and_reads_false(tmp_path: Path) -> None:
    """On by default since the owner's reading test (owner-brief §3.7); `false` turns it off."""
    one = '[agents.profiles.only]\nbackend = "codex"\nmodel = "m"\n'
    assert load(tmp_path, one).owner_brief_pass is True
    assert load(tmp_path, "[agents]\nowner_brief_pass = false\n" + one).owner_brief_pass is False
    with pytest.raises(ConfigError, match=r"\[agents\] owner_brief_pass"):
        load(tmp_path, '[agents]\nowner_brief_pass = "yes"\n' + one)


def test_owner_brief_takes_a_profile_name_but_no_table(tmp_path: Path) -> None:
    """`owner_brief` is a session verb of the review run (owner-brief §3.1): a profile only."""
    cfg = load(tmp_path, TWO + '[agents.verbs]\ndefault = "sonnet"\nowner_brief = "codex"\n')
    assert cfg.verbs["owner_brief"] == "codex"
    assert "owner_brief" not in cfg.limits


def test_each_verb_has_an_agent_type() -> None:
    assert VERB_TYPES.keys() == RUN_VERBS | SESSION_VERBS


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
        "review": "codex", "consistency": "codex", "rate": "codex", "complete": "codex",
        "executor": "codex",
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
        f'[agents.types.{kind}]\nprofile = "codex"\n' for kind in sorted(set(VERB_TYPES.values()))
    )
    with pytest.raises(ConfigError, match="default is required"):
        load(tmp_path, TWO + types)
