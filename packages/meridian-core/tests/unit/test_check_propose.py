"""The check-propose turn (MERIDIAN-151): one session with no tools and no web proposes the
check command and the start command of a repo from its files; one repair turn for a command of
several lines."""

import asyncio
from dataclasses import dataclass, field
from typing import Any

import pytest

from meridian.application.assistants import check_propose
from meridian.application.assistants.check_propose import CheckProposer
from meridian.application.assistants.engine import EngineTool, EngineTurn, WebScope
from meridian.application.assistants.prompts import ste_system
from meridian.application.ports import RepoRow

REPO = RepoRow(
    id=None,  # type: ignore[arg-type]
    name="shop",
    url="https://user:secret@github.com/acme/shop",
    branch="main",
    issues_url=None,
)
FILES = [
    ("Makefile", "test:\n\tpytest $(ARGS) $$HOME ${x}\n"),
    (".github/workflows/ci.yml", "on: x"),
]


def output(command: str = "make test", **over: object) -> dict[str, object]:
    out = {"command": command, "start_command": "", "has_ci": True, "why": ["Makefile"]}
    return out | {"unsure": []} | over


def ok(out: dict[str, object]) -> EngineTurn:
    return EngineTurn(ok=True, structured_output=out, reason=None, usage={"tokens": 1})


@dataclass
class Session:
    script: list[Any]
    prompts: list[str] = field(default_factory=list)
    closed: bool = False
    tool_limit_reached: bool = False

    async def turn(self, prompt: str) -> EngineTurn:
        self.prompts.append(prompt)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if step == "hang":
            await asyncio.sleep(10)
        return step

    async def close(self) -> None:
        self.closed = True


@dataclass
class Engine:
    script: list[Any]
    opened: list[dict[str, Any]] = field(default_factory=list)
    session: Session | None = None

    async def open_session(
        self,
        *,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        tools: tuple[EngineTool, ...] = (),
        verb: str | None = None,
        web: WebScope | None = None,
    ) -> Session:
        self.opened.append(
            {"system": system_prompt, "schema": output_schema, "tools": tools, "verb": verb}
            | {"web": web}
        )
        self.session = Session(self.script)
        return self.session


async def test_the_session_has_no_tools_no_web_and_the_prompt_holds_the_files() -> None:
    engine = Engine([ok(output())])
    result = await CheckProposer(engine)(REPO, FILES)  # type: ignore[arg-type]

    (opened,) = engine.opened
    assert opened["verb"] == "check-propose" and opened["tools"] == () and opened["web"] is None
    assert opened["system"].startswith(ste_system())
    keys = {"command", "start_command", "has_ci", "why", "unsure"}
    assert set(opened["schema"]["properties"]) == set(opened["schema"]["required"]) == keys
    assert engine.session is not None and engine.session.closed
    (prompt,) = engine.session.prompts
    assert "shop" in prompt and "github.com/acme/shop" in prompt and "main" in prompt
    assert "secret" not in prompt
    # a `$` in a file text stays as it is: it is no field of the template
    assert ".github/workflows/ci.yml" in prompt and "Makefile" in prompt
    assert FILES[0][1] in prompt and "on: x" in prompt
    assert result == output()


@pytest.mark.parametrize("key", ["command", "start_command"])
async def test_a_command_is_stripped_and_a_blank_one_is_empty(key: str) -> None:
    for given, kept in (("  make it \n", "make it"), (" \n ", "")):
        engine = Engine([ok(output(**{key: given}))])
        assert (await CheckProposer(engine)(REPO, FILES))[key] == kept  # type: ignore[arg-type]


BOTH = [
    ({"command": "a\nb"}, "the check command"),
    ({"start_command": "a\nb"}, "the start command"),
    ({"command": "a\nb", "start_command": "c\nd"}, "the check command and the start command"),
]


@pytest.mark.parametrize(("wrong", "named"), BOTH)
async def test_a_command_of_two_lines_gets_one_repair_turn_that_names_it(
    wrong: dict[str, str], named: str
) -> None:
    engine = Engine([ok(output(**wrong)), ok(output("a && b", start_command="c && d"))])
    result = await CheckProposer(engine)(REPO, FILES)  # type: ignore[arg-type]
    assert (result["command"], result["start_command"]) == ("a && b", "c && d")
    assert engine.session is not None and len(engine.session.prompts) == 2
    asked = f"You gave more than one line for {named}. Give one shell line for each command."
    assert engine.session.prompts[1].startswith(asked) and engine.session.closed


@pytest.mark.parametrize(("wrong", "named"), BOTH)
async def test_a_second_command_of_two_lines_raises(wrong: dict[str, str], named: str) -> None:
    engine = Engine([ok(output(**wrong)), ok(output(**wrong))])
    with pytest.raises(ValueError, match=f"^the agent gave more than one line for {named}$"):
        await CheckProposer(engine)(REPO, FILES)  # type: ignore[arg-type]
    assert engine.session is not None and engine.session.closed


async def test_a_turn_with_no_output_gets_one_repair_turn_then_raises() -> None:
    bad = EngineTurn(ok=False, structured_output=None, reason="refused", usage={})
    engine = Engine([bad, bad])
    with pytest.raises(ValueError, match="refused"):
        await CheckProposer(engine)(REPO, FILES)  # type: ignore[arg-type]
    assert engine.session is not None and len(engine.session.prompts) == 2
    assert engine.session.closed


async def test_a_lost_session_raises_at_once_with_the_reason() -> None:
    lost = EngineTurn(
        ok=False, structured_output=None, reason="start a new session", usage={}, session_lost=True
    )
    engine = Engine([lost, ok(output())])
    with pytest.raises(ValueError, match="start a new session"):
        await CheckProposer(engine)(REPO, FILES)  # type: ignore[arg-type]
    assert engine.session is not None and len(engine.session.prompts) == 1
    assert engine.session.closed


async def test_a_turn_that_raises_closes_the_session() -> None:
    engine = Engine([RuntimeError("engine down")])
    with pytest.raises(RuntimeError, match="engine down"):
        await CheckProposer(engine)(REPO, FILES)  # type: ignore[arg-type]
    assert engine.session is not None and engine.session.closed


async def test_a_file_with_a_backtick_fence_cannot_close_its_own_fence() -> None:
    text = "intro\n```bash\nmake test\n```\n"
    engine = Engine([ok(output())])
    await CheckProposer(engine)(REPO, [("README.md", text)])  # type: ignore[arg-type]
    assert engine.session is not None
    (prompt,) = engine.session.prompts
    assert f"````\n{text}\n````" in prompt


async def test_the_time_cap_raises_and_the_session_is_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(check_propose, "TIME_CAP_SECONDS", 0.05)
    engine = Engine(["hang"])
    with pytest.raises(TimeoutError):
        await CheckProposer(engine)(REPO, FILES)  # type: ignore[arg-type]
    assert engine.session is not None and engine.session.closed
