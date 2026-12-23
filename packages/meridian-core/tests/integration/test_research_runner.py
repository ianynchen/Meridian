"""The research run of a TDD against the real scratch store and real Git sources, with a fake
engine that answers each subject (docs/components/research.md §4.3 to §4.5): one session for
each subject, the checks and the one repair turn of each session, the join, the store by
code, and Describe after it."""

# ruff: noqa: F811 (a test names the fixture that it imports)

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from binnacle_core import Binnacle
from test_decisions_runner import ratified_tdd
from test_describe_runner import answer, cite, entry, sources, tdd  # noqa: F401 (fixtures)
from test_draft_runner import prompts_used
from test_review_decisions import record
from test_revise_runner import turn

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.budget import Limits
from meridian.application.assistants.coordinator import RunCoordinator
from meridian.application.assistants.engine import (
    SEARCH_ONLY,
    EngineCapabilities,
    EngineTool,
    EngineTurn,
    WebScope,
)
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.reads import DocumentReads
from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.for_run import RunDecisions
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.docmodel import load_declaration
from meridian.application.domains.service import DomainsService
from meridian.application.identity import engine as engine_actor
from meridian.application.identity import operator
from meridian.application.sweep import DecisionSweep
from meridian.application.systems.service import SystemsService
from meridian.domain.authoring import StoredContent

PAGE = "https://docs.example.com/queue"
TEXT = "The method push_all is deprecated since 4.0. Use push_many."
WEB = EngineCapabilities(web_search="gated", fetch_url="gated")


def claim(
    text: str = "push_all is deprecated since version 4.0.", **over: object
) -> dict[str, Any]:
    base = {"claim": text, "status": "cited", "evidence": [], "url": PAGE,
            "quote": "push_all is deprecated since 4.0", "inference": "", "use": "Use push_many."}  # fmt: skip
    return base | over


def nothing(looked_for: str = "Looked for known faults of queues.") -> dict[str, Any]:
    return claim(looked_for, status="nothing-found", url="", quote="", use="")


def found(
    *claims: dict[str, Any], ask: Sequence[dict[str, str]] = (), gaps: Sequence[str] = ()
) -> EngineTurn:
    return turn(
        {
            "questions": [{"question": "Which queue calls are current?", "decision": "The queue"}],
            "claims": list(claims),
            "open_questions": list(ask),
            "gaps": list(gaps),
        }
    )


def joined(
    questions: Sequence[list[int]] = (), conflicts: Sequence[dict[str, object]] = ()
) -> EngineTurn:
    """An answer of the join session."""
    return turn({"same_questions": list(questions), "conflicts": list(conflicts)})


@dataclass
class SubjectSession:
    steps: dict[str, list[Any]]
    tools: Sequence[EngineTool]
    opened: dict[str, str]
    quiet: frozenset[str] = frozenset()
    subject: str = ""
    prompts: list[str] = field(default_factory=list)
    closed: bool = False
    tool_limit_reached: bool = False

    async def turn(self, prompt: str) -> EngineTurn:
        if not self.prompts:  # the first prompt names the one subject of the session
            # (the Describe run names none)
            self.subject = "".join(re.findall(r"^# Your subject: (\S+)$", prompt, re.MULTILINE))
            if prompt.startswith("# The research to join"):
                self.subject = "join"
        self.prompts.append(prompt)
        if self.subject == "join" and not self.steps.get("join"):
            return joined()  # a test that does not look at the join finds nothing to join
        step = self.steps[self.subject].pop(0)
        if callable(step):
            step = await step(self)
        if isinstance(step, Exception):
            raise step
        return step

    async def web_calls(self) -> list[str]:
        if self.subject in self.quiet:
            return []
        return [f"{self.subject} queue", *self.opened]

    async def pages(self) -> dict[str, str]:
        return self.opened

    async def close(self) -> None:
        self.closed = True


@dataclass
class SubjectEngine:
    """Each session plays the steps of its subject; `pages` is what a session opened."""

    steps: dict[str, list[Any]]
    caps: EngineCapabilities = WEB
    pages: dict[str, str] = field(default_factory=lambda: {PAGE: TEXT})
    #: The subjects whose session makes no web call.
    quiet: frozenset[str] = frozenset()
    sessions: list[SubjectSession] = field(default_factory=list)
    verbs: list[str | None] = field(default_factory=list)
    webs: list[WebScope | None] = field(default_factory=list)
    systems: list[str] = field(default_factory=list)

    async def open_session(
        self,
        *,
        session_id: str,
        system_prompt: str,
        output_schema: dict[str, object],
        tools: Sequence[EngineTool] = (),
        verb: str | None = None,
        web: WebScope | None = None,
    ) -> SubjectSession:
        self.verbs.append(verb)
        self.webs.append(web)
        self.systems.append(system_prompt)
        # a session opens pages only with page access (`WebScope("open", "")`)
        opens = web is not None and web.value != SEARCH_ONLY
        session = SubjectSession(self.steps, tools, self.pages if opens else {}, self.quiet)
        self.sessions.append(session)
        return session

    def capabilities(self, verb: str) -> EngineCapabilities:
        return self.caps

    def of(self, subject: str) -> SubjectSession:
        (session,) = [s for s in self.sessions if s.subject == subject]
        return session


@pytest.fixture
def service(meridian_store: MeridianStore) -> AuthoringService:
    return AuthoringService(meridian_store, load_declaration())


def runner(
    service: AuthoringService,
    fake: SubjectEngine,
    sources: dict[str, Any] | None = None,
    *,
    web: bool = True,
    limits: dict[str, Limits] | None = None,
    sweep: DecisionSweep | None = None,
    decisions: RunDecisions | None = None,
    research_skip: str = "ask",
) -> DraftRunner:
    return DraftRunner(
        service,
        load_declaration(),
        fake,  # type: ignore[arg-type]
        {name: path for name, (path, _) in (sources or {}).items()},
        settings=RunnerSettings(
            web_lookups=web,
            consistency_pass=False,
            limits=limits or {},
            research_skip=research_skip,
        ),
        sweep=sweep,
        decisions=decisions,
    )


async def research(service: AuthoringService, doc_id: UUID) -> list[dict[str, object]]:
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    return list(StoredContent.model_validate(view.latest_revision.content).structured["research"])


async def test_one_session_for_each_subject_and_code_stores_the_checked_claims(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    fake = SubjectEngine(
        {
            "libraries": [found(claim())],
            "architecture": [found(nothing("Looked for patterns of order queues."))],
            "pitfalls": [found(claim("Use push_many in new code.", inference="Old code breaks."))],
        }
    )
    runs = runner(service, fake)

    run = await runs.start_research(doc_id, [])
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert (done.verb, done.state, done.reason) == ("research", "succeeded", None)
    # no source: the subject `existing` (Describe) is left out, and no recorded decision is read
    subjects = [s for s in fake.sessions if s.subject != "join"]
    assert sorted(s.subject for s in subjects) == ["architecture", "libraries", "pitfalls"]
    # each subject session searches; with no two questions and no recorded decision, the run
    # opens no join session
    assert set(fake.verbs) == {"research"} and fake.webs == [WebScope("open", "")] * 3
    assert len(fake.sessions) == 3
    assert all(s.closed and len(s.prompts) == 1 for s in fake.sessions)
    assert "# Your subject: pitfalls" not in fake.of("libraries").prompts[0]
    assert "6 to 18 months" in fake.systems[0]
    stored = await research(service, doc_id)
    assert [(c["subject"], c["status"]) for c in stored] == [
        ("libraries", "cited"),
        ("architecture", "nothing-found"),
        ("pitfalls", "cited"),
    ]  # the order of the declaration
    assert stored[0]["quote"] == "push_all is deprecated since 4.0" and "inference" not in stored[0]
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    assert view.latest_revision.saved_by == engine_actor().as_str()
    assert view.live_proposal is None  # code stores the claims: there is no suggestion
    usage = done.usage or {}
    record = usage["research"]
    assert isinstance(record, dict)
    assert record["left_out"] == {
        "existing": "no source was chosen",
        "decisions": "no source was chosen, and Binnacle is not connected",
    }
    assert record["subjects"]["libraries"] == {
        "questions": [{"question": "Which queue calls are current?", "decision": "The queue"}],
        "claims": 1,
        "dropped": [],
        "failed": None,
        "web": "search and pages",
        "gaps": [],
    }
    assert usage["result"] == (
        "Research: 2 facts on 3 subjects. Nothing found: architecture. Not researched: existing"
        " (no source was chosen), decisions (no source was chosen, and Binnacle is not connected)."
    )
    assert sorted(usage["web_calls"]) == sorted(  # type: ignore[call-overload]
        [PAGE] * 3 + [f"{s} queue" for s in ("libraries", "architecture", "pitfalls")]
    )
    assert {"ste.md", "research-system.md", "research.md", "research-libraries.md"} <= (
        await prompts_used(service, run.id)
    )
    assert [r.verb for r in await service.runs_for(doc_id)] == ["research"]  # no Describe


async def test_a_claim_with_no_checked_cite_gets_one_repair_turn_and_is_then_left_out(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    wrong = claim("push_all is removed in 5.0.", quote="push_all is removed in 5.0")
    fake = SubjectEngine(
        {
            # the quote is not in the page, two times: only the claim with a checked cite stays
            "libraries": [found(claim(), wrong), found(claim(), wrong)],
            # the second turn corrects the claim
            "architecture": [found(wrong), found(claim("Use push_many."))],
            # no output, two times: the subject fails, the run does not
            "pitfalls": [
                EngineTurn(
                    ok=False, structured_output=None, reason="no structured output", usage={}
                ),
                EngineTurn(ok=False, structured_output=None, reason="turn refused", usage={}),
            ],
        }
    )
    runs = runner(service, fake)

    run = await runs.start_research(doc_id, [])
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    repair = fake.of("libraries").prompts[1]
    assert "claim 2: the page https://docs.example.com/queue does not hold the quote" in repair
    stored = await research(service, doc_id)
    assert [(c["subject"], c["status"], c["claim"]) for c in stored] == [
        ("libraries", "cited", "push_all is deprecated since version 4.0."),
        ("architecture", "cited", "Use push_many."),
        ("pitfalls", "nothing-found", "The research of this subject failed: turn refused"),
    ]
    assert "Failed: pitfalls (turn refused)." in str((done.usage or {})["result"])
    subjects = (done.usage or {})["research"]["subjects"]  # type: ignore[index]
    assert subjects["libraries"]["dropped"] == [
        (
            "claim 2: the page https://docs.example.com/queue does not hold the quote; quote the"
            " words of the page"
        )
    ]
    assert subjects["pitfalls"]["failed"] == "turn refused"
    assert subjects["architecture"]["dropped"] == []


async def test_nothing_found_from_a_session_that_did_not_look_is_a_failed_subject(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """ "Researched, found nothing" is not "did not look" (research-step.md §2, rule 5): a
    session with web access that made no search gets one turn to look."""
    doc_id = await tdd(service, meridian_store)
    fake = SubjectEngine(
        {
            "libraries": [found(nothing()), found(nothing())],  # it never looks
            "pitfalls": [found(nothing())],  # it searched: its answer stands
        },
        quiet=frozenset({"libraries"}),
    )
    runs = runner(service, fake)

    run = await runs.start_research(doc_id, [], ["libraries", "pitfalls"])
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert "you made no search and read no file" in fake.of("libraries").prompts[1]
    assert len(fake.of("pitfalls").prompts) == 1
    assert [(c["subject"], c["claim"]) for c in await research(service, doc_id)] == [
        (
            "libraries",
            "The research of this subject failed: the session made no search and read no file",
        ),
        ("pitfalls", "Looked for known faults of queues."),
    ]
    assert "Failed: libraries (the session made no search and read no file)." in str(
        (done.usage or {})["result"]
    )


async def test_a_verified_claim_cites_a_file_that_its_session_read_and_describe_follows(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
) -> None:
    doc_id = await tdd(service, meridian_store)
    read = claim("The app is a FastAPI service.", status="verified", url="", quote="",
                 evidence=[cite(sources, "app.py")])  # fmt: skip

    async def reads_then_cites(session: SubjectSession) -> EngineTurn:
        tools = {t.name: t for t in session.tools}
        await tools["read_file"].handler(source="app", path="app.py")
        return found(read)

    async def describes(session: SubjectSession) -> EngineTurn:
        tools = {t.name: t for t in session.tools}
        await tools["read_file"].handler(source="app", path="app.py")
        return answer(entry([cite(sources, "app.py")]))

    fake = SubjectEngine(
        {
            # the file was not read in the first turn: the cite is refused
            "decisions": [found(read), reads_then_cites],
            "libraries": [found(nothing())],
            "architecture": [found(nothing())],
            "pitfalls": [found(nothing())],
            "": [describes],  # the Describe run: its prompt names no subject
        }
    )
    chains = RunCoordinator(runner(service, fake, sources))

    run = await chains.start_research(doc_id, ["app"])
    await chains.wait_idle()

    assert (await service.get_run(run.id)).state == "succeeded"
    decisions = fake.of("decisions")
    assert "names a file that this run did not read" in decisions.prompts[1]
    assert [t.name for t in decisions.tools] == ["list_files", "read_file", "search", "read_items"]
    # a local subject does not go to the web
    assert fake.webs[[s.subject for s in fake.sessions].index("decisions")] is None
    first = (await research(service, doc_id))[0]
    assert (first["subject"], first["status"]) == ("decisions", "verified")
    assert first["evidence"] == [cite(sources, "app.py")]
    # the subject `existing` is Describe: its run follows, and its result is a suggestion
    assert [(r.verb, r.state) for r in await service.runs_for(doc_id)] == [
        ("describe", "succeeded"),
        ("research", "succeeded"),
    ]
    [waiting] = [s for s in await service.suggestions(doc_id) if s.row.state == "waiting"]
    assert waiting.row.changes[0]["section"] == "current-architecture"


async def test_the_subject_existing_alone_is_the_describe_run_alone(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
) -> None:
    """Through the coordinator: the subject `existing` alone of a TDD, with a source, starts
    the Describe run and nothing else (no research run, no second Describe after it)."""
    doc_id = await tdd(service, meridian_store)

    async def describes(session: SubjectSession) -> EngineTurn:
        tools = {t.name: t for t in session.tools}
        await tools["read_file"].handler(source="app", path="app.py")
        return answer(entry([cite(sources, "app.py")]))

    fake = SubjectEngine({"": [describes]})
    chains = RunCoordinator(runner(service, fake, sources))

    run = await chains.start_research(doc_id, ["app"], ["existing"])
    await chains.wait_idle()

    assert run.verb == "describe"
    assert [(r.verb, r.state) for r in await service.runs_for(doc_id)] == [
        ("describe", "succeeded")
    ]
    [waiting] = [s for s in await service.suggestions(doc_id) if s.row.state == "waiting"]
    assert waiting.row.changes[0]["section"] == "current-architecture"


async def test_a_fact_with_no_source_is_a_question_on_the_research_section(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    ask = {"question": "What is the rate limit of the roster API? I found no source.",
           "rating": "blocking"}  # fmt: skip
    fake = SubjectEngine(
        {
            "libraries": [found(nothing(), ask=[ask])],
            "architecture": [found(nothing())],
            "pitfalls": [found(nothing())],
        }
    )
    runs = runner(service, fake)

    run = await runs.start_research(doc_id, [], ["libraries"])
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert (done.usage or {})["result"] == (
        "Research: 0 facts on 1 subject. Nothing found: libraries. 1 question for you."
    )
    # the one subject asked for; with one claim and one question the join has nothing to do
    assert [s.subject for s in fake.sessions] == ["libraries"]
    [item] = (await service.document_view(doc_id)).open_threads
    assert (item.kind, item.severity) == ("question", "blocking")
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    content = StoredContent.model_validate(view.latest_revision.content)
    assert item.block_id == content.section_headers["research"]
    messages = await service.thread_messages(doc_id)
    assert [m.body for m in messages if m.thread_id == item.id] == [ask["question"]]


async def test_research_refuses_a_type_with_no_section_and_an_unknown_source_or_subject(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
) -> None:
    doc_id = await tdd(service, meridian_store)
    view = await service.document_view(doc_id)
    assert view.document.parent_id is not None
    runs = runner(service, SubjectEngine({}), sources)

    with pytest.raises(ValueError, match="^Only a document with a Research section"):
        await runs.start_research(view.document.parent_id, [])  # the FRD
    with pytest.raises(ValueError, match="^unknown source 'nope'$"):
        await runs.start_research(doc_id, ["nope"])
    with pytest.raises(ValueError, match="^unknown subject 'weather'; the subjects are existing,"):
        await runs.start_research(doc_id, [], ["weather"])
    with pytest.raises(ValueError, match="^The subject existing needs a source$"):
        await runs.start_research(doc_id, [], ["existing"])
    with pytest.raises(ValueError, match="^Choose at least one subject$"):
        await runs.start_research(doc_id, [], [])
    # the PRD of this chain is ratified: it takes no more research (research.md §12 item 7)
    frd = await service.document_view(view.document.parent_id)
    assert frd.document.parent_id is not None
    with pytest.raises(ValueError, match="^A ratified document is not researched"):
        await runs.start_research(frd.document.parent_id, [], ["pitfalls"])
    assert await service.runs_for(doc_id) == []


async def test_a_session_error_or_a_failed_store_never_leaves_the_owner_without_a_record(
    service: AuthoringService, meridian_store: MeridianStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id = await tdd(service, meridian_store)
    fake = SubjectEngine(
        {"libraries": [found(claim())], "pitfalls": [RuntimeError("the backend went away")]}
    )
    runs = runner(service, fake)

    run = await runs.start_research(doc_id, [], ["libraries", "pitfalls"])
    await runs.wait_idle()

    # one subject's error does not fail the run, and its session is closed
    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert all(s.closed for s in fake.sessions)
    assert [(c["subject"], c["status"]) for c in await research(service, doc_id)] == [
        ("libraries", "cited"),
        ("pitfalls", "nothing-found"),
    ]
    assert "Failed: pitfalls (RuntimeError: the backend went away)." in str(
        (done.usage or {})["result"]
    )

    # the store fails: the run fails, and its record keeps the web calls of each session
    async def broken(*_: object, **__: object) -> None:
        raise RuntimeError("the store is down")

    monkeypatch.setattr(service.research, "store_research", broken)
    fake.steps["libraries"] = [found(claim())]
    again = await runs.start_research(doc_id, [], ["libraries"])
    await runs.wait_idle()
    failed = await service.get_run(again.id)
    assert (failed.state, failed.reason) == ("failed", "RuntimeError: the store is down")
    assert "result" not in (failed.usage or {})  # nothing was stored
    assert (failed.usage or {})["web_calls"] == ["libraries queue", PAGE]
    assert "libraries" in (failed.usage or {})["research"]["subjects"]  # type: ignore[operator]


async def test_a_failed_session_keeps_the_earlier_claims_of_its_subject(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    fake = SubjectEngine({"libraries": [found(claim())]})
    runs = runner(service, fake)
    await runs.start_research(doc_id, [], ["libraries"])
    await runs.wait_idle()
    before = await research(service, doc_id)

    fake.steps["libraries"] = [RuntimeError("time out")]
    run = await runs.start_research(doc_id, [], ["libraries"])
    await runs.wait_idle()

    # a failure has no fact: the checked claims of the earlier run stay
    assert await research(service, doc_id) == before
    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert "Failed: libraries (RuntimeError: time out; its earlier claims stay)." in str(
        (done.usage or {})["result"]
    )
    record = (done.usage or {})["research"]["subjects"]["libraries"]  # type: ignore[index]
    assert (record["claims"], record["earlier_claims_kept"]) == (0, True)

    # an earlier failure states no fact: a new failure replaces it with its own reason
    fake.steps["libraries"] = [RuntimeError("first")]
    other = await tdd(service, meridian_store)
    await runs.start_research(other, [], ["libraries"])
    await runs.wait_idle()
    fake.steps["libraries"] = [RuntimeError("second")]
    await runs.start_research(other, [], ["libraries"])
    await runs.wait_idle()
    assert [c["claim"] for c in await research(service, other)] == [
        "The research of this subject failed: RuntimeError: second"
    ]


async def test_search_with_no_page_access_gives_no_cited_claim(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    fake = SubjectEngine({"libraries": [found(claim()), found(nothing())]})
    no_pages = Limits(allowed_tools=frozenset({"read_items", "web_search"}))
    runs = runner(service, fake, limits={"research": no_pages})

    run = await runs.start_research(doc_id, [], ["libraries"])
    await runs.wait_idle()

    session = fake.of("libraries")
    assert fake.webs == [WebScope("open", "search")]
    assert "you cannot open a page" in session.prompts[0]
    # the session opened no page, so the page check refuses the cited claim
    assert "did not open https://docs.example.com/queue" in session.prompts[1]
    done = await service.get_run(run.id)
    assert "The web search could open no page" in str((done.usage or {})["result"])
    assert [c["status"] for c in await research(service, doc_id)] == ["nothing-found"]


async def test_describe_does_not_follow_when_the_subjects_leave_out_existing(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
) -> None:
    doc_id = await tdd(service, meridian_store)
    fake = SubjectEngine({"libraries": [found(claim())]})
    runs = runner(service, fake, sources)

    await runs.start_research(doc_id, ["app"], ["libraries"])
    await runs.wait_idle()

    assert [r.verb for r in await service.runs_for(doc_id)] == ["research"]


async def test_a_verified_claim_can_cite_a_record_that_binnacle_holds(
    service: AuthoringService, meridian_store: MeridianStore, store: Binnacle, tmp_path: Path
) -> None:
    await store.migrate()
    await store.add_domain("architecture", "Design decisions", operator())
    sweep = DecisionSweep(store, DomainsService(meridian_store, store), meridian_store)
    systems = SystemsService(meridian_store, None, tmp_path / "scratch", 60)
    reads = DocumentReads(meridian_store)
    decisions = RunDecisions(
        reads,
        DocumentScopes(reads, systems),
        AwaitingDesign(reads, store, meridian_store),
        systems,
        sweep,
    )
    decided = await ratified_tdd(service, meridian_store)
    held = str((await record(service, sweep, decided))[0])
    doc_id = await tdd(service, meridian_store)

    def cites(record_id: str) -> dict[str, Any]:
        return claim("A decision limits the queue.", status="verified", url="", quote="",
                     evidence=[f"binnacle:{record_id}"])  # fmt: skip

    fake = SubjectEngine({"decisions": [found(cites("no-such-record")), found(cites(held))]})
    runs = runner(service, fake, sweep=sweep, decisions=decisions)

    run = await runs.start_research(doc_id, [], ["decisions"])
    await runs.wait_idle()

    session = fake.of("decisions")
    assert held in session.prompts[0]  # the recorded decisions are in the prompt
    assert "names no record that Binnacle holds" in session.prompts[1]
    assert (await service.get_run(run.id)).state == "succeeded"
    [stored] = await research(service, doc_id)
    assert (stored["status"], stored["evidence"]) == ("verified", [f"binnacle:{held}"])


async def test_a_session_does_not_see_the_old_claims_of_the_subjects_that_run_again(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """Trial of 2026-12-02: a session that saw the old claims of its own subject asked the
    owner about them, though the run replaced them."""
    doc_id = await tdd(service, meridian_store)
    fake = SubjectEngine(
        {
            "libraries": [found(claim("Old libraries fact."))],
            "pitfalls": [found(claim("A pitfalls fact."))],
        }
    )
    runs = runner(service, fake)
    await runs.start_research(doc_id, [], ["libraries", "pitfalls"])
    await runs.wait_idle()

    fake.steps["libraries"] = [found(claim("New libraries fact."))]
    fake.sessions.clear()
    await runs.start_research(doc_id, [], ["libraries"])
    await runs.wait_idle()

    prompt = fake.of("libraries").prompts[0]
    assert "Old libraries fact." not in prompt
    assert "A pitfalls fact." in prompt  # another subject's claim stays in view


async def test_the_join_makes_one_item_of_two_questions_and_drops_a_use_against_a_decision(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
) -> None:
    """Research trial of 2026-12-02: two subjects asked one question in other words (the
    design then wrote two decisions), and the `use` of a pitfalls claim went against a
    recorded decision that the subject `decisions` found (research.md §4.3, rule 17)."""
    doc_id = await tdd(service, meridian_store)
    decision = claim("DEC-0018: agent turns have no tools.", status="verified", url="", quote="",
                     evidence=[cite(sources, "app.py")], use="Run each session tool-less.")  # fmt: skip
    tools = claim(use="Give the report agent only tools that write to its own file.")

    async def reads_then_decides(session: SubjectSession) -> EngineTurn:
        await {t.name: t for t in session.tools}["read_file"].handler(source="app", path="app.py")
        return found(decision)

    budget = {"question": "Does the owner raise the PDF budget?", "rating": "blocking"}
    same = {"question": "Must the TDD raise the PDF budget?", "rating": "advisory"}
    fake = SubjectEngine(
        {
            "decisions": [reads_then_decides],
            "libraries": [found(claim(), ask=[budget])],
            "pitfalls": [found(claim("push_all goes away in 4.0."), tools, ask=[same])],
            # claims 1 decisions, 2 libraries, 3 and 4 pitfalls; questions 1 and 2
            "join": [joined([[1, 2]], [{"claim": 4, "decision": 1, "why": "DEC-0018."}])],
            "": [answer(entry([cite(sources, "app.py")]))],  # Describe is not asked for
        }
    )
    runs = runner(service, fake, sources)

    run = await runs.start_research(doc_id, ["app"], ["decisions", "libraries", "pitfalls"])
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    join_prompt = fake.of("join").prompts[0]
    assert '"number": 4' in join_prompt and "Give the report agent only tools" in join_prompt
    stored = await research(service, doc_id)
    # no claim is merged: each fact stays; the conflicting claim keeps its fact, not its `use`
    assert [(c["subject"], c["claim"]) for c in stored] == [
        ("decisions", "DEC-0018: agent turns have no tools."),
        ("libraries", "push_all is deprecated since version 4.0."),
        ("pitfalls", "push_all goes away in 4.0."),
        ("pitfalls", "push_all is deprecated since version 4.0."),
    ]
    assert "use" in stored[2] and "use" not in stored[3]
    # the two questions on one point are one item, with both texts, at the highest rating
    [question] = [
        t for t in (await service.document_view(doc_id)).open_threads if t.kind == "question"
    ]
    assert question.severity == "blocking"
    [body] = [m.body for m in await service.thread_messages(doc_id) if m.thread_id == question.id]
    assert body == f"1. {budget['question']}\n2. {same['question']}"
    record = (done.usage or {})["research"]["join"]  # type: ignore[index]
    assert record["questions_joined"] == [{"questions": [budget["question"], same["question"]]}]
    assert (
        "Joined: 1 group of questions on one point, one item each. 1 use left out: it goes"
        " against a recorded decision." in str((done.usage or {})["result"])
    )


async def test_a_join_that_fails_its_check_two_times_changes_nothing_and_fails_nothing(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    doc_id = await tdd(service, meridian_store)
    fake = SubjectEngine(
        {
            "libraries": [found(claim(), ask=[{"question": "A?", "rating": "advisory"}])],
            "pitfalls": [found(claim("Another."), ask=[{"question": "B?", "rating": "advisory"}])],
            "join": [joined([[1, 9]]), joined([[7, 1]])],
        }
    )
    runs = runner(service, fake)

    run = await runs.start_research(doc_id, [], ["libraries", "pitfalls"])
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert "same_questions 1: question 9 does not exist" in fake.of("join").prompts[1]
    assert len(await research(service, doc_id)) == 2  # the claims as they came
    assert len((await service.document_view(doc_id)).open_threads) == 2  # the questions too
    record = (done.usage or {})["research"]["join"]  # type: ignore[index]
    assert record["failed"].startswith("same_questions 1: question 7 does not exist")


async def test_a_decisions_subject_that_found_nothing_opens_no_join(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
) -> None:
    """A join needs two questions, or a recorded decision and another claim to check; a
    `decisions` session that found nothing decides nothing (review of 2026-12-02)."""
    doc_id = await tdd(service, meridian_store)

    async def looks(session: SubjectSession) -> EngineTurn:
        await {t.name: t for t in session.tools}["read_file"].handler(source="app", path="app.py")
        return found(nothing("Looked for recorded decisions on the queue."))

    fake = SubjectEngine({"decisions": [looks], "libraries": [found(claim())]})
    runs = runner(service, fake, sources)

    run = await runs.start_research(doc_id, ["app"], ["decisions", "libraries"])
    await runs.wait_idle()

    assert sorted(s.subject for s in fake.sessions) == ["decisions", "libraries"]  # no join
    record = ((await service.get_run(run.id)).usage or {})["research"]["join"]  # type: ignore[index]
    assert record == {"skipped": "no two questions and no decision to check"}


async def test_a_gap_in_the_sessions_own_reading_is_recorded_and_asks_the_owner_nothing(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """Research-only check of 2026-12-02: questions such as "the page gave HTTP 403, do you
    accept the source on GitHub?" asked the owner about the session's own reading. A gap
    goes in the record; a question still goes to the owner; a failed subject keeps its
    gaps."""
    doc_id = await tdd(service, meridian_store)
    gap = "The page docs.example.com gave HTTP 403; I read its source repository instead."
    ask = {"question": "Which version must the document pin?", "rating": "advisory"}
    refused = claim(quote="words that the page does not hold")
    fake = SubjectEngine(
        {
            "libraries": [found(claim(), ask=[ask], gaps=[gap])],
            # each claim is refused two times: the subject fails, its gaps stay
            "pitfalls": [found(refused, gaps=[gap]), found(refused, gaps=[gap])],
        }
    )
    runs = runner(service, fake)

    run = await runs.start_research(doc_id, [], ["libraries", "pitfalls"])
    await runs.wait_idle()

    subjects = ((await service.get_run(run.id)).usage or {})["research"]["subjects"]  # type: ignore[index]
    assert subjects["libraries"]["gaps"] == [gap]
    assert subjects["pitfalls"]["failed"] and subjects["pitfalls"]["gaps"] == [gap]
    # the question is the one item: the gap raised none
    [item] = (await service.document_view(doc_id)).open_threads
    messages = await service.thread_messages(doc_id)
    assert [m.body for m in messages if m.thread_id == item.id] == [ask["question"]]


async def test_a_research_run_writes_its_skipped_subjects_in_the_same_revision(
    service: AuthoringService, meridian_store: MeridianStore
) -> None:
    """The rule's run (research-skip spec): the subjects in `skipped` get one `skipped` claim
    each, with that reason, in the revision that holds the found claims."""
    doc_id = await tdd(service, meridian_store)
    before = (await service.document_view(doc_id)).latest_revision
    fake = SubjectEngine({"libraries": [found(claim())]})
    runs = runner(service, fake)
    why = "The design names no outside service."

    run = await runs.start_research(doc_id, [], ["libraries"], skipped={"pitfalls": why})
    await runs.wait_idle()

    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert sorted(s.subject for s in fake.sessions) == ["libraries"]  # no session for a skip
    view = await service.document_view(doc_id)
    assert view.latest_revision is not None
    assert view.latest_revision.seq == (0 if before is None else before.seq) + 1  # one write
    assert [(c["subject"], c["status"], c["claim"]) for c in await research(service, doc_id)] == [
        ("libraries", "cited", "push_all is deprecated since version 4.0."),
        ("pitfalls", "skipped", f"Skipped by the rule: {why}"),
    ]
    assert len({c["id"] for c in await research(service, doc_id)}) == 2
    assert str((done.usage or {})["result"]).endswith(f"Skipped: pitfalls ({why}).")


async def test_a_subject_both_asked_and_skipped_is_refused(
    service: AuthoringService,
    meridian_store: MeridianStore,
    sources: dict[str, Any],
) -> None:
    doc_id = await tdd(service, meridian_store)
    runs = runner(service, SubjectEngine({}), sources)
    why = {"libraries": "No library is new."}

    with pytest.raises(ValueError, match="^The subject libraries is both asked and skipped$"):
        await runs.start_research(doc_id, [], ["libraries", "pitfalls"], skipped=why)
    with pytest.raises(ValueError, match="^The subject libraries is both asked and skipped$"):
        await runs.start_research(doc_id, [], skipped=why)  # None: each subject is asked
    with pytest.raises(ValueError, match="^unknown subject 'weather'"):
        await runs.start_research(doc_id, [], ["libraries"], skipped={"weather": "No."})
    # only Describe runs: no research session stores the skip
    with pytest.raises(ValueError, match="^A skip needs a research session"):
        await runs.start_research(doc_id, ["app"], ["existing"], skipped=why)
    assert await service.runs_for(doc_id) == []
