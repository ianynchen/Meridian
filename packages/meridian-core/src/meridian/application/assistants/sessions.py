"""The session code that every verb of the agent runner shares: the repair loop of a run
(`attempts`), the outcome of a run (`fail`), and the prompt parts that more than one verb
reads.

`_Sessions` is an object that the runner (`DraftRunner._sessions`) and each of its verb
objects hold. The modules of the runner have an order: `sessions`, `passes`, the four verb
modules, `runner`; a module uses only the modules before it.
"""

import asyncio
import contextvars
import itertools
import logging
from collections.abc import (
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, field, replace
from uuid import UUID, uuid4

from meridian.application.assistants.actions.content import DESCRIBE_SECTION
from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import fit, governed, over_token_cap, size_for
from meridian.application.assistants.engine import (
    SEARCH_ONLY,
    AgentEngine,
    AgentSession,
    EngineTool,
    WebScope,
)
from meridian.application.assistants.groups import (
    Group,
    touched,
)
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.prompts import (
    NextPrompt,
    _json,
    current_session_prompts,
    open_prompt_record,
    open_session_prompts,
    parent_items_part,
    prompt_record,
    review_key,
    review_repair_prompt,
    review_retry_prompt,
    review_system,
    revise_repair_prompt,
    revise_retry_prompt,
    revise_system,
    session_prompts,
    sources_part,
    ste_system,
)
from meridian.application.assistants.run_scope import in_replay
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.sources import (
    SourceReads,
)
from meridian.application.authoring import (
    AuthoringService,
    ChecksFailed,
    render_markdown,
)
from meridian.application.docmodel import (
    ItemGraph,
    format_instructions,
    item_graph,
    review_criteria_part,
    review_schema,
    revise_schema,
)
from meridian.application.ports import (
    DocumentRow,
    RunRow,
    ThreadMessageRow,
    ThreadRow,
)
from meridian.domain.authoring import IllegalOp, StoredContent, UnknownBlock
from meridian.domain.docmodel import (
    Declaration,
    DocFinding,
    DocumentType,
    ReviewItem,
    type_name,
)

logger = logging.getLogger(__name__)

#: The runner's finding when the broker refused a tool call at its cap (global constraints),
#: for a type with `DESCRIBE_SECTION`; `_tool_limit_item` gives the other types' form.
_TOOL_LIMIT_ITEM: dict[str, object] = {
    "kind": "finding",
    "rating": "advisory",
    "class": "missing",
    "section": DESCRIBE_SECTION,
    "item": None,
    "note": "The tool limit was reached before the agent read all the files it asked for."
    " Run Describe again, or add the missing entries by hand.",
}
_TOOL_LIMIT_NOTE = (
    "The tool limit was reached before the agent read all the files it asked for."
    " Run it again, or add the missing parts by hand."
)


def _has_describe_section(doc_type: DocumentType) -> bool:
    return any(section.id == DESCRIBE_SECTION for section in doc_type.sections)


def _named(graph: ItemGraph, full: Collection[str]) -> frozenset[str]:
    """`full` and each block it names: what an answer run sees in full of the ancestors
    (spec §1 rule 4)."""
    return frozenset(full).union(*(graph.names.get(block, ()) for block in full))


def _tool_limit_item(doc_type: DocumentType) -> dict[str, object]:
    """The finding at the tool cap: `_TOOL_LIMIT_ITEM` for a type with `DESCRIBE_SECTION`;
    for any other type the same item on the type's first `role: gate` section."""
    if _has_describe_section(doc_type):
        return _TOOL_LIMIT_ITEM
    gate = next(section for section in doc_type.sections if section.role == "gate")
    return {**_TOOL_LIMIT_ITEM, "section": gate.id, "note": _TOOL_LIMIT_NOTE}


@dataclass(frozen=True)
class _Sources:
    """What a run on a document of the `design` stream reads: `reads`, each source at its
    recorded commit (None: the run has no read tools), the configured sources skipped
    because they have no origin commit, whether the type has `DESCRIBE_SECTION` (the prompt
    says so only then) and `items`, the `read_items` tool over the document and its ancestors
    (it shares the read budget of `reads`)."""

    reads: SourceReads | None
    skipped: tuple[str, ...] = ()
    current_architecture: bool = True
    items: ItemReads | None = None

    @property
    def budget_reached(self) -> bool:
        return any(r.budget.reached for r in (self.reads, self.items) if r is not None)

    def tools(self) -> tuple[EngineTool, ...]:
        """The three read tools over `reads` (none without `reads`)."""
        return () if self.reads is None else self.reads.tools()

    def part(self, *, review: bool) -> str:
        """The `sources_part` of the run's first prompt."""
        return sources_part(
            "" if self.reads is None else source_lines(self.reads),
            ", ".join(self.skipped),
            review=review,
            current_architecture=self.current_architecture,
        )


def source_lines(reads: SourceReads) -> str:
    """One line per source: `name@commit`, its remote and, after a failed fetch, the caveat."""
    return "\n".join(
        f"- {name}@{commit} ({reads.remotes[name]}"
        + (", as of the last fetch)" if name in reads.stale else ")")
        for name, (_, commit) in reads.sources.items()
    )


def _coherence_findings(
    groups: Sequence[Group],
    answers: Sequence[Mapping[str, object]],
    changed: Collection[str],
    *,
    may_raise: bool,
    items: Sequence[ReviewItem],
    quotes: Callable[[Group, ReviewItem], bool] | None = None,
) -> list[DocFinding]:
    """The self-check of a writing run (design-review-loop §3): `coherence-unanswered` for each
    group that holds a block of `changed` and has no answer; `coherence-conflict` for each
    `conflict` answer of a run that asks nothing (not `may_raise`), or of an answer run whose
    `items` have no finding of class `conflict`. With `quotes` (a review), each `conflict`
    group needs its own finding of class `conflict` for which `quotes(group, item)` holds."""
    given = {str(a.get("group")): a for a in answers}
    findings = [
        DocFinding(
            code="coherence-unanswered",
            section=None,
            item=None,
            field=None,
            message=(
                f"the review reads the group {g.id}; answer it in coherence"
                if quotes is not None
                else f"your change touches the group {g.id}; read it and answer it in coherence"
            ),
        )
        for g in touched(groups, changed)
        if g.id not in given
    ]
    conflicts = [g for g, a in given.items() if a.get("result") == "conflict"]
    if quotes is not None:
        by_id = {g.id: g for g in groups}
        conflicts = [
            g
            for g in conflicts
            if g in by_id and not any(i.class_ == "conflict" and quotes(by_id[g], i) for i in items)
        ]
    elif may_raise and any(i.class_ == "conflict" for i in items):
        conflicts = []
    findings += [
        DocFinding(
            code="coherence-conflict",
            section=None,
            item=None,
            field=None,
            message=f"the group {g} has a conflict: "
            + (
                "raise one finding of class `conflict` whose `quote` holds the exact words of"
                " one block of the group, and whose `quote_other` holds the exact words of"
                " another block of the group or of the parent; or answer ok"
                if quotes is not None
                else "make no change for that part and raise one finding of class `conflict` that"
                " quotes both texts, or write a text that agrees and answer ok"
                if may_raise
                else "fix it in the suggestion, or route it with `parent_item` when the parent"
                " is wrong; then answer ok"
            ),
        )
        for g in conflicts
    ]
    return findings


def _head(declaration: Declaration, doc_type: str) -> str:
    """The format instructions and the drafting criteria that open a write verb's prompt."""
    criteria = review_criteria_part(declaration, doc_type, drafting=True)
    return (
        format_instructions(declaration, doc_type) + "\n" + (criteria + "\n\n" if criteria else "")
    )


@dataclass(frozen=True)
class _Verb:
    """What a verb's session and repair turns need."""

    system: str
    schema: dict[str, object]
    retry: Callable[[str], str]
    repair: Callable[[list[DocFinding]], str]
    #: The prompt files read to build the verb, `{file: hash}`; each run of it records them.
    prompts: Mapping[str, str] = field(default_factory=dict)


def _built(make: Callable[[], _Verb]) -> _Verb:
    """`make()` with the prompt files it read, read in a copy of the context so that the
    caller's record (a run's) is not replaced."""

    def build() -> _Verb:
        record = open_prompt_record()
        return replace(make(), prompts=dict(record))

    return contextvars.copy_context().run(build)


#: The first turn: its prompt and the verb whose session it opens (revise and review read
#: the document's type first).
type _First = Callable[[], Awaitable[tuple[str, _Verb]]]

#: Takes the turn's structured output, the attempt, the usage so far and the session;
#: stores the result and marks the run succeeded, or raises what goes back to the agent.
type _Submit = Callable[
    [Mapping[str, object], int, dict[str, object], AgentSession], Awaitable[object]
]


def attempt_numbers(limit: int | None) -> Iterable[int]:
    """The attempt numbers of a run: 1 to `limit`, or without end when `limit` is None."""
    return itertools.count(1) if limit is None else range(1, limit + 1)


def _log_failed_turn(run: RunRow, attempt: int, kind: str, detail: str) -> None:
    """One WARNING per failed turn (design-evidence §4): `kind` is `no-output`,
    `checks-failed` (detail: the finding codes) or `time-cap`."""
    logger.warning(
        "%s run %s turn failed: attempt=%d kind=%s: %s", run.verb, run.id, attempt, kind, detail
    )


def _suggestions(
    output: Mapping[str, object],
) -> tuple[list[tuple[str, Sequence[Mapping[str, object]]]], list[ReviewItem]]:
    """A revise-shaped output's suggestions (reason, changes) and review items."""
    suggestions = output["suggestions"]
    items = output["review_items"]
    assert isinstance(suggestions, list) and isinstance(items, list)  # the schema's shape
    return (
        [(s["reason"], s["changes"]) for s in suggestions],
        [ReviewItem.model_validate(i) for i in items],
    )


#: The lists of an output whose objects are items, or questions that become items. A new output
#: list whose objects become items must be added here.
_ITEM_LISTS = frozenset({"review_items", "new_items", "findings", "questions"})


def signed(output: Mapping[str, object], session_id: str) -> dict[str, object]:
    """A copy of `output` in which each item says the agent session that wrote it."""
    return {
        key: [{**i, "session": session_id} if isinstance(i, Mapping) else i for i in value]
        if key in _ITEM_LISTS and isinstance(value, list)
        else value
        for key, value in output.items()
    }


#: A text field of a verb's output schema.
_TEXT: dict[str, object] = {"type": "string", "minLength": 1}


class _Sessions:
    """The session code that every verb shares: an object that the runner holds
    (`DraftRunner._sessions`). It keeps the verbs it built (`verb`) and no state of a run.

    `settings` gives the limits of each verb and the prompt budget; with its `web_lookups`, a
    verb whose profile can search gets the web search (`open_web`).
    Concurrency: a runner has one instance; the runs of different documents use it at the
    same time.
    """

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        engine: AgentEngine,
        settings: RunnerSettings,
    ) -> None:
        self._service = service
        self._declaration = declaration
        self._engine = engine
        self._settings = settings
        #: The revise and review verbs of each document type, built on first use; a review verb
        #: also for each text of the review prompt, which can change while the process runs.
        self._typed: dict[tuple[str, str, bool, bool, bool, str], _Verb] = {}

    def verb(
        self,
        form: str,
        doc_type: str,
        *,
        coherence: bool = False,
        quotes: bool = False,
        builder: bool = False,
    ) -> _Verb:
        """The verb of the output form `form`, `revise`, `design` (a revise with the round
        fields) or `review`, for `doc_type`, built once; with `coherence` the output has the self-check's answers, with `quotes` (a
        round) each answer also has the quotes of a conflict, with `builder` (a review after a
        builder pass) the review's output has `builder_sort`."""
        texts = review_key() if form == "review" else ""
        key = (form, doc_type, coherence, quotes, builder, texts)
        if key not in self._typed:
            instructions = (
                format_instructions(self._declaration, doc_type, reviewing=form == "review") + "\n"
            )
            criteria = review_criteria_part(self._declaration, doc_type)
            review_head = instructions + (criteria + "\n" if criteria else "")
            self._typed[key] = _built(
                lambda: (
                    _Verb(
                        _head(self._declaration, doc_type) + revise_system(),
                        revise_schema(
                            self._declaration,
                            doc_type,
                            rounds=form == "design",
                            coherence=coherence,
                            quotes=quotes,
                        ),
                        revise_retry_prompt,
                        revise_repair_prompt,
                    )
                    if form in ("revise", "design")
                    else _Verb(
                        review_head + review_system(),
                        review_schema(
                            self._declaration, doc_type, coherence=coherence, builder=builder
                        ),
                        review_retry_prompt,
                        review_repair_prompt,
                    )
                )
            )
        return self._typed[key]

    def open_web(self, verb: str) -> WebScope | None:
        """The web search of a design round or a TDD review (tdd-decide-first §2.2): open,
        when web lookups are on, the verb's profile can search, and the allowed tools of the
        verb have `web_search` (or the verb has no such list); else None."""
        allowed = limits_for(self._settings.limits, verb).allowed_tools
        if allowed is not None and "web_search" not in allowed:
            return None  # the owner did not allow the web for this verb (MERIDIAN-25)
        if self._settings.web_lookups and self._engine.capabilities(verb).web_search is not None:
            pages = allowed is None or "fetch_url" in allowed
            return WebScope("open", "" if pages else SEARCH_ONLY)
        return None

    async def fit_first(
        self,
        doc: DocumentRow,
        stored: StoredContent,
        rest: Sequence[str],
        label: str,
        full: Collection[str] | None = None,
        *,
        verb: str | None = None,
        with_items: bool = True,
    ) -> tuple[str, str | None]:
        """The items part and the parent part of the first prompt of a full revise or review
        (spec §1, the size rule), as `_answer_prompt` does for a slice. `rest` is the text of
        the other parts, which is never reduced: the document, the requests, the diff. Over
        `prompt_chars`, code drops in order: the messages of closed items (`_items(short=True)`);
        the grandparents, then the parent, to the blocks that the document names in full and an
        outline line for the others. The `prompt_chars` of None reduces nothing. With `full` (a
        narrow re-check's slice), only the open items and the items on `full` are given, and the
        ancestors keep the blocks that `full` names. With no `with_items` (a builder run) the items
        part is ""."""
        threads = [
            t
            for t in await self._service.threads(doc.id)
            if full is None or t.state == "open" or t.block_id in full
        ]
        messages = await self._service.thread_messages(doc.id)
        changed = await self._service.changed_blocks(doc.id)
        graph = item_graph(self._declaration, stored, await self._service.ancestors(doc.id))
        named = _named(graph, stored.block_ids() if full is None else full)
        wide = await self.ancestor_markdowns(doc)
        narrow = await self.ancestor_markdowns(doc, named)
        parts: list[tuple[str, str | None]] = [
            (
                _json(_items(threads, messages, changed)) if with_items else "",
                _json(_items(threads, messages, changed, short=True)) if with_items else None,
            ),
            *zip(wide[1:], narrow[1:], strict=True),  # the grandparents first
            *zip(wide[:1], narrow[:1], strict=True),
            *((text, None) for text in rest),
        ]
        texts, fits = fit(
            parts,
            size_for(self._settings.limits, verb, "prompt_chars", self._settings.prompt_chars),
        )
        if not fits:  # known issue: the document alone is over the budget; the run goes on
            logger.warning("%s: the first prompt is over the budget", label)
        items, *ancestors = texts[: len(wide) + 1]
        parent = "\n\n".join([*ancestors[-1:], *ancestors[:-1]]) or None
        return items, parent

    async def parent_items(self, document_id: UUID) -> str:
        """`parent_items_part` with the `routed_items` of the document."""
        return parent_items_part(await self.routed_items(document_id))

    async def routed_items(self, document_id: UUID) -> str:
        """The items that the document raised on its ancestors, as JSON: the open ones, then
        those that the owner rejected, deferred or overruled, with the owner's reason."""
        routed = [
            *await self._service.raised_on_parent(document_id),
            *await self._service.refused_on_parent(document_id),
        ]
        messages: list[ThreadMessageRow] = []
        changed: set[UUID] = set()
        for home in dict.fromkeys(t.document_id for t in routed):
            messages += await self._service.thread_messages(home)
            changed |= await self._service.changed_blocks(home)
        return _json(_items(routed, messages, changed))

    async def ancestor_markdowns(
        self, doc: DocumentRow, full: Collection[str] | None = None
    ) -> list[str]:
        """The parts of `_parent_markdown`, parent first; with `full`, a block not in it is
        an outline line."""
        ancestors = await self._service.ancestors(doc.id)
        parts = []
        for index, (type_id, content) in enumerate(ancestors.items()):
            assert doc.parent_id is not None  # only a document with a parent reads one
            doc = (await self._service.document_view(doc.parent_id)).document
            markdown = render_markdown(self._declaration, doc.title, content, full=full)
            label = "parent" if index == 1 else "grandparent"
            parts.append(
                markdown
                if index == 0
                else f"## The {type_name(type_id)}, the parent's {label}\n\n{markdown}"
            )
        return parts

    async def attempts(
        self,
        run: RunRow,
        first_prompt: _First,
        submit: _Submit,
        sources: _Sources | None = None,
        web: WebScope | None = None,
        extra_tools: Sequence[EngineTool] = (),
    ) -> RunRow:
        """The repair loop of every verb (journey §2): up to the verb's `max_attempts` turns
        (None: until a turn passes) in one session, the reason or the findings of a failed turn
        sent back; after a turn that loses its session (an API refusal) the next attempt runs
        in a new session; see `run_prd_draft`. `submit` gets the output `signed` with the session
        that gave the turn. The turns stop at the verb's `time_cap_seconds`,
        which fails the run. With read tools in `sources` the session gets them. With `web` the
        usage holds the sessions' `web_calls`, on a failed run too."""
        tools = () if sources is None else sources.tools()
        limits = limits_for(self._settings.limits, run.verb)
        time_cap = limits.time_cap_seconds
        if sources is not None and sources.items is not None:  # every design-stream run
            extra_tools = (*extra_tools, sources.items.tool())
        tools = (*tools, *extra_tools)
        record = prompt_record()  # opened by `start_*`; the live dict, so later reads land in it
        # `start_*` read the files of the note; a run started inside another one (`start_fix`)
        # has that one's record, so it opens a list of its own for them
        started = current_session_prompts()
        listed = open_session_prompts(record if started is None else started)
        usage: dict[str, object] = {"prompts": record}
        attempt = 0
        reason = ""
        try:
            # the tool rules of the verb: a tool that is not allowed refuses the run here,
            # before a session opens
            tools = tuple(governed(tools, limits, run.verb))
            prompt, verb = await first_prompt()
            first = prompt
            record.update(verb.prompts)
            listed.update(verb.prompts)
            first_files = dict(listed)
            following = NextPrompt()

            async def open_session(session_id: str) -> AgentSession:
                return await self._engine.open_session(
                    session_id=session_id,
                    system_prompt=ste_system() + "\n\n" + verb.system,
                    output_schema=verb.schema,
                    tools=tools,
                    verb=run.verb,
                    web=web,
                )

            session_id = str(run.id)  # of `session`: it signs the items of its turns
            session = await open_session(session_id)
            earlier_calls: list[str] = []  # the web calls of sessions that were lost
            lost = False  # the last turn lost its session (an API refusal)
            cap = asyncio.timeout(time_cap)
            try:
                async with cap:
                    for attempt in attempt_numbers(limits.max_attempts):
                        if lost:  # opened only when an attempt follows; `finally` closes once
                            open_session_prompts(first_files)
                            session_id = str(uuid4())
                            old, session = session, await open_session(session_id)
                            lost = False
                            await old.close()  # a cancel here: `finally` closes the new one
                        following.sent()
                        turn = await session.turn(prompt)
                        add_usage(usage, turn.usage)
                        if web is not None:  # every query and URL is recorded with the run
                            usage["web_calls"] = earlier_calls + await session.web_calls()
                        if not turn.ok or turn.structured_output is None:
                            reason = turn.reason or "no structured output"
                            _log_failed_turn(run, attempt, "no-output", reason)
                            _record_attempt(usage, attempt, "no-output", reason=reason)
                            if turn.session_lost:  # e.g. an API refusal: the session cannot go on
                                lost = True
                                if web is not None:
                                    earlier_calls += await session.web_calls()
                            if (over := over_token_cap(usage, limits)) is not None:
                                reason = f"The {run.verb} stopped at its token cap: {over}"
                                break
                            # The model may have lost its task: send the whole input again.
                            with following.read():
                                prompt = verb.retry(reason) + "\n\n" + first
                            continue
                        try:
                            with session_prompts():  # its side sessions have their own lists
                                output = signed(turn.structured_output, session_id)
                                await submit(output, attempt, usage, session)
                        except (ChecksFailed, UnknownBlock, IllegalOp) as exc:
                            findings = _findings(exc)
                            reason = (
                                f"The {run.verb} failed after {attempt} attempts. Last problem: "
                                + ("; ".join(f.message for f in findings[:3]))
                            )
                            _log_failed_turn(
                                run, attempt, "checks-failed", ", ".join(f.code for f in findings)
                            )
                            _record_attempt(usage, attempt, "checks-failed", findings=findings)
                            if (over := over_token_cap(usage, limits)) is not None:
                                reason = f"The {run.verb} stopped at its token cap: {over}"
                                break
                            with following.read():
                                prompt = verb.repair(findings)
                            continue
                        done = await self._service.get_run(run.id)
                        _log_outcome(done)
                        return done
            except TimeoutError:
                if not cap.expired():
                    raise
                reason = f"The {run.verb} stopped at its time cap of {time_cap:g} seconds"
                _log_failed_turn(run, attempt, "time-cap", reason)
                if web is not None:  # the calls of the turn that the cap stopped
                    # A lost session's calls are already in `earlier_calls`.
                    usage["web_calls"] = earlier_calls + ([] if lost else await session.web_calls())
            finally:
                await session.close()
        except Exception as exc:  # noqa: BLE001 - any error fails the run; `fail` logs it
            return await self.fail(run, f"{type(exc).__name__}: {exc}", attempt, usage, exc)
        return await self.fail(run, reason, attempt, usage)

    async def fail(
        self,
        run: RunRow,
        reason: str,
        attempts: int,
        usage: dict[str, object],
        error: Exception | None = None,
    ) -> RunRow:
        """Record the failure. `error` is the unexpected exception, if any; it is logged
        only when this run was still running, because a run that already ended elsewhere
        (failed at restart) makes the submit raise as expected."""
        try:
            done = await self._service.fail_run(run.id, reason, attempts, usage)
        except ValueError:
            # Already ended elsewhere (failed at restart): that record stands.
            logger.warning(
                "%s run %s of document %s already ended", run.verb, run.id, run.document_id
            )
            return await self._service.get_run(run.id)
        if error is not None:
            if in_replay():  # as in `_log_outcome`
                logger.error("a replay had an error: %s", type(error).__name__)
            else:
                logger.error(
                    "%s run %s of document %s error",
                    run.verb, run.id, run.document_id, exc_info=error,
                )  # fmt: skip
        _log_outcome(done)
        return done


def add_usage(total: dict[str, object], usage: dict[str, object]) -> None:
    """Add each numeric value of `usage` to `total`, key by key."""
    for key, value in usage.items():
        if isinstance(value, int | float) and not isinstance(value, bool):
            current = total.get(key, 0)
            assert isinstance(current, int | float)
            total[key] = current + value


#: Caps on what `attempt_log` keeps of one failed attempt.
_LOG_FINDINGS, _LOG_CHARS = 20, 300


def _record_attempt(
    usage: dict[str, object],
    attempt: int,
    outcome: str,
    *,
    reason: str | None = None,
    findings: Sequence[DocFinding] = (),
) -> None:
    """Add one failed attempt to the run's `usage["attempt_log"]`, so that a failed or a
    repaired run can be read later: its number, its outcome and its findings (or, for a
    turn with no usable output, the reason), each message cut to `_LOG_CHARS`."""
    entry: dict[str, object] = {"attempt": attempt, "outcome": outcome}
    if reason is not None:
        entry["reason"] = reason[:_LOG_CHARS]
    if findings:
        entry["findings"] = [
            {
                "code": f.code,
                **{
                    k: None if v is None else str(v)[:_LOG_CHARS]
                    for k, v in (("section", f.section), ("item", f.item), ("field", f.field))
                },
                "message": f.message[:_LOG_CHARS],
            }
            for f in findings[:_LOG_FINDINGS]
        ]
    log = usage.setdefault("attempt_log", [])
    assert isinstance(log, list)
    log.append(entry)


def _findings(exc: ChecksFailed | UnknownBlock | IllegalOp) -> list[DocFinding]:
    """What goes back to the agent: the checks' findings, or the change that has no place
    as one finding."""
    if isinstance(exc, ChecksFailed):
        return exc.findings
    code = "change-unknown-block" if isinstance(exc, UnknownBlock) else "change-illegal"
    return [DocFinding(code=code, section=None, item=None, field=None, message=str(exc))]


def _items(
    threads: Sequence[ThreadRow],
    messages: Sequence[ThreadMessageRow],
    changed: set[UUID],
    *,
    short: bool = False,
) -> list[dict[str, object]]:
    """Every item as data for the revise and review prompts (`revise.md` and `review.md`
    explain the fields). With `short`, a closed item keeps its id, state, block and its first
    message cut to 200 characters (the size rule)."""
    items: list[dict[str, object]] = []
    for t in threads:
        own = [{"author": m.author, "body": m.body} for m in messages if m.thread_id == t.id]
        if short and t.state != "open":
            items.append(
                {
                    "id": str(t.id),
                    "state": t.state,
                    "block": t.block_id,
                    "messages": [{**m, "body": m["body"][:200]} for m in own[:1]],
                }
            )
            continue
        items.append(
            {
                "id": str(t.id),
                "kind": t.kind,
                "rating": t.severity,
                "class": t.class_,
                "block": t.block_id,
                "state": t.state,
                "state_reason": t.state_reason,
                "reopened_at": None if t.reopened_at is None else t.reopened_at.isoformat(),
                "reopened_reason": t.reopened_reason,
                "block_changed": t.id in changed,
                "messages": own,
            }
        )
    return items


def _log_outcome(run: RunRow) -> None:
    usage, reason = run.usage, run.reason
    if in_replay():  # the messages of the checks can quote a document of the owner
        usage = {k: v for k, v in (usage or {}).items() if k != "attempt_log"}
        reason = "not logged" if reason else reason
    logger.info(
        "%s run %s of document %s ended: state=%s attempts=%s usage=%s reason=%s",
        run.verb,
        run.id,
        run.document_id,
        run.state,
        run.attempts,
        usage,
        reason,
    )


def _log_escaped(task: "asyncio.Task[object]") -> None:
    """Log what a run could not record itself (the store failed while it
    recorded the failure), so no task error is lost."""
    if not task.cancelled() and (exc := task.exception()) is not None:
        logger.error("agent run task error", exc_info=exc)
