"""The writing run of the agent runner (journey §2; tdd-decide-first; low-level-tdd): the order
of a run and what is the same for all writing actions, with the answer run and the explanations
of a run's questions. What one action does in its own way is in its entry (`actions/`).
"""

import asyncio
import logging
import re
from collections.abc import (
    Awaitable,
    Callable,
    Collection,
    Mapping,
    Sequence,
)
from dataclasses import replace
from uuid import UUID

from meridian.application.assistants.actions.base import (
    Answer,
    ComponentRepos,
    RunContext,
    Suggestion,
)
from meridian.application.assistants.actions.content import (
    DESCRIBE_SECTION,
    content_after,
    option_texts,
)
from meridian.application.assistants.actions.table import limits_for, writing
from meridian.application.assistants.budget import fit, size_for
from meridian.application.assistants.decisions_part import decisions_in_force
from meridian.application.assistants.engine import (
    AgentSession,
)
from meridian.application.assistants.groups import (
    Group,
    coherence_groups,
    groups_part,
)
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.passes import _Passes
from meridian.application.assistants.prompts import (
    _json,
    revise_prompt,
    systems_part,
)
from meridian.application.assistants.sessions import (
    _coherence_findings,
    _items,
    _named,
    _Sessions,
    _Sources,
    _suggestions,
    _tool_limit_item,
    _Verb,
)
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.sources import check_evidence
from meridian.application.assistants.system_part import ProjectSystemName, project_system
from meridian.application.authoring import (
    ChecksFailed,
    render_markdown,
)
from meridian.application.authoring.content import op_anchor
from meridian.application.authoring.examples import Example
from meridian.application.authoring.render import quotable_texts
from meridian.application.authoring.service import AuthoringService
from meridian.application.decisions.for_run import RunDecisions
from meridian.application.docmodel import (
    ItemGraph,
    item_graph,
)
from meridian.application.docmodel.evidence import evidence_in
from meridian.application.docmodel.placement import has_placement
from meridian.application.identity import agent
from meridian.application.identity import engine as engine_actor
from meridian.application.ports import (
    DocumentRow,
    RunRow,
    ThreadMessageRow,
    ThreadRow,
)
from meridian.application.sweep import DecisionSweep
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import (
    Declaration,
    DocFinding,
    ReviewItem,
)

logger = logging.getLogger(__name__)

#: The ancestor sections an answer run sees in full: every answer checks them (spec §1 rule 4).
_ALWAYS_FULL = ("non-goals", "constraints-assumptions", "nfrs", "feature-nfrs")
_LEADING_LETTER = re.compile(r"^[A-E]\.\s*")


def _plain(text: str) -> str:
    """An option's or a reply line's words: no `*`, no leading `>`/`-`, no leading letter,
    one space between words, lower case."""
    flat = " ".join(text.replace("*", "").split()).lstrip("> -")
    return _LEADING_LETTER.sub("", flat).casefold()


def chosen_options(question: str, reply: str) -> list[str]:
    """The letters the reply names, in the order of the options. The portal sends one
    "<letter>: <answer>" line per picked choice (explain.md), so a line that starts with the
    letter (then `.`, `:`, `)` or the line end) is the main path. Fallback: a line that equals
    an option's first line or its whole text. `[]` when the question has fewer than two options."""
    options = option_texts(question)
    if len(options) < 2:
        return []
    plain = {
        letter: {_plain(body), _plain(body.splitlines()[0])} for letter, body in options.items()
    }
    chosen: set[str] = set()
    for line in (raw.strip() for raw in reply.splitlines()):
        for letter in options:
            if re.match(rf"{letter}(?:[.:)]|$)", line, re.IGNORECASE) or (
                line and _plain(line) in plain[letter]
            ):
                chosen.add(letter)
    return [letter for letter in options if letter in chosen]


def conflicts_text(option: str) -> str | None:
    """The text after `Conflicts:` in an option, stripped; None when it has none."""
    _, found, rest = option.partition("Conflicts:")
    return " ".join(rest.split()) if found else None


#: An item id in a "Conflicts:" text, for example REQ-PRI-003 or CON-ACME-01.
_ITEM_ID = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b")


def _block_place(stored: StoredContent, block_id: str) -> tuple[str, str | None]:
    """(section, item) of block `block_id`: the item id (`#<index>` with no id) of a
    structured item, None for a narrative block or a section header."""
    for section, entries in stored.structured.items():
        for position, entry in enumerate(entries, 1):
            if entry.get("block_id") == block_id:
                return section, str(entry.get("id") or f"#{position}")
    for section, blocks in stored.narrative.items():
        if any(block.block_id == block_id for block in blocks):
            return section, None
    return next(s for s, header in stored.section_headers.items() if header == block_id), None


def _section_blocks(stored: StoredContent, sections: Collection[str]) -> set[str]:
    """Every block of `sections` in `stored`: the header, the narrative blocks, the items."""
    blocks = {stored.section_headers[s] for s in sections if s in stored.section_headers}
    for section in sections:
        blocks |= {str(b.block_id) for b in stored.narrative.get(section, ())}
        blocks |= {str(i["block_id"]) for i in stored.structured.get(section, ())}
    return blocks


def _answer_full_set(
    graph: ItemGraph,
    stored: StoredContent,
    thread: ThreadRow,
    messages: Sequence[ThreadMessageRow],
) -> frozenset[str]:
    """The blocks an answer run on `thread` sees in full (spec §1 rules 1-3): the item's
    block (for an item on a section header, every block of that section), each block whose
    item id or block id its messages name, and one hop in `graph` from those."""
    headers = {block: section for section, block in stored.section_headers.items()}
    start = (
        _section_blocks(stored, [headers[thread.block_id]])
        if thread.block_id in headers
        else {thread.block_id}
    )
    text = "\n".join(m.body for m in messages if m.thread_id == thread.id)
    return graph.hop(start | graph.named_in(text))


def _unseen(
    changes: Sequence[Mapping[str, object]],
    allowed: Collection[str],
    item_ids: Mapping[str, str] | None = None,
) -> list[DocFinding]:
    """An `answer-unseen` finding for each replace or delete of a block outside `allowed`
    (the full set and the blocks `read_items` returned); an insert may go after any block.
    The message names the block's item id from `item_ids` (block id -> item id), else the
    block id."""
    return [
        DocFinding(
            code="answer-unseen",
            section=str(change.get("section")),
            item=None,
            field=None,
            message=f"read {(item_ids or {}).get(str(block), block)} with read_items"
            " before you change it",
        )
        for change in changes
        if change.get("action") in ("replace", "delete")
        and (block := change.get("block_id")) not in allowed
    ]


def _outside_fix(changes: Sequence[Mapping[str, object]], fix: Collection[str]) -> list[DocFinding]:
    """A `consistency-outside` finding for each change of a fix run that is not a replace
    of a block in `fix` (consistency-pass §4.3): an insert, a delete or another block."""
    return [
        DocFinding(
            code="consistency-outside",
            section=str(change.get("section")),
            item=None,
            field=None,
            message=f"change only the blocks the note names: {block} is not one of them"
            if action == "replace"
            else f"change only the blocks the note names, with replace: do not {action}",
        )
        for change in changes
        if (action := change.get("action")) != "replace"
        or (block := change.get("block_id")) not in fix
    ]


#: The finding of a fix run that raised an item (consistency-pass §4.3).
_FIX_ITEM = DocFinding(
    code="consistency-item",
    section=None,
    item=None,
    field=None,
    message="raise no item: put each change in the suggestion",
)

#: The finding of a fix run with more than one suggestion (consistency-pass §4.3).
_FIX_ONE = _FIX_ITEM.model_copy(
    update={
        "code": "consistency-one-suggestion",
        "message": "make one suggestion that holds every change",
    }
)


#: The finding of a changed example with no criterion for its case (MERIDIAN-295).
_NO_CRITERION = DocFinding(
    code="example-no-criterion",
    section="acceptance-criteria",
    item=None,
    field=None,
    message="The answer changes the rule, and no acceptance criterion has the case with its new"
    " result. Add it, or change the one that has it.",
)


def _example_uncovered(thread: ThreadRow, suggestions: Sequence[Suggestion]) -> list[DocFinding]:
    """An `example-no-criterion` finding when the answered item `thread` is an example and one
    of `suggestions` neither writes an acceptance criterion of its requirement nor deletes the
    requirement. Each one is checked alone: to accept any of them closes the example."""
    example = Example.of(thread)
    if example is None:
        return []

    def covers(change: Mapping[str, object]) -> bool:
        if change.get("action") == "delete":
            return change.get("block_id") == thread.block_id
        return (
            change.get("section") == "acceptance-criteria"
            and isinstance(item := change.get("item"), Mapping)
            and item.get("requirement") == example.requirement
        )

    if all(any(map(covers, changes)) for _, changes in suggestions):
        return []
    return [_NO_CRITERION]


def _stored_evidence(content: StoredContent) -> dict[str, set[str]]:
    """The evidence cites of each block of `content`, by block id: a cite that a change keeps
    is not checked again (design-evidence §1.4)."""
    stored = {
        str(item.get("block_id")): set(evidence_in(item))
        for items in content.structured.values()
        for item in items
    }
    for blocks in content.narrative.values():
        stored |= {str(b.block_id): set(evidence_in(b.markdown)) for b in blocks}
    return stored


def _changed_groups(
    declaration: Declaration,
    stored: StoredContent,
    ancestors: Mapping[str, StoredContent],
    changes: Sequence[Mapping[str, object]],
) -> tuple[list[Group], set[str]]:
    """The coherence groups of `stored` and of the content once `changes` apply (a group of
    both: the blocks of both), and the blocks that `changes` write (design-review-loop §3).
    The group of an item that the run adds is named by its label (`content_after`)."""
    content, changed = content_after(declaration, stored, changes)
    merged: dict[str, Group] = {}
    for each in (stored, content):
        graph = item_graph(declaration, each, ancestors)
        for group in coherence_groups(declaration, each, ancestors, graph):
            old = merged.get(group.id)
            merged[group.id] = (
                group if old is None else replace(group, blocks=old.blocks | group.blocks)
            )
    return list(merged.values()), changed


#: The note of an answer run that made no suggestion and raised no item (MERIDIAN-99).
_NO_CHANGE = (
    "No change: this answer run found nothing to change for the reply. If the document"
    " already says it, accept the item. Otherwise reply again with the change spelled out."
)


class _ReviseRuns:
    """The revise run and what only it reads and checks: an object that the runner holds.

    `sweep` reads the decisions of Binnacle (None: none); `settings` gives the limits of each
    verb, the prompt budget (`prompt_chars`; None: no limit) and `explain_pass` (the questions of
    a round get explanations); `systems_text` gives the Systems list that a run on a type that
    names its system gets (None: no list); `project_system` gives the system of the project of a
    TDD (None: no part); `component_repos` gives the repos that the plan runs on an integration
    plan get (None: no check of the repos). Concurrency: it keeps no state of a run.
    """

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        sessions: _Sessions,
        passes: _Passes,
        sweep: DecisionSweep | None,
        settings: RunnerSettings,
        systems_text: Callable[[], Awaitable[str]] | None = None,
        decisions: RunDecisions | None = None,
        project_system: ProjectSystemName | None = None,
        component_repos: ComponentRepos | None = None,
    ) -> None:
        self._component_repos = component_repos
        self._project_system = project_system
        self._systems_text = systems_text
        self._decisions = decisions
        self._service = service
        self._declaration = declaration
        self._sessions = sessions
        self._passes = passes
        self._sweep = sweep
        self._settings = settings

    async def run_revise(
        self,
        run: RunRow,
        note: str,
        sources: _Sources | None = None,
        items: ItemReads | None = None,
        *,
        fix: frozenset[str] | None = None,
        pass_run: UUID | None = None,
    ) -> RunRow:
        """Do the work of revise (or detail) run `run` with the owner's `note`, as
        `run_prd_draft` does, with the verb of the document's type. Attempt 1 sends the
        full saved document with its block markers, its parent's, every item with its
        state, reason and replies, the waiting suggestions and the note (journey §3, full
        context); a suggestion naming an unknown block or making an illegal change goes
        back as a finding, as failed checks do.

        With `sources` (a document of the `design` stream) the session has the three read
        tools over them and the time cap; a new or changed evidence cite in any change
        that `check_evidence` refuses (a cite of what the run did not read, a bad form, an
        unknown Binnacle record, a Sextant cite), or any agent entry in `DESCRIBE_SECTION`
        from a run without tools, goes back as a finding, as does, for a run whose action is
        `evidence_required`, a change outside that section; at the tool cap the
        runner adds its finding to the review items.

        The action of the run (`writing(run.verb)`) answers what differs between the actions:
        `WritingAction` says when each step is called.

        An answer run (`run.item_id`) sees a slice (`_answer_prompt`) and has `read_items`
        (`items`, or the one in `sources`); a replace or delete of a block it has not seen in
        full goes back as `answer-unseen`, and a suggestion on an example with no criterion of
        its requirement as `example-no-criterion` (not when it deletes the requirement).

        A fix run (`fix`, the stale blocks of consistency run `pass_run`) may only replace a
        block of `fix` (else `consistency-outside`), makes one suggestion (else
        `consistency-one-suggestion`) and raises no item of its own (else
        `consistency-item`); its usage records `consistency_fix`."""
        action = writing(run.verb)
        web = self._sessions.open_web(run.verb) if action.web else None
        ctx: RunContext  # `first_prompt` makes it, `submit` reads it
        full: frozenset[str] = frozenset()  # of an answer run: `first_prompt` sets it
        item_ids: dict[str, str] = {}  # of an answer run: block id -> item id
        coherence = False  # the run got the coherence groups: `first_prompt` sets it
        reads = items if items is not None else None if sources is None else sources.items

        async def first_prompt() -> tuple[str, _Verb]:
            nonlocal ctx, full, item_ids, coherence
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_revise` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            doc_type = self._declaration.document_type(view.document.doc_type)
            ctx = RunContext(
                service=self._service,
                declaration=self._declaration,
                run=run,
                document=view.document,
                doc_type=doc_type,
                stored=stored,
                parent_items=lambda: self._sessions.parent_items(run.document_id),
                threads=await self._service.threads(run.document_id),
                component_repos=self._component_repos,
            )
            ctx.phase = action.phase_of(ctx)
            waiting = [
                {"reason": s.row.reason}
                for s in await self._service.suggestions(run.document_id)
                if s.row.state == "waiting"
            ]
            # Every part after the document is built first: the size rule weighs them all.
            tail: list[str] = []
            if sources is not None and action.sources_part:
                tail.append("\n\n" + sources.part(review=False))
            if self._systems_text is not None and has_placement(doc_type):
                tail.append("\n\n" + systems_part(await self._systems_text()))
            if view.document.doc_type == "tdd" and (
                part := await project_system(self._project_system, view.document)
            ):
                tail.append("\n\n" + part)
            if part := await decisions_in_force(self._decisions, run.document_id):
                tail.append("\n\n" + part)
            shared: list[str] = []
            if run.item_id is not None or ctx.phase not in ("", "rounds"):
                ancestors = await self._service.ancestors(run.document_id)
                graph = item_graph(self._declaration, stored, ancestors)
                groups = coherence_groups(self._declaration, stored, ancestors, graph)
                coherence = bool(groups)
                if coherence:
                    shared.append(
                        "\n\nCoherence groups (the group id, its kind and the ids of its"
                        " blocks):\n" + groups_part(groups, graph)
                    )
            tail += await action.prompt_parts(ctx, shared)
            fixed = [revise_prompt("", "", "", "", ""), *tail]  # the template and every later part
            if run.item_id is not None:
                prompt, full, graph = await self._answer_prompt(
                    run.item_id, view.document, stored, _json(waiting), note, fixed
                )
                item_ids = {block: item for item, block in graph.ids.items()}
            else:
                document = render_markdown(self._declaration, view.document.title, stored)
                shown_items, parent = await self._sessions.fit_first(
                    view.document,
                    stored,
                    [document, _json(waiting), note, *fixed],
                    f"run {run.id}",
                    verb=run.verb,
                )
                prompt = revise_prompt(document, shown_items, _json(waiting), note, parent)
            prompt += "".join(tail)
            return prompt, self._sessions.verb(
                action.form,
                view.document.doc_type,
                coherence=coherence or ctx.decision_group is not None,
                quotes=ctx.decision_group is not None,
            )

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> object:
            answer = Answer(output, *_suggestions(output))
            # Final review I1: every stage's findings go back in one repair turn.
            found: list[DocFinding] = []
            if run.item_id is not None:
                changes = [change for _, changes in answer.suggestions for change in changes]
                found += _unseen(changes, full | (set() if reads is None else reads.seen), item_ids)
                answered = next(t for t in ctx.threads if t.id == run.item_id)
                found += _example_uncovered(answered, answer.suggestions)
            found += await action.check(ctx, answer)
            if coherence and ctx.decision_group is None:
                found += await self._check_coherence(ctx, answer)
            answer.items += await action.own_items(ctx)
            if sources is not None:
                changes = [change for _, changes in answer.suggestions for change in changes]
                found += await check_evidence(
                    changes,
                    sources.reads,
                    DESCRIBE_SECTION,
                    stored=_stored_evidence(ctx.stored),
                    binnacle_ids=None if self._sweep is None else self._sweep.exists,
                    describe=action.evidence_required,
                )
            if fix is not None:
                assert pass_run is not None  # `start_fix` gives both
                if len(answer.suggestions) > 1:
                    found.append(_FIX_ONE)
                found += _outside_fix(
                    [change for _, changes in answer.suggestions for change in changes], fix
                )
                if answer.items:  # the model's own; the runner adds its tool-limit item below
                    found.append(_FIX_ITEM)
            if found:
                # the save's own findings of the same output, which it would raise next turn
                if answer.suggestions:
                    saved = await self._service.suggestion_findings(
                        run.document_id, answer.suggestions, agent()
                    )
                    saved = [f for f in saved if f.code not in action.gap_codes]
                    found += saved
                raise ChecksFailed(found)
            if run.item_id is not None:  # what the chosen option breaks (research.md §18)
                answer.items += await self._chosen_conflicts(run, ctx.stored)
            # `reads` alone: the `read_items` of a PRD or FRD answer run
            used = (sources is not None and sources.budget_reached) or (
                reads is not None and reads.budget.reached
            )
            if (sources is not None or reads is not None) and (session.tool_limit_reached or used):
                answer.items.append(ReviewItem.model_validate(_tool_limit_item(ctx.doc_type)))
            # The run's own questions for the owner (readable-items §3.8): not routed, not the list.
            asks = [  # as the store writes them: an operation's name goes in the note
                op_anchor(i)
                for i in answer.items
                if self._settings.explain_pass
                and i.kind == "question"
                and i.parent_item is None
                and i is not answer.calls
            ]
            before: set[UUID] = set()
            usage.pop("explain", None)  # a refused attempt's mark (the dict is shared)
            if asks:  # the page polls until the explain session ends (§3.5)
                usage["explain"] = {"state": "running"}
                before = {m.thread_id for m in await self._service.thread_messages(run.document_id)}
            if fix is not None:
                usage["consistency_fix"] = {"blocks": sorted(fix), "pass_run": str(pass_run)}
            no_change = run.item_id is not None and not answer.suggestions and not answer.items
            if no_change:  # a success that changes nothing must say so (MERIDIAN-99)
                usage["result"] = _NO_CHANGE
            stored_rows = await action.save(ctx, answer, attempt, usage)
            if no_change:  # after the store, so a failed save writes no note
                assert run.item_id is not None
                try:
                    await self._service.reply(run.item_id, _NO_CHANGE, engine_actor())
                except Exception:  # the run is stored: a failure loses only the note
                    logger.exception("run %s: the no-change note was not stored", run.id)
            if asks:  # after the store: a failure loses only the explanations (§3.8)
                await self._explain_asks(run, asks, before, deadline)
            return stored_rows

        time_cap = limits_for(self._settings.limits, run.verb).time_cap_seconds
        # As the review's: the run's cap starts in `_Sessions.attempts`, a little later.
        deadline = None if time_cap is None else asyncio.get_running_loop().time() + time_cap
        extra = () if items is None else (items.tool(),)  # `sources` adds its own
        return await self._sessions.attempts(run, first_prompt, submit, sources, web, extra)

    async def _chosen_conflicts(self, run: RunRow, stored: StoredContent) -> list[ReviewItem]:
        """The blocking conflict items of answer run `run` (research.md §18), on `stored`, the
        latest revision. For each option of the question that the latest human reply chooses
        (`chosen_options`) and whose "Conflicts:" is not "none found": one item on each id it
        names that this document holds (local) or an ancestor holds (`parent_item`); with no
        such id, one local item on the question's block. An item whose note is the first
        message of an open thread where it lands is left out. It never raises: the answer is
        never refused for it, so a failure is logged and gives none."""
        try:
            if run.item_id is None:
                return []
            thread = await self._service.thread(run.item_id)
            messages = [
                m
                for m in await self._service.thread_messages(run.document_id)
                if m.thread_id == thread.id
            ]
            replies = [m for m in messages if m.author.startswith("human:")]
            if thread.kind != "question" or not messages or not replies:
                return []
            question, reply = messages[0].body, replies[-1]
            user = reply.author.partition(":")[2]
            options = option_texts(question)
            first = next((line for line in question.splitlines() if line.strip()), "")
            bold = re.search(r"\*\*(.+?)\*\*", first)
            title = bold.group(1).strip() if bold else first.strip(" >*")
            section, item = _block_place(stored, thread.block_id)
            own = {
                str(entry.get("id")): s
                for s, entries in stored.structured.items()
                for entry in entries
            }
            homes = await self._service.ancestor_item_homes(run.document_id)
            opened: dict[UUID, set[str]] = {}  # where an item lands -> its open first messages
            for doc_id in {run.document_id, *homes.values()}:
                firsts: dict[UUID, str] = {}
                for m in await self._service.thread_messages(doc_id):
                    firsts.setdefault(m.thread_id, m.body)
                opened[doc_id] = {
                    firsts.get(t.id, "")
                    for t in await self._service.threads(doc_id)
                    if t.state == "open"
                }
            raised: list[ReviewItem] = []
            for letter in chosen_options(question, reply.body):
                text = conflicts_text(options[letter])
                if text is None or re.match(r"none\b", text, re.IGNORECASE):
                    continue
                said = (
                    f'{user} chose option {letter} of "{title}" ({item or section}), which names'
                    f" this conflict: {text.rstrip('.')}."
                )
                ids = [i for i in dict.fromkeys(_ITEM_ID.findall(text)) if i in own or i in homes]
                for target in ids or [None]:
                    change = (
                        f"Change {target} so that it agrees with the choice"
                        if target
                        else "Change the design or the code rule"
                    )
                    note = f"{said} {change}, or ask {user} to choose again."
                    local = target is None or target in own
                    if note in opened[run.document_id if local else homes[str(target)]]:
                        continue
                    raised.append(
                        ReviewItem.model_validate(
                            {
                                "kind": self._declaration.classed_kind,
                                "rating": "blocking",
                                "class": "conflict",
                                # a routed item keeps the question's place as its child place
                                "section": own[target] if local and target else section,
                                "item": target if local and target else item,
                                "parent_item": None if local else target,
                                "note": note,
                            }
                        )
                    )
            return raised
        except Exception:
            logger.exception("run %s: the chosen option's conflicts were not raised", run.id)
            return []

    async def _explain_asks(
        self,
        run: RunRow,
        asks: Sequence[ReviewItem],
        before: Collection[UUID],
        deadline: float | None,
    ) -> None:
        """The explain session of revise run `run` (readable-items §3.8) on `asks`, the
        questions it raised on its own document: each found by its note among the threads that
        are not in `before` (the run lock: only this run raised them), and explained against
        the latest revision, as a review's items are (`_Passes.explain_pass_on`). It never
        raises: the run is stored, so a failure loses only the explanations."""
        try:
            new = {
                m.body: m.thread_id
                for m in await self._service.thread_messages(run.document_id)
                if m.thread_id not in before
            }
            found = [(a, new[a.note]) for a in asks if a.note in new]
            view = await self._service.document_view(run.document_id)
            assert view.latest_revision is not None  # the run stored its result on it
            stored = StoredContent.model_validate(view.latest_revision.content)
            ancestors = await self._service.ancestors(run.document_id)
            texts = [
                t
                for c in (stored, *ancestors.values())
                for t in quotable_texts(self._declaration, c)
            ]
        except Exception as exc:
            logger.exception("run %s: the questions were not explained", run.id)
            try:  # else the stored "running" keeps the page waiting
                reason = f"{type(exc).__name__}: {exc}"
                await self._service.add_run_usage(
                    run.id, {"explain": {"state": "failed", "reason": reason}}
                )
            except Exception:
                logger.exception("run %s: the explain usage was not stored", run.id)
            return
        await self._passes.explain_pass_on(
            run,
            [a.model_dump(by_alias=True) for a, _ in found],
            range(len(found)),
            [t for _, t in found],
            stored,
            list(ancestors.values()),
            texts,
            deadline,
        )

    async def _answer_prompt(
        self,
        item_id: UUID,
        doc: DocumentRow,
        stored: StoredContent,
        waiting: str,
        note: str,
        fixed: Sequence[str] = (),
    ) -> tuple[str, frozenset[str], ItemGraph]:
        """The first prompt of an answer run on item `item_id`, its full set and its graph
        (spec §1): the document with the full set in full and every other block as an outline
        line; in the ancestors, the full set, the blocks it names and the `_ALWAYS_FULL`
        sections; the
        answered item and each open item on a block of the full set. Over `prompt_chars`, the
        grandparents and then the parent keep only the blocks the full set names. `fixed` is the
        text of the template and of every part the caller adds after: it counts in the budget
        and is never reduced."""
        thread = await self._service.thread(item_id)
        ancestors = await self._service.ancestors(doc.id)
        messages = await self._service.thread_messages(doc.id)
        graph = item_graph(self._declaration, stored, ancestors)
        full = _answer_full_set(graph, stored, thread, messages)
        threads = [
            t
            for t in await self._service.threads(doc.id)
            if t.id == thread.id or (t.state == "open" and t.block_id in full)
        ]
        items = _json(_items(threads, messages, await self._service.changed_blocks(doc.id)))
        always = {
            b for content in ancestors.values() for b in _section_blocks(content, _ALWAYS_FULL)
        }
        named = _named(graph, full)  # for the ancestors only; the scope check keeps `full`
        wide = await self._sessions.ancestor_markdowns(doc, named | always)
        narrow = await self._sessions.ancestor_markdowns(doc, named)
        document = render_markdown(self._declaration, doc.title, stored, full=full)
        parts: list[tuple[str, str | None]] = [
            (items, None),
            *zip(wide[1:], narrow[1:], strict=True),  # the grandparents first
            *zip(wide[:1], narrow[:1], strict=True),
            (document, None),
            (waiting, None),
            (note, None),
            *((text, None) for text in fixed),
        ]
        # an answer run is a `revise` run
        texts, fits = fit(
            parts,
            size_for(self._settings.limits, "revise", "prompt_chars", self._settings.prompt_chars),
        )
        if not fits:  # known issue: the slice alone is over the budget; the run goes on
            logger.warning("answer run on item %s: the first prompt is over the budget", item_id)
        items, *rest, document, waiting, note = texts[: len(texts) - len(fixed)]
        parent = "\n\n".join([*rest[-1:], *rest[:-1]]) or None
        return revise_prompt(document, items, waiting, note, parent), full, graph

    async def _check_coherence(self, ctx: RunContext, answer: Answer) -> list[DocFinding]:
        """`_coherence_findings` of a writing run's answer on its revision: the groups
        of the content before and after its changes (`_changed_groups`), with the full
        ancestor chain. An answer run may raise the conflict finding; a phase may not."""
        groups, changed = _changed_groups(
            self._declaration,
            ctx.stored,
            await self._service.ancestors(ctx.run.document_id),
            [c for _, changes in answer.suggestions for c in changes],
        )
        answers = answer.output.get("coherence", [])
        assert isinstance(answers, list)  # the schema's
        return _coherence_findings(
            groups, answers, changed, may_raise=ctx.run.item_id is not None, items=answer.items
        )
