"""The `[[trackers]]` tables of `meridian.toml` (MERIDIAN-145, Task 1)."""

import sys
from pathlib import Path

import pytest

from meridian.adapters.cli.config import ConfigError, MeridianConfig, parse_config


def parse(tmp_path: Path, extra: str, resolve: bool = True) -> MeridianConfig:
    return parse_config(
        'dsn = "postgresql://localhost/meridian"\noperator = "human:yining"\n'
        f'scratch_dir = "{tmp_path / "scratch"}"\n'
        '[agents.profiles.sonnet]\nbackend = "claude"\nmodel = "claude-sonnet-5-5"\n'
        f'[agents.verbs]\ndefault = "sonnet"\n{extra}',
        "t",
        resolve_tokens=resolve,
    )


def token(tmp_path: Path, text: str = "secret-token\n") -> str:
    path = tmp_path / "token"
    path.write_text(text, encoding="utf-8")
    return str(path)


def entry(host: str, kind: str, rest: str) -> str:
    return f'[[trackers]]\nhost = "{host}"\nkind = "{kind}"\n{rest}\n'


def test_no_trackers_by_default(tmp_path: Path) -> None:
    assert parse(tmp_path, "").trackers == {}


def test_a_plane_and_a_github_entry_parse(tmp_path: Path) -> None:
    path = token(tmp_path)
    got = parse(
        tmp_path,
        entry("app.plane.so", "plane", f'token_file = "{path}"')
        + entry("github.com", "github", f'token_file = "{path}"'),
    ).trackers
    assert set(got) == {"app.plane.so", "github.com"}
    assert (got["app.plane.so"].system.kind, got["app.plane.so"].token) == ("plane", "secret-token")
    assert got["app.plane.so"].api_url == "https://api.plane.so"
    assert got["github.com"].api_url == "https://api.github.com"


def test_the_api_url_defaults_and_override(tmp_path: Path) -> None:
    path = token(tmp_path)
    got = parse(
        tmp_path,
        entry("plane.corp.example", "plane", f'token_file = "{path}"')
        + entry("ghe.corp.example", "github", f'token_file = "{path}"\napi_url = "https://x/api"'),
    ).trackers
    assert got["plane.corp.example"].api_url == "https://plane.corp.example"
    assert got["ghe.corp.example"].api_url == "https://x/api"


def test_a_missing_or_empty_token_file_names_the_host(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="github.com.*cannot read"):
        parse(tmp_path, entry("github.com", "github", f'token_file = "{tmp_path}/none"'))
    with pytest.raises(ConfigError, match="github.com.*empty"):
        parse(tmp_path, entry("github.com", "github", f'token_file = "{token(tmp_path, " \n")}"'))


def test_the_config_names_the_secret_files_that_it_read(tmp_path: Path) -> None:
    path, key = token(tmp_path), tmp_path / "key"
    key.write_text("k\n", encoding="utf-8")
    config = parse(
        tmp_path,
        entry("github.com", "github", f'token_file = "{path}"')
        + entry("app.plane.so", "plane", f'token_command = ["{sys.executable}", "-c", "print(1)"]')
        + f'[agents.profiles.l]\nbackend = "langchain"\nmodel = "m"\napi_key_file = "{key}"\n',
    )
    assert config.secret_files == (key, Path(path))


def test_a_token_command_gives_the_token(tmp_path: Path) -> None:
    cmd = f'["{sys.executable}", "-c", "print(\'tok-1\')"]'
    got = parse(tmp_path, entry("github.com", "github", f"token_command = {cmd}")).trackers
    assert got["github.com"].token == "tok-1"


def test_a_failed_or_empty_token_command_names_the_host_only(tmp_path: Path) -> None:
    bad = f'["{sys.executable}", "-c", "import sys; print(\'leak-me\'); sys.exit(3)"]'
    with pytest.raises(ConfigError, match="github.com.*3") as error:
        parse(tmp_path, entry("github.com", "github", f"token_command = {bad}"))
    assert "leak-me" not in str(error.value)
    empty = f'["{sys.executable}", "-c", "pass"]'
    with pytest.raises(ConfigError, match="github.com.*empty"):
        parse(tmp_path, entry("github.com", "github", f"token_command = {empty}"))
    with pytest.raises(ConfigError, match="github.com.*cannot run"):
        parse(tmp_path, entry("github.com", "github", 'token_command = ["/no/such/cmd"]'))


def test_exactly_one_token_source(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="token_file or token_command"):
        parse(tmp_path, entry("github.com", "github", ""))
    both = f'token_file = "{token(tmp_path)}"\ntoken_command = ["x"]'
    with pytest.raises(ConfigError, match="token_file or token_command"):
        parse(tmp_path, entry("github.com", "github", both))


def test_a_bad_entry_is_refused(tmp_path: Path) -> None:
    path = f'token_file = "{token(tmp_path)}"'
    with pytest.raises(ConfigError, match="kind"):
        parse(tmp_path, entry("x.example", "jira", path))
    with pytest.raises(ConfigError, match="unknown key 'y'"):
        parse(tmp_path, entry("x.example", "plane", path + "\ny = 1"))
    with pytest.raises(ConfigError, match="host"):
        parse(tmp_path, f'[[trackers]]\nkind = "plane"\n{path}\n')
    both = entry("x.example", "plane", path) * 2
    with pytest.raises(ConfigError, match="twice"):
        parse(tmp_path, both)


@pytest.mark.parametrize("kind", ['"jira"', '["plane"]'])
def test_an_unknown_kind_names_the_known_ones(tmp_path: Path, kind: str) -> None:
    text = f'[[trackers]]\nhost = "x.example"\nkind = {kind}\ntoken_file = "{token(tmp_path)}"\n'
    with pytest.raises(ConfigError, match="x.example kind: plane or github is required$"):
        parse(tmp_path, text)


def test_the_token_is_not_in_the_repr(tmp_path: Path) -> None:
    got = parse(tmp_path, entry("github.com", "github", f'token_file = "{token(tmp_path)}"'))
    assert "secret-token" not in repr(got)


def test_a_timeout_names_the_host_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("meridian.adapters.cli.config.TOKEN_COMMAND_SECONDS", 0.2)
    slow = f'["{sys.executable}", "-c", "import time; time.sleep(5)"]'
    with pytest.raises(ConfigError, match="github.com.*TimeoutExpired") as error:
        parse(tmp_path, entry("github.com", "github", f"token_command = {slow}"))
    assert str(slow) not in str(error.value)


def test_a_parse_without_resolving_does_not_run_the_command(tmp_path: Path) -> None:
    counter = tmp_path / "count"
    code = f"open({str(counter)!r}, 'a').write('x'); print('tok')"
    cmd = f'["{sys.executable}", "-c", "{code}"]'
    extra = entry("github.com", "github", f"token_command = {cmd}")
    assert parse(tmp_path, extra, resolve=False).trackers["github.com"].token == ""
    assert not counter.exists()
    assert parse(tmp_path, extra).trackers["github.com"].token == "tok"
    assert counter.read_text() == "x"
