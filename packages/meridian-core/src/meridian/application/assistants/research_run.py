"""The research run (docs/components/research.md §4.3 to §4.5): one session for each subject
at the same time, the checks and the one repair turn of each session, the join, and the
store of the checked claims by code.

The parts are apart, so that the order of the steps can change (§4.8): a subject session
(`_ResearchRuns._session`) knows one subject and not the other ones; the checks and the join
(`research.py`) know no session; the run (`run_research`) knows no step before or after it.
As each verb module, this one uses `sessions` and no other verb module.
"""

import asyncio
import logging
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID, uuid4

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import ReadBudget, governed, size_for
from meridian.application.assistants.engine import (
    SEARCH_ONLY,
    AgentEngine,
    AgentSession,
    WebScope,
)
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.prompts import (
    NextPrompt,
    _json,
    open_session_prompts,
    prompt_record,
    repair_prompt,
    research_brief_part,
    research_join_prompt,
    research_join_repair_prompt,
    research_join_retry_prompt,
    research_join_system,
    research_prompt,
    research_repair_prompt,
    research_retry_prompt,
    research_sources_part,
    research_subject_part,
    research_system,
    research_web_part,
    session_prompts,
    ste_system,
)
from meridian.application.assistants.research import (
    DECISIONS,
    NOTHING_FOUND,
    RUN_STATUSES,
    apply_join,
    check_claims,
    check_join,
    join,
)
from meridian.application.assistants.run_scope import run_step
from meridian.application.assistants.sessions import (
    _TEXT,
    _built,
    _Sessions,
    _Sources,
    _Verb,
    add_usage,
    source_lines,
)
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.sources import SourceReads, check_evidence
from meridian.application.assistants.system_part import ProjectSystemName, project_system
from meridian.application.authoring import (
    RESEARCH_SECTION,
    RESEARCH_VERB,
    AuthoringService,
    ChecksFailed,
    only_research,
    render_markdown,
)
from meridian.application.decisions.for_run import RunDecisions, decision_line
from meridian.application.identity import engine as engine_actor
from meridian.application.ports import RunRow
from meridian.application.sweep import DecisionSweep
from meridian.domain.docmodel import Declaration, ReviewItem

logger = logging.getLogger(__name__)

#: The subjects of local research: their sessions get no web access (research.md §11 item 12).
# shortcut: the two names are fixed here; put them in the declaration when a type needs
# another local subject.
LOCAL_SUBJECTS = frozenset({"existing", "decisions"})

_STRING: dict[str, object] = {"type": "string"}


def _list(required: Sequence[str], properties: dict[str, object]) -> dict[str, object]:
    return {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": list(required),
            "properties": properties,
        },
    }


#: The output of a subject session: its questions first (each with the decision that the
#: answer can change), the claims, the questions for the owner, and the gaps of its reading.
RESEARCH_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["questions", "claims", "open_questions", "gaps"],
    "properties": {
        "questions": _list(("question", "decision"), {"question": _TEXT, "decision": _TEXT}),
        "claims": _list(
            ("claim", "status", "evidence", "url", "quote", "inference", "use"),
            {
                "claim": _TEXT,
                "status": {"enum": list(RUN_STATUSES)},
                "evidence": {"type": "array", "items": _STRING},
                "url": _STRING,
                "quote": _STRING,
                "inference": _STRING,
                "use": _STRING,
            },
        ),
        "open_questions": _list(
            ("question", "rating"),
            {"question": _TEXT, "rating": {"enum": ["blocking", "advisory"]}},
        ),
        "gaps": {"type": "array", "items": _TEXT},
    },
}

#: The answer of the join session: groups of numbers, and the uses against a decision.
_GROUPS: dict[str, object] = {
    "type": "array",
    "items": {"type": "array", "items": {"type": "integer"}},
}
JOIN_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["same_questions", "conflicts"],
    "properties": {
        "same_questions": _GROUPS,
        "conflicts": _list(
            ("claim", "decision", "why"),
            {"claim": {"type": "integer"}, "decision": {"type": "integer"}, "why": _TEXT},
        ),
    },
}

_CLAIM_NUMBER = re.compile(r"claim (\d+): ")
#: A session that can look (the web, or a source) and gave only `nothing-found` with no
#: search and no read: "found nothing" is a result only after it looked.
_NOT_LOOKED = "the session made no search and read no file"
#: What the record of a session says of its web access, by the section of `research-web.md`.
_WEB_WORDS = {"open": "search and pages", "search": "search", "off": "off"}


@dataclass(frozen=True)
class _Found:
    """What one subject session gave: the claims that passed the checks, the questions it
    wrote first, its questions for the owner, the refused claims (each with its reason), why
    it failed (None: it did not), and its web calls."""

    subject: str
    claims: Sequence[Mapping[str, object]]
    web: str
    asked: Sequence[object] = ()
    open_questions: Sequence[Mapping[str, object]] = ()
    dropped: Sequence[str] = ()
    failed: str | None = None
    web_calls: Sequence[str] = field(default=())
    tool_limit: bool = False
    #: Why the session stopped after a turn that gave an answer (that answer is used).
    stopped: str | None = None
    #: The gaps of the session's own reading (a page that gave an error, so it read another
    #: copy): for the record, not questions for the owner.
    gaps: Sequence[str] = ()
    #: The id of the session, which signs its questions; None: it did not start.
    session: str | None = None

    def record(self) -> dict[str, object]:
        """The record of the session in the run's `usage["research"]`."""
        record: dict[str, object] = {
            "questions": list(self.asked),
            "claims": len(self.claims),
            "dropped": list(self.dropped),
            "failed": self.failed,
            "web": _WEB_WORDS[self.web],
            "gaps": list(self.gaps),
        }
        if self.stopped is not None:
            record["stopped"] = self.stopped
        return record | ({"tool_limit": True} if self.tool_limit else {})


class _ResearchRuns:
    """The research run: an object that the runner holds. `sweep` gives the recorded
    decisions and checks a Binnacle cite (None: Binnacle is not connected). Concurrency: it
    keeps no state of a run."""

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        engine: AgentEngine,
        sessions: _Sessions,
        sweep: DecisionSweep | None,
        decisions: RunDecisions | None,
        settings: RunnerSettings,
        project_system: ProjectSystemName | None = None,
    ) -> None:
        self._project_system = project_system
        self._service = service
        self._declaration = declaration
        self._engine = engine
        self._sessions = sessions
        self._sweep = sweep
        self._decisions = decisions
        self._settings = settings
        self._join_verb = _built(
            lambda: _Verb(
                research_join_system(),
                JOIN_SCHEMA,
                research_join_retry_prompt,
                repair_prompt,  # never sent: a failed check is sent as `research_join_repair_prompt`
            )
        )
        self._verb = _built(
            lambda: _Verb(
                research_system(),
                RESEARCH_SCHEMA,
                research_retry_prompt,
                repair_prompt,  # never sent: a failed check is sent as `research_repair_prompt`
            )
        )

    async def run_research(
        self,
        run: RunRow,
        subjects: Sequence[str],
        reads: SourceReads | None,
        left_out: Mapping[str, str],
        skipped: Mapping[str, str] | None = None,
        by_owner: Collection[str] = (),
    ) -> RunRow:
        """Do the work of research run `run`: one session for each of `subjects`, all at the
        same time, each with its own read budget over `reads` (the chosen sources at their
        commits; None: no source). Code joins the checked claims and stores them
        (`ResearchService.store_research`); each question of a session for the owner becomes
        a question item on the Research section. `usage["research"]` holds the record of
        each subject and `left_out` (the subjects not asked, each with its reason); each
        subject of `skipped` gets a `skipped` claim with its reason, in the same store (in the
        owner's wording for the subjects of `by_owner`);
        `usage["web_calls"]` each query and URL. A failed session does not fail the run: its
        subject gets one `nothing-found` claim with the reason. Does not raise."""
        record = prompt_record()
        record.update(self._verb.prompts)
        record.update(self._join_verb.prompts)
        usage: dict[str, object] = {"prompts": record}
        try:
            view = await self._service.document_view(run.document_id)
            doc = view.document
            # a PRD before its draft has no revision: the research reads its brief
            stored = self._service.research.research_base(doc, view.latest_revision)
            ancestors = await self._service.ancestors(doc.id)
            # the claims of the subjects that run again are replaced: a session does not see them
            others = tuple(
                c
                for c in stored.structured.get(RESEARCH_SECTION, ())
                if c.get("subject") not in subjects
            )
            shown = stored.model_copy(
                update={"structured": {**stored.structured, RESEARCH_SECTION: others}}
            )
            document = render_markdown(self._declaration, doc.title, shown)
            with session_prompts() as shared:  # the files of the part that each subject gets
                if only_research(stored) and (doc.brief_problem or doc.brief_proposal):
                    document += "\n\n" + research_brief_part(
                        doc.brief_problem or "", doc.brief_proposal or ""
                    )
                if part := await project_system(self._project_system, doc):
                    document += "\n\n" + part
            _, parents = await self._sessions.fit_first(
                doc, stored, [document], f"run {run.id}", verb=RESEARCH_VERB, with_items=False
            )
            decisions = await self._decision_lines(doc.id) if "decisions" in subjects else ""
            tokens: dict[str, object] = {}

            async def one(subject: str) -> _Found:
                try:
                    with run_step(f"subject: {subject}"):
                        return await prepared(subject)
                except Exception as exc:  # one subject does not fail the run
                    logger.exception("the research session of %s did not start", subject)
                    web = (
                        None
                        if subject in LOCAL_SUBJECTS
                        else self._sessions.open_web(RESEARCH_VERB)
                    )
                    return _failed(subject, f"{type(exc).__name__}: {exc}", _web_mode(web))

            async def prepared(subject: str) -> _Found:
                open_session_prompts(shared, self._verb.prompts)
                budget = ReadBudget(
                    size_for(
                        self._settings.limits,
                        RESEARCH_VERB,
                        "read_chars",
                        self._settings.read_chars,
                    )
                )
                own = (
                    None
                    if reads is None
                    else SourceReads(reads.sources, reads.remotes, reads.stale, budget=budget)
                )
                items = ItemReads(self._declaration, doc.title, stored, ancestors, budget)
                web = None if subject in LOCAL_SUBJECTS else self._sessions.open_web(RESEARCH_VERB)
                first = research_prompt(
                    subject,
                    research_subject_part(subject, decisions, doc.doc_type),
                    research_web_part(_web_mode(web)),
                    research_sources_part("" if own is None else source_lines(own)),
                    document,
                    parents,
                )
                session_id = str(uuid4())
                gave = await self._session(
                    subject, first, _Sources(own, items=items), web, tokens, session_id
                )
                return replace(gave, session=session_id)

            found = await asyncio.gather(*(one(subject) for subject in subjects))
            # the record first: a failed store still keeps each query and URL (DEC-0024)
            usage |= tokens
            if calls := [call for f in found for call in f.web_calls]:
                usage["web_calls"] = calls
            # a failed subject states no fact, so it does not replace the checked claims of an
            # earlier run
            earlier = {  # the subjects with a fact; an earlier failure is replaced
                c.get("subject")
                for c in stored.structured.get(RESEARCH_SECTION, ())
                if c.get("status") != NOTHING_FOUND
            }
            kept = {f.subject for f in found if f.failed is not None and f.subject in earlier}
            replaced = [s for s in subjects if s not in kept]
            usage["research"] = {
                "subjects": {
                    f.subject: f.record()
                    | ({"claims": 0, "earlier_claims_kept": True} if f.subject in kept else {})
                    for f in found
                },
                "left_out": dict(left_out),
            }
            claims = join({f.subject: f.claims for f in found}, replaced)
            asked = [
                {**q, "subject": f.subject, "session": f.session}
                for f in found
                for q in f.open_questions
            ]
            with run_step("join"):
                claims, asked, joined = await self._join(claims, asked, tokens)
            usage |= tokens
            usage["research"]["join"] = joined  # type: ignore[index]
            await self._service.research.store_research(
                run.document_id, run.id, claims, replaced, skipped, by_owner
            )
            usage["result"] = _result(found, left_out, kept, len(asked), joined, skipped)
            refused = 0
            for question in asked:
                item = ReviewItem(
                    kind="question",
                    rating=str(question["rating"]),
                    section=RESEARCH_SECTION,
                    item=None,
                    note=str(question["question"]),
                    session=question["session"],  # type: ignore[arg-type]
                    **{"class": None},
                )
                try:  # one at a time: a text that the door refuses loses only its question
                    await self._service.raise_items(
                        run.document_id, [item], engine_actor(), run_id=run.id
                    )
                except ChecksFailed:
                    logger.warning("research run %s: a question was refused", run.id)
                    refused += 1
            if refused:
                usage["research"]["questions_refused"] = refused  # type: ignore[index]
            await self._service.succeed_run(run.id, run.document_id, 1, usage)
        except Exception as exc:  # noqa: BLE001 - any error fails the run; `fail` logs it
            return await self._sessions.fail(run, f"{type(exc).__name__}: {exc}", 1, usage, exc)
        return await self._service.get_run(run.id)

    async def _join(
        self,
        claims: list[dict[str, object]],
        questions: list[dict[str, object]],
        tokens: dict[str, object],
    ) -> tuple[list[dict[str, object]], list[dict[str, object]], dict[str, object]]:
        """The join session (research.md §4.3, rule 17, §14): it reads every claim and
        question of the run, numbered, and gives the groups of questions on one point and the
        uses that go against a recorded decision; code checks the answer (`check_join`),
        gives one repair turn, and applies it (`apply_join`). It does no research and writes
        no text of its own. Returns the claims, the questions and the record. With no two
        questions and no recorded decision to check, or on a failure, the claims and
        questions stay as they came. It never raises; the session is closed."""
        decisions = any(
            c.get("subject") == DECISIONS and c.get("status") != NOTHING_FOUND for c in claims
        )
        if len(questions) < 2 and not (decisions and len(claims) >= 2):
            # nothing to join: no two questions, and no recorded decision and another claim
            return claims, questions, {"skipped": "no two questions and no decision to check"}
        limits = limits_for(self._settings.limits, RESEARCH_VERB)
        open_session_prompts(self._join_verb.prompts)
        following = NextPrompt()
        first = research_join_prompt(
            _json([{"number": n, **c} for n, c in enumerate(claims, 1)]),
            _json(
                [
                    {"number": n, **{k: v for k, v in q.items() if k != "session"}}  # no id
                    for n, q in enumerate(questions, 1)
                ]
            ),
        )
        session: AgentSession | None = None
        reason = "no turn"
        cap = asyncio.timeout(limits.time_cap_seconds)
        try:
            async with cap:
                session = await self._engine.open_session(
                    session_id=str(uuid4()),
                    system_prompt=ste_system() + "\n\n" + self._join_verb.system,
                    output_schema=self._join_verb.schema,
                    verb=RESEARCH_VERB,
                )
                prompt = first
                for _ in range(2):  # the first turn and one repair
                    following.sent()
                    turn = await session.turn(prompt)
                    add_usage(tokens, turn.usage)
                    if not turn.ok or turn.structured_output is None:
                        reason = turn.reason or "no structured output"
                        with following.read():
                            prompt = research_join_retry_prompt(reason) + "\n\n" + first
                        continue
                    verdict = turn.structured_output
                    if problems := check_join(verdict, claims, questions):  # type: ignore[arg-type]
                        reason = "; ".join(problems[:3])
                        with following.read():
                            prompt = research_join_repair_prompt(problems)
                        continue
                    return apply_join(verdict, claims, questions)  # type: ignore[arg-type]
        except Exception as exc:  # the join is a check of the run: its failure fails nothing
            if isinstance(exc, TimeoutError) and cap.expired():
                reason = f"the join stopped at its time cap of {limits.time_cap_seconds:g} seconds"
            else:
                logger.exception("the research join failed")
                reason = f"{type(exc).__name__}: {exc}"
        finally:
            if session is not None:
                try:
                    await session.close()
                except Exception:
                    logger.exception("the research join did not close")
        return claims, questions, {"failed": reason}

    async def _decision_lines(self, document_id: UUID) -> str:
        """The recorded decisions for the subject `decisions`, one for each line: the promoted
        ones of the document's scope, then the provisional ones."""
        if self._sweep is None or self._decisions is None:
            return "Binnacle is not connected: read the decision files of the sources."
        promoted = await self._decisions.for_document(document_id)
        lines = [decision_line(d) for d in (*promoted, *await self._sweep.provisional())]
        return "\n".join(lines) or "Binnacle holds no decision."

    async def _problems(
        self,
        claims: Sequence[Mapping[str, object]],
        subject: str,
        pages: Mapping[str, str],
        sources: _Sources,
    ) -> tuple[list[str], set[int]]:
        """Why code refuses `claims`, each a sentence for the repair turn, and the numbers
        (from 1) of the refused claims: the checks of `check_claims`, then for each
        `verified` claim the existing evidence check (a file that this session read, or a
        record that Binnacle holds)."""
        problems = check_claims(claims, [subject], pages)
        bad = {int(m.group(1)) for p in problems if (m := _CLAIM_NUMBER.match(p))}
        for number, claim in enumerate(claims, 1):
            if number in bad or claim.get("status") != "verified":
                continue
            cites = {"section": RESEARCH_SECTION, "action": "insert",
                     "item": {"evidence": claim.get("evidence")}}  # fmt: skip
            findings = await check_evidence(
                [cites],
                sources.reads,
                "",  # no section of this run must have evidence: `check_claims` asked for it
                stored={},
                binnacle_ids=None if self._sweep is None else self._sweep.exists,
            )
            if findings:
                bad.add(number)
                problems += [f"claim {number}: {f.message}" for f in findings]
        return problems, bad

    async def _session(
        self,
        subject: str,
        first: str,
        sources: _Sources,
        web: WebScope | None,
        tokens: dict[str, object],
        session_id: str,
    ) -> _Found:
        """One subject session, `session_id`: the first prompt `first`, then at most one more
        turn (a repair of the refused claims, or a retry after no output). After the last turn, each
        claim that passes the checks stays and each other one is left out with its reason;
        with no claim left, the subject gets one `nothing-found` claim that says why. The
        time of the session is the time cap of the verb `research`; the tokens are added to
        `tokens`. The caller opened the list of its prompt files. It never raises; the session
        is closed."""
        limits = limits_for(self._settings.limits, RESEARCH_VERB)
        mode = _web_mode(web)
        session: AgentSession | None = None
        reason = "no turn"
        last: tuple[list[dict[str, object]], dict[str, str]] | None = None
        asked: Sequence[object] = ()
        open_questions: Sequence[Mapping[str, object]] = ()
        calls: list[str] = []
        gaps: list[str] = []
        stopped: str | None = None
        following = NextPrompt()
        cap = asyncio.timeout(limits.time_cap_seconds)
        try:
            tools = governed((*sources.tools(), sources.items.tool()), limits, RESEARCH_VERB)  # type: ignore[union-attr]
            async with cap:
                session = await self._engine.open_session(
                    session_id=session_id,
                    system_prompt=ste_system() + "\n\n" + self._verb.system,
                    output_schema=self._verb.schema,
                    tools=tuple(tools),
                    verb=RESEARCH_VERB,
                    web=web,
                )
                prompt = first
                for _ in range(2):  # the first turn and one more (§4.3)
                    following.sent()
                    turn = await session.turn(prompt)
                    add_usage(tokens, turn.usage)
                    if not turn.ok or turn.structured_output is None:
                        reason = turn.reason or "no structured output"
                        with following.read():
                            prompt = research_retry_prompt(reason) + "\n\n" + first
                        continue
                    output = turn.structured_output
                    given = output["claims"]
                    asked, open_questions = output["questions"], output["open_questions"]  # type: ignore[assignment]
                    given_gaps = output.get("gaps")
                    gaps = [str(g) for g in given_gaps] if isinstance(given_gaps, list) else []
                    assert isinstance(given, list)  # the schema's shape
                    claims = [{**c, "subject": subject} for c in given if isinstance(c, Mapping)]
                    pages = await session.pages() if web is not None else {}
                    last = (claims, pages)
                    problems, _ = await self._problems(claims, subject, pages, sources)
                    if not problems and web is not None:
                        calls = await session.web_calls()
                    if not problems and not _looked(claims, sources, web, calls):
                        problems = [
                            (
                                "the subject has only a nothing-found claim, but you made no"
                                " search and read no file; look first, then give your answer"
                            )
                        ]
                    if not problems:
                        break
                    with following.read():
                        prompt = research_repair_prompt(problems)
        except Exception as exc:  # any engine error too: one subject does not fail the run
            if isinstance(exc, TimeoutError) and cap.expired():
                reason = (
                    f"the session stopped at its time cap of {limits.time_cap_seconds:g} seconds"
                )
            else:
                logger.exception("the research session of %s failed", subject)
                reason = f"{type(exc).__name__}: {exc}"
            stopped = reason if last is not None else None
        finally:
            if session is not None:
                try:  # a record error never fails the subject
                    calls = await session.web_calls() if web is not None else []
                except Exception:
                    logger.exception("the web calls of the %s session were not read", subject)
                try:  # a close error never fails the subject
                    await session.close()
                except Exception:
                    logger.exception("the research session of %s did not close", subject)
        kept: list[dict[str, object]] = []
        dropped: list[str] = []
        failed: str | None = None
        if last is None:
            failed = reason
        else:
            claims, pages = last
            try:  # the check reads Binnacle; an error there fails this subject only
                problems, bad = await self._problems(claims, subject, pages, sources)
            except Exception as exc:
                logger.exception("the claims of the %s session were not checked", subject)
                return _failed(
                    subject,
                    f"{type(exc).__name__}: {exc}",
                    mode,
                    calls,
                    asked,
                    (),
                    open_questions,
                    gaps,
                )
            dropped = [p for p in problems if _CLAIM_NUMBER.match(p)]
            kept = [c for number, c in enumerate(claims, 1) if number not in bad]
            facts = [c for c in kept if c.get("status") != NOTHING_FOUND]
            kept = facts or kept[:1]  # a subject with a fact has no `nothing-found` claim
            if not kept:
                failed = "no claim had a cite that code could check"
            elif not _looked(kept, sources, web, calls):
                failed = _NOT_LOOKED
        if failed is not None:
            # a question of a session that did not look rests on nothing; the others stand
            questions = () if failed == _NOT_LOOKED else open_questions
            return _failed(subject, failed, mode, calls, asked, dropped, questions, gaps)
        return _Found(
            subject,
            kept,
            mode,
            asked,
            open_questions,
            dropped,
            None,
            calls,
            (session is not None and session.tool_limit_reached) or sources.budget_reached,
            stopped,
            gaps,
        )


def _failed(
    subject: str,
    reason: str,
    web: str = "off",
    calls: Sequence[str] = (),
    asked: Sequence[object] = (),
    dropped: Sequence[str] = (),
    open_questions: Sequence[Mapping[str, object]] = (),
    gaps: Sequence[str] = (),
) -> _Found:
    """A subject whose session gave no claim that code could check: one `nothing-found`
    claim that says why, and the session's questions for the owner and its gaps (they often
    say why: a page that gave an error)."""
    claim = {"subject": subject, "claim": f"The research of this subject failed: {reason}",
             "status": NOTHING_FOUND}  # fmt: skip
    return _Found(subject, [claim], web, asked, open_questions, dropped, reason, calls, gaps=gaps)


def _result(
    found: Sequence[_Found],
    left_out: Mapping[str, str],
    kept: Collection[str] = (),
    asked: int | None = None,
    joined: Mapping[str, object] | None = None,
    skipped: Mapping[str, str] | None = None,
) -> str:
    """The result line of a research run for the owner (§4.4): the facts, the subjects with
    nothing, the failed subjects, the questions, the subjects not researched, web access
    that was off or could open no page, and the skipped subjects with their reasons."""

    def count(n: int, word: str) -> str:
        return f"{n} {word}{'' if n == 1 else 's'}"

    facts = sum(1 for f in found for c in f.claims if c.get("status") != NOTHING_FOUND)
    parts = [f"Research: {count(facts, 'fact')} on {count(len(found), 'subject')}."]
    empty = [f.subject for f in found if f.failed is None and not _facts(f)]
    if empty:
        parts.append(f"Nothing found: {', '.join(empty)}.")
    if failed := [
        f"{f.subject} ({f.failed}" + ("; its earlier claims stay)" if f.subject in kept else ")")
        for f in found
        if f.failed is not None
    ]:
        parts.append(f"Failed: {', '.join(failed)}.")
    questions = sum(len(f.open_questions) for f in found) if asked is None else asked
    if questions:
        parts.append(f"{count(questions, 'question')} for you.")
    if joined_questions := len((joined or {}).get("questions_joined") or ()):  # type: ignore[arg-type]
        parts.append(
            f"Joined: {count(joined_questions, 'group')} of questions on one point, one item each."
        )
    if uses := len((joined or {}).get("uses_dropped") or ()):  # type: ignore[arg-type]
        went = "it goes" if uses == 1 else "they go"
        parts.append(f"{count(uses, 'use')} left out: {went} against a recorded decision.")
    if left_out:
        parts.append(
            "Not researched: " + ", ".join(f"{s} ({why})" for s, why in left_out.items()) + "."
        )
    modes = {f.web for f in found if f.subject not in LOCAL_SUBJECTS}
    if "off" in modes:
        parts.append("Web access was off.")
    elif "search" in modes:
        parts.append("The web search could open no page, so no claim is from the web.")
    if skipped:
        parts.append("Skipped: " + ", ".join(f"{s} ({why})" for s, why in skipped.items()) + ".")
    return " ".join(parts)


def _looked(
    claims: Sequence[Mapping[str, object]],
    sources: _Sources,
    web: WebScope | None,
    calls: Sequence[str],
) -> bool:
    """Whether the answer `claims` of a session rests on a look: it has a fact (code checked
    its cite), or the session made a web call or a read of a source, or it had neither the
    web nor a source to look at."""
    reads = sources.reads
    return (
        any(c.get("status") != NOTHING_FOUND for c in claims)
        or (web is None and reads is None)
        or any(not call.startswith("refused: ") for call in calls)
        or (reads is not None and reads.calls > 0)
    )


def _facts(found: _Found) -> bool:
    return any(c.get("status") != NOTHING_FOUND for c in found.claims)


def _web_mode(web: WebScope | None) -> str:
    """The section of `research-web.md` for the scope `web`."""
    if web is None:
        return "off"
    return "search" if web.value == SEARCH_ONLY else "open"
