"""The describe run against the real scratch store and real Git sources, with the scripted
fake engine (TDD slice 1, Task 5): the read tools, the note, the evidence check through the
repair loop, the tool-limit finding and the time cap."""

import asyncio
import logging
import subprocess
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from test_draft_runner import FakeEngine, FakeSession, prompts_used
from test_frd import change
from test_revise_runner import turn
from test_store_parent_state import ratified_frd

from meridian.adapters.store import MeridianStore
from meridian.application.assistants import runner as runner_module
from meridian.application.assistants import sessions as sessions_module
from meridian.application.assistants.actions.content import DESCRIBE_SECTION
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import EngineCapabilities, EngineTool, EngineTurn
from meridian.application.assistants.prompts import open_prompt_record, ste_system
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.sources import normalize_remote
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import operator

TOOL_LIMIT = (
    "The tool limit was reached before the agent read all the files it asked for. "
    "Run Describe again, or add the missing entries by hand."
)


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def repo(root: Path, files: dict[str, str]) -> str:
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    for name, text in files.items():
        (root / name).write_text(text)
    if files:
        git(root, "add", *files)
        git(root, "commit", "-qm", "first")
        origin = root.with_name(root.name + ".git")  # the remote the run reads at origin/main
        git(root, "init", "-q", "--bare", str(origin))
        git(root, "remote", "add", "origin", str(origin))
        git(root, "push", "-q", "origin", "main")
        return git(root, "rev-parse", "HEAD")
    return ""


@pytest.fixture
def sources(tmp_path: Path) -> dict[str, tuple[Path, str]]:
    """Two sources, each with its commit; `app` has app.py and db.py."""
    app = repo(tmp_path / "app", {"app.py": "app = FastAPI()\n", "db.py": "connect()\n"})
    lib = repo(tmp_path / "lib", {"lib.py": "def helper(): ...\n"})
    return {"app": (tmp_path / "app", app), "lib": (tmp_path / "lib", lib)}


def runner(
    service: AuthoringService,
    fake: FakeEngine,
    sources: dict[str, Any],
    limits: dict[str, Limits] | None = None,
) -> DraftRunner:
    return DraftRunner(
        service,
        load_declaration(),
        fake,
        {name: path for name, (path, _) in sources.items()},
        settings=RunnerSettings(
            limits=limits or {},
            consistency_pass=False,  # its own tests: consistency-pass §8
        ),
    )


async def tdd(service: AuthoringService, store: MeridianStore) -> UUID:
    _, frd_id = await ratified_frd(service, store)
    return (await service.start_child(frd_id, operator())).id


def cite(sources: dict[str, Any], path: str, name: str = "app") -> str:
    """The Git cite of `path` in source `name` at its commit: its remote is the bare origin."""
    root, commit = sources[name]
    return f"{normalize_remote(str(root.with_name(root.name + '.git')))}@{commit}:{path}"


def entry(evidence: list[str]) -> dict[str, object]:
    item = {
        "entity": "#app",
        "kind": "component",
        "description": "A FastAPI service.",
        "as_of": "2026-11-17",
        "evidence": evidence,
    }
    return change(DESCRIBE_SECTION, item)


def answer(*changes: dict[str, object]) -> EngineTurn:
    return turn(
        {
            "suggestions": [{"reason": "The current architecture.", "changes": list(changes)}],
            "review_items": [],
        }
    )


def reading(path: str, then: EngineTurn, *, limit: bool = False) -> Any:
    """A step that reads `path` of source `app` through the recorded tool, then answers."""

    async def step(session: FakeSession) -> EngineTurn:
        tools = {t.name: t for t in session.tools}
        await tools["read_file"].handler(source="app", path=path)
        session.tool_limit_reached = limit
        return then

    return step


async def test_describe_passes_the_three_tools_and_the_note_names_each_source_at_its_commit(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(runner_module, "_today", lambda: "2031-02-03")
    doc_id = await tdd(service, meridian_store)
    commit = sources["app"][1]
    fake = FakeEngine([reading("app.py", answer(entry([cite(sources, "app.py")])))])
    describes = runner(service, fake, sources)
    assert describes.source_names == ["app", "lib"]

    run = await describes.start_describe(doc_id, ["lib", "app"])
    await describes.wait_idle()

    done = await service.get_run(run.id)
    assert (done.verb, done.state, done.attempts) == ("describe", "succeeded", 1)
    used = await prompts_used(service, run.id)
    assert {"ste.md", "revise-system.md", "revise.md", "describe.md"} <= used
    ((_, system, _, session),) = fake.sessions
    assert system.removeprefix(ste_system() + "\n\n").startswith(
        "You are writing a Technical Design Document."
    )
    assert [t.name for t in session.tools] == ["list_files", "read_file", "search", "read_items"]
    (prompt,) = session.prompts
    note = prompt.split("# The owner's note")[1]
    assert f"app@{commit}" in note and f"lib@{sources['lib'][1]}" in note
    assert "none" in note.split("Current State")[1]
    assert "component" in note and "boundary-property" in note
    assert "`as_of` the date 2031-02-03." in note
    assert "# The parent document" in prompt
    assert session.closed
    [waiting] = [s for s in await service.suggestions(doc_id) if s.row.state == "waiting"]
    assert waiting.row.changes[0]["section"] == DESCRIBE_SECTION


async def test_describe_refuses_no_source_an_unknown_source_and_a_prd(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
    tmp_path: Path,
):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    doc_id = (await service.start_child(frd_id, operator())).id
    repo(tmp_path / "empty", {})
    describes = runner(service, FakeEngine([]), {**sources, "empty": (tmp_path / "empty", "")})

    with pytest.raises(ValueError, match="^Choose at least one source$"):
        await describes.start_describe(doc_id, [])
    with pytest.raises(ValueError, match="^unknown source 'nope'$"):
        await describes.start_describe(doc_id, ["app", "nope"])
    with pytest.raises(
        ValueError, match="^Only a document with a Current Architecture section can be described$"
    ):
        await describes.start_describe(prd_id, ["app"])
    with pytest.raises(ValueError, match="^source 'empty' has no origin remote or no origin/main$"):
        await describes.start_describe(doc_id, ["empty"])
    assert await service.runs_for(doc_id) == []
    assert "describe" not in [r.verb for r in await service.runs_for(prd_id)]


async def test_an_entry_citing_an_unread_file_is_repaired_then_accepted(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id = await tdd(service, meridian_store)
    cited = [cite(sources, "db.py")]
    fake = FakeEngine([answer(entry(cited)), reading("db.py", answer(entry(cited)))])
    describes = runner(service, fake, sources)

    run = await describes.start_describe(doc_id, ["app"])
    await describes.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    ((_, _, _, session),) = fake.sessions
    assert "evidence-unread" in session.prompts[1]
    waiting = [s for s in await service.suggestions(doc_id) if s.row.state == "waiting"]
    assert len(waiting) == 1


async def test_a_change_outside_current_architecture_is_repaired(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id = await tdd(service, meridian_store)
    good = entry([cite(sources, "app.py")])
    outside = change("components", {"name": "x", "op": "add", "responsibility": "y"})
    fake = FakeEngine([reading("app.py", answer(good, outside)), answer(good)])
    describes = runner(service, fake, sources)

    run = await describes.start_describe(doc_id, ["app"])
    await describes.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    ((_, _, _, session),) = fake.sessions
    assert "describe-scope" in session.prompts[1]


async def test_tool_limit_adds_the_verbatim_finding(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id = await tdd(service, meridian_store)
    good = entry([cite(sources, "app.py")])
    fake = FakeEngine([reading("app.py", answer(good), limit=True)])
    describes = runner(service, fake, sources)

    run = await describes.start_describe(doc_id, ["app"])
    await describes.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    [thread] = await service.threads(doc_id)
    assert (thread.kind, thread.class_, thread.severity) == ("finding", "missing", "advisory")
    header = (await meridian_store.latest_revision(doc_id)).content["section_headers"]  # type: ignore[union-attr]
    assert thread.block_id == header[DESCRIBE_SECTION]
    [message] = await service.thread_messages(doc_id)
    assert message.body == TOOL_LIMIT


async def test_the_time_cap_fails_the_run(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
):
    doc_id = await tdd(service, meridian_store)
    fake = FakeEngine([answer()], gate=asyncio.Event())  # the turn never ends
    describes = runner(service, fake, sources, {"describe": Limits(time_cap_seconds=0.05)})

    with caplog.at_level(logging.WARNING, logger="meridian.application.assistants.sessions"):
        run = await describes.start_describe(doc_id, ["app"])
        await describes.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "failed"
    assert done.reason == "The describe stopped at its time cap of 0.05 seconds"
    assert any(
        "turn failed" in m and str(run.id) in m and "kind=time-cap" in m
        for m in (r.getMessage() for r in caplog.records)
    )
    ((_, _, _, session),) = fake.sessions
    assert session.closed


async def test_a_tdd_revise_run_reads_every_source_and_its_entries_need_evidence(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
    tmp_path: Path,
):
    doc_id = await tdd(service, meridian_store)
    repo(tmp_path / "empty", {})
    cited = [cite(sources, "db.py")]
    fake = FakeEngine([answer(entry(cited)), reading("db.py", answer(entry(cited)))])
    revises = runner(service, fake, {**sources, "empty": (tmp_path / "empty", "")})

    run = await revises.start_revise(doc_id, "Add the database.")
    await revises.wait_idle()

    done = await service.get_run(run.id)
    assert (done.verb, done.state, done.attempts) == ("revise", "succeeded", 2)
    ((_, _, _, session),) = fake.sessions
    assert [t.name for t in session.tools] == ["list_files", "read_file", "search", "read_items"]
    assert f"app@{sources['app'][1]}" in session.prompts[0]
    assert f"lib@{sources['lib'][1]}" in session.prompts[0]
    assert "empty" in session.prompts[0].split("# The source repositories")[1]
    assert "evidence-unread" in session.prompts[1]


async def test_a_tdd_review_run_reads_the_sources_and_reports_the_tool_limit(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id = await tdd(service, meridian_store)
    await service.request_review(doc_id, operator())
    output = {"new_items": [], "replies": [], "answered": [], "judgements": []}
    fake = FakeEngine([reading("app.py", turn(output), limit=True)])
    reviews = runner(service, fake, sources)
    chains = RunCoordinator(reviews)

    run = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    ((_, _, _, session),) = fake.sessions
    assert [t.name for t in session.tools] == ["list_files", "read_file", "search", "read_items"]
    assert "Check the entries of the Current Architecture section" in session.prompts[0]
    [message] = await service.thread_messages(doc_id)
    assert message.body == TOOL_LIMIT


async def test_a_review_whose_read_budget_is_reached_reports_the_tool_limit(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id = await tdd(service, meridian_store)
    await service.request_review(doc_id, operator())
    output = {"new_items": [], "replies": [], "answered": [], "judgements": []}
    fake = FakeEngine([reading("app.py", turn(output))])  # the session's own limit stays off
    paths = {name: path for name, (path, _) in sources.items()}
    reviews = DraftRunner(
        service, load_declaration(), fake, paths, settings=RunnerSettings(read_chars=5)
    )
    chains = RunCoordinator(reviews)

    run = await chains.start_review(doc_id)
    await chains.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    [message] = await service.thread_messages(doc_id)
    assert message.body == TOOL_LIMIT


async def test_attempts_gives_the_session_the_extra_tools(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd(service, meridian_store)
    fake = FakeEngine([turn({})])
    draft = runner(service, fake, {})
    run = await service.start_run(doc_id, "revise", None)
    extra = EngineTool("extra", "d", {}, lambda **_: asyncio.sleep(0, ""))

    async def first() -> Any:
        return "go", sessions_module._Verb("s", {}, str, lambda findings: "")

    async def submit(output: Any, attempt: int, usage: Any, session: Any) -> None:
        await service.succeed_run(run.id, doc_id, attempt, usage)

    open_prompt_record()
    await draft._sessions.attempts(run, first, submit, extra_tools=(extra,))

    ((_, _, _, session),) = fake.sessions
    assert list(session.tools) == [extra]


async def test_prd_and_frd_runs_get_no_tools(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    prd_id, frd_id = await ratified_frd(service, meridian_store)
    await service.request_review(frd_id, operator())
    empty = turn({"suggestions": [], "review_items": []})
    output = {"new_items": [], "replies": [], "answered": [], "judgements": []}
    fake = FakeEngine([empty, empty, turn(output)])
    runs = runner(service, fake, sources)
    chains = RunCoordinator(runs)

    for start in (
        runs.start_revise(prd_id, "Tidy it."),
        runs.start_revise(frd_id, "Tidy it."),
        chains.start_review(frd_id),
    ):
        await start
        await chains.wait_idle()

    assert [s.tools for _, _, _, s in fake.sessions] == [(), (), ()]
    assert all("# The source repositories" not in s.prompts[0] for *_, s in fake.sessions)


async def test_a_tdd_run_without_sources_refuses_an_agent_entry(
    service: AuthoringService, meridian_store: MeridianStore
):
    doc_id = await tdd(service, meridian_store)
    nothing = turn({"suggestions": [], "review_items": []})
    fake = FakeEngine([answer(entry(["app@abc:app.py"])), nothing])
    revises = runner(service, fake, {})

    run = await revises.start_revise(doc_id, "Add the app.")
    await revises.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.reason) == ("succeeded", None)
    ((_, _, _, session),) = fake.sessions
    assert [t.name for t in session.tools] == ["read_items"]  # every design-stream run
    assert "cannot read the code" in session.prompts[0]
    assert (
        "no-sources — current-architecture/#1/evidence — Current Architecture changes only"
        " through a run that reads the sources, or by hand"
    ) in session.prompts[1]


async def test_an_options_run_with_a_bad_marker_gets_a_repair_turn(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    from test_options_runner import OPTIONS, fields

    doc_id = await tdd(service, meridian_store)

    def options(risks: str) -> EngineTurn:
        return answer(
            *(
                change(OPTIONS, {"label": label, **fields(f"Option {label}"), "risks": risks})
                for label in "ABC"
            )
        )

    bad = options("The gateway is shared [evidence: app@abc:app.py].")
    good = options(f"The gateway is shared [evidence: {cite(sources, 'app.py')}#L1].")
    fake = FakeEngine([reading("app.py", bad), good])
    runs = runner(service, fake, sources)
    await service.research.skip_research(doc_id, "Not what this test checks.", operator())

    run = await runs.start_options(doc_id)
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 2)
    ((_, _, _, session),) = fake.sessions
    assert (
        "evidence-form — solution-options/A/risks — app@abc:app.py is not an evidence cite"
        in (session.prompts[1])
    )


async def test_an_answer_run_that_keeps_a_stored_marker_reads_nothing_and_saves(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    from test_options_runner import add

    from meridian.application.identity import agent
    from meridian.domain.docmodel import ReviewItem

    doc_id = await tdd(service, meridian_store)
    old_form = f"app@{sources['app'][1]}:app.py"  # stored before the new form
    marker = f"[evidence: {cite(sources, 'db.py')}#L1]"
    stored = {**entry([old_form])["item"], "description": f"Connects once {marker}."}  # type: ignore[dict-item]
    await add(service, meridian_store, doc_id, DESCRIBE_SECTION, stored)
    latest = await meridian_store.latest_revision(doc_id)
    [saved] = latest.content["structured"][DESCRIBE_SECTION]  # type: ignore[union-attr]
    (q,) = await service.raise_items(
        doc_id,
        [ReviewItem(kind="question", rating="blocking", section=DESCRIBE_SECTION, note="Q?")],
        agent(),
    )
    replace = {
        "section": DESCRIBE_SECTION,
        "action": "replace",
        "block_id": saved["block_id"],
        "after": None,
        "item": {**stored, "as_of": "2026-11-26", "description": f"Connects at start {marker}."},
    }
    fake = FakeEngine([answer(replace)])  # no tool call: the run reads no file
    runs = runner(service, fake, sources)

    await service.reply(q.id, "Keep the marker.", operator())  # an answer run needs one
    run = await runs.start_answer(q.id)
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert (done.state, done.attempts) == ("succeeded", 1)


async def test_a_describe_run_with_no_time_cap_sets_no_timeout(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(runner_module, "_today", lambda: "2031-02-03")
    delays: list[float | None] = []
    timeout = asyncio.timeout
    monkeypatch.setattr(
        runner_module.asyncio, "timeout", lambda delay: (delays.append(delay), timeout(delay))[1]
    )
    doc_id = await tdd(service, meridian_store)
    fake = FakeEngine([reading("app.py", answer(entry([cite(sources, "app.py")])))])
    describes = runner(service, fake, sources, {"describe": Limits(time_cap_seconds=None)})

    run = await describes.start_describe(doc_id, ["app"])
    await describes.wait_idle()

    assert delays == [None]
    assert (await service.get_run(run.id)).state == "succeeded"


async def test_a_describe_run_gets_no_web(
    service: AuthoringService, meridian_store: MeridianStore, sources: dict[str, Any]
):
    doc_id = await tdd(service, meridian_store)
    fake = FakeEngine(
        [reading("app.py", answer(entry([cite(sources, "app.py")])))],
        caps=EngineCapabilities(web_search="gated", fetch_url="gated"),
    )
    paths = {name: path for name, (path, _) in sources.items()}
    runs = DraftRunner(
        service, load_declaration(), fake, paths, settings=RunnerSettings(web_lookups=True)
    )
    await runs.start_describe(doc_id, ["app"])
    await runs.wait_idle()
    assert (fake.verbs, fake.webs) == (["describe"], [None])
