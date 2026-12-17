"""What the actions with design rounds, `design` and `low-level-design`, have in common (TDD
decide-first; low-level-tdd). A run is either a round that asks the owner, or a design phase once
each question is closed and the owner kept the list "The agent's calls"."""

import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from meridian.application.assistants.actions.base import Answer, RunContext, WritingAction
from meridian.application.assistants.actions.content import (
    CALLS_START,
    SUMMARY_SECTION,
    Phase,
    after,
    calls_item,
    content_after,
    option_texts,
    phase_missing,
    sections_after,
)
from meridian.application.assistants.groups import Group, coherence_groups, groups_part
from meridian.application.authoring import CALLS_CLASS, RESEARCH_SECTION, ChecksFailed
from meridian.application.authoring.render import quotable_texts
from meridian.application.authoring.service import quoted
from meridian.application.docmodel import item_graph
from meridian.application.identity import agent
from meridian.application.ports import ThreadMessageRow, ThreadRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import DocFinding, DocumentType, Normalization, ReviewItem

#: The check of a design round: it holds a suggestion, an item, a close or a reply.
_EMPTY_ROUND = DocFinding(
    code="empty-round",
    section=None,
    item=None,
    field=None,
    message="A design round has no suggestion, item, close or reply",
)
#: The source of a question: the ids after a "from" that opens the source clause (after "("
#: or at the start of a sentence), up to the first word that is not an id ("(From
#: COMP-PRI-03 and DELTA-PRI-015: ..."); `low-level-design.md` asks for this form. A "from"
#: inside a sentence ("a call from COMP-PRI-03 times out") is not a source.
#: shortcut: a source named without "from" is not seen; widen it if a trial shows one.
_SOURCE = re.compile(
    r"(?:\(|^|[.?!]\s)\s*(?i:from)\s+"
    r"((?:[A-Z]+-[A-Z0-9]+-[\d.]+(?:[\s,;&]+(?:(?:and|or)\s+)?)?)+)",
    re.MULTILINE,
)
_COMP_ID = re.compile(r"\bCOMP-[A-Z][A-Z0-9]{1,7}-\d{2,}\b")  # the width or more (MERIDIAN-124)


def options_without_conflicts(text: str) -> list[str]:
    """The letters of the options of a design question that name no conflicts (research.md
    §17): each option of a question with two or more options says 'Conflicts:'."""
    options = option_texts(text)
    if len(options) < 2:
        return []
    return [letter for letter, body in options.items() if "Conflicts:" not in body]


def _bare_options(items: Sequence[ReviewItem], calls: ReviewItem | None) -> list[DocFinding]:
    """A finding for each question of a design round whose options do not name their
    conflicts (`options_without_conflicts`): the run's own questions, not a routed item
    and not the list "The agent's calls"."""
    found = []
    for item in items:
        if item.kind != "question" or item.parent_item is not None or item is calls:
            continue
        if not (letters := options_without_conflicts(item.note)):
            continue
        title = next((line for line in item.note.splitlines() if line.strip()), "")[:80]
        many = len(letters) > 1
        found.append(
            DocFinding(
                code="option-conflicts",
                section=item.section,
                item=item.item,
                field="note",
                message=f"The question {title!r}: option{'s' if many else ''}"
                f" {', '.join(letters)} {'have' if many else 'has'} no 'Conflicts:'. Name each"
                " requirement,"
                " NFR, recorded decision, owner rule or rule of the current code (for example"
                " a table rule of a migration) that the option breaks, with its id or cite, or"
                " write 'Conflicts: none found'",
            )
        )
    return found


def _off_lane(key: str, items: Sequence[ReviewItem], component: str | None) -> list[DocFinding]:
    """The findings (`{key}-lane`) of the question items of a round that name another component
    than `component` as their source (`_SOURCE`). A question stays in its component's lane
    (owner ruling, 2026-11-26): a contract, a requirement or the component itself as the source
    passes; an item with `parent_item`, and the calls list (`calls_item`), are not checked.
    A document with no component (not a low-level TDD) gives none."""
    if component is None:
        return []
    return [
        DocFinding(
            code=f"{key}-lane",
            section=i.section,
            item=i.item,
            field="note",
            message=f"a question of {component} names {other} as its source: ask only what"
            f" changes what {component} builds; for a part of another component, ask the"
            " value of the contract (CON-...), not its internals",
        )
        for i in items
        if i.kind == "question" and i.parent_item is None and not CALLS_START.match(i.note)
        for other in sorted(
            {c for s in _SOURCE.findall(i.note) for c in _COMP_ID.findall(s)} - {component}
        )
    ]


def _design_phase(
    structured: Mapping[str, Sequence[Mapping[str, object]]], threads: Sequence[ThreadRow]
) -> str:
    """The phase of a run with rounds, from the document state (design-evidence §3):
    "design-2" when Design Summary has an item (a TDD's `design` is refused then); "rounds"
    while a question item other than the calls list is open, or the owner has not kept the
    calls list; else "design-1". The calls list is the question item that the code marked
    `CALLS_CLASS`; the owner keeps it by Accept (state `accepted`, a human act). A reply alone,
    or a close by an agent, does not keep it (owner ruling, 2026-11-26). The caller leaves out
    the items that hold no round (`RoundAction._threads`)."""
    if structured.get(SUMMARY_SECTION):
        return "design-2"
    questions = [t for t in threads if t.kind == "question"]
    kept = any(t.class_ == CALLS_CLASS and t.state == "accepted" for t in questions)
    others_open = any(t.state == "open" for t in questions if t.class_ != CALLS_CLASS)
    return "design-1" if kept and not others_open else "rounds"


def _unrecorded(
    threads: Sequence[ThreadRow],
    messages: Sequence[ThreadMessageRow],
    structured: Mapping[str, Sequence[Mapping[str, object]]],
) -> list[tuple[str, str]]:
    """(ref, question text) of each question that the owner answered and accepted, and that
    no Design Decision records. Accept closes the question at once, so the next round cannot
    close it with a decision (owner ruling B). `ref` is the first 8 characters of the item id;
    a Design Decision records the question when its `rationale` holds the ref. The calls list
    is not one: its kept calls are recorded as the prompts say."""
    decisions = " ".join(
        str(d.get("rationale") or "") for d in structured.get("design-decisions", ())
    )
    found = []
    for t in threads:
        if t.kind != "question" or t.state != "accepted" or t.class_ == CALLS_CLASS:
            continue
        mine = [m for m in messages if m.thread_id == t.id]
        if (
            mine
            and any(m.author.startswith("human:") for m in mine)
            and str(t.id)[:8] not in decisions
        ):
            found.append((str(t.id)[:8], mine[0].body))
    return found


def _decision_missing(verb: str, missing: Sequence[tuple[str, str]]) -> list[DocFinding]:
    return [
        DocFinding(
            code=f"{verb}-decision-missing",
            section="design-decisions",
            item=None,
            field=None,
            message=f"the owner accepted the question {ref}: write a decided Design Decision"
            f" whose rationale starts with {ref}",
        )
        for ref, _ in missing
    ]


def _phase_asks(key: str) -> DocFinding:
    """The finding of a design phase run (its scope key is `key`) that raises an item on
    its own document. A design phase asks nothing (owner ruling, 2026-11-26): the code cannot
    tell a question in the words of a finding or a recommendation ("Confirm the choice ..."),
    so it refuses every local item. An item with `parent_item` (a defect of the parent)
    stays allowed."""
    return DocFinding(
        code=f"{key}-scope",
        section=None,
        item=None,
        field=None,
        message=f"a {key} run asks no question and raises no item on this document; write a"
        " new choice as a decided Design Decision, and raise a defect of the parent with"
        " parent_item",
    )


#: A Design Decision of the group: its id, whether the saved revision has it, its texts.
_Decision = tuple[str, bool, list[str]]


def _decision_group_findings(
    group: Group,
    answers: Sequence[Mapping[str, object]],
    calls: ReviewItem | None,
    decisions: Sequence[_Decision],
    rules: Normalization,
) -> tuple[list[DocFinding], ReviewItem | None]:
    """The group check of a round (design-review-loop §3) on `group`, which holds every Design
    Decision, those of the run included (`decisions`: saved ones in document order, then the
    new ones). A round that raises the calls list (`calls`) needs an answer for the group
    (`coherence-unanswered`). A `conflict` answer (`coherence-conflict`) must not come with
    the calls list, and its `quotes` must be exact texts of Design Decisions (`quoted`), at
    least two quotes held by two different decisions (a quote that several decisions hold
    counts for one). Then code returns the question item that asks the owner: on the last
    saved decision that a quote occurs in (none: the section header), its note the answer's
    note and the quotes. The model judges the group."""
    answer = next((a for a in answers if a.get("group") == group.id), None)
    if answer is None:
        gap = DocFinding(
            code="coherence-unanswered",
            section=None,
            item=None,
            field=None,
            message=f"read the group {group.id} (every Design Decision) together and answer it"
            ' in coherence before you raise the list "The agent\'s calls"',
        )
        return ([] if calls is None else [gap]), None
    if answer.get("result") != "conflict":
        return [], None

    def refuse(how: str) -> tuple[list[DocFinding], None]:
        message = f"the group {group.id} has a conflict: {how}"
        return [DocFinding(code="coherence-conflict", section=None, item=None, field=None,
                           message=message)], None  # fmt: skip

    if calls is not None:
        return refuse('do not raise the list "The agent\'s calls" in this round; Meridian asks it')
    given = answer.get("quotes")
    quotes = (
        list(dict.fromkeys(q for q in given if isinstance(q, str)))
        if isinstance(given, list)
        else []
    )
    held = {q: [d for d, _, texts in decisions if quoted(q, texts, rules)] for q in quotes}
    if absent := [q for q, ds in held.items() if not ds]:
        return refuse(
            f"`quotes` must be exact words of a Design Decision; not found: {absent[0]!r}"
        )
    if not any(
        a != b for x, y in itertools.combinations(quotes, 2) for a in held[x] for b in held[y]
    ):
        return refuse("`quotes` must hold at least two quotes of two different Design Decisions")
    involved = {d for ds in held.values() for d in ds}
    last = next((d for d, saved, _ in reversed(decisions) if saved and d in involved), None)
    lines = "\n".join(f'- {ds[0]}: "{q}"' for q, ds in held.items())
    note = f"{answer.get('note', '')}\n{lines}".strip()
    question = ReviewItem.model_validate(
        {
            "kind": "question",
            "rating": "blocking",
            "section": "design-decisions",
            "item": last,
            "note": note,
        }
    )
    return [], question


def _check_decision_group(
    ctx: RunContext, group: Group, answer: Answer
) -> tuple[list[DocFinding], ReviewItem | None]:
    """`_decision_group_findings` on the Design Decisions of `group` once the round's
    changes apply (`content_after`), each with its texts as `_group_quotes` reads the
    texts of a block (`quotable_texts` of the content with that item only). The group is
    the saved one's; its blocks and the new blocks of the round are the decisions."""
    answers = answer.output.get("coherence", [])
    assert isinstance(answers, list)  # the schema's
    changes = [c for _, cs in answer.suggestions for c in cs]
    content, _ = content_after(ctx.declaration, ctx.stored, changes)
    saved = [str(i["block_id"]) for i in ctx.stored.structured.get("design-decisions", ())]
    held = sorted(
        (
            i
            for i in content.structured.get("design-decisions", ())
            if str(i["block_id"]) in group.blocks or str(i["block_id"]).startswith("+")
        ),
        key=lambda i: saved.index(b) if (b := str(i["block_id"])) in saved else len(saved),
    )
    decisions: list[_Decision] = [
        (
            str(item.get("id")),
            str(item["block_id"]) in saved,
            quotable_texts(
                ctx.declaration,
                content.model_copy(
                    update={"narrative": {}, "structured": {"design-decisions": (item,)}}
                ),
            ),
        )
        for item in held
    ]
    return _decision_group_findings(
        group, answers, answer.calls, decisions, ctx.declaration.normalization
    )


@dataclass(frozen=True, kw_only=True)
class RoundAction(WritingAction):
    """An action whose runs are rounds that ask, then a design. Its phases (`phase_of`) are
    "rounds", "design-1" and "design-2"."""

    #: `save` needs the closes and the replies of this form.
    form: Literal["revise", "design"] = "design"
    #: The sections of each phase, by `phase_key`.
    phases: Mapping[str, Phase]
    #: A round too makes at most one suggestion; a design phase always makes one.
    one_suggestion_in_round: bool = False
    #: A question of a round asks only about the component of the document (`_off_lane`).
    own_lane: bool = False

    def settled(self, doc_type: DocumentType, stored: StoredContent) -> frozenset[str]:
        """On which blocks is a question closed by the content itself? Such a question is not
        open for `phase_of` and needs no Design Decision."""
        return frozenset()

    def phase_key(self, phase: str) -> str:
        """The scope key of `phase`, and its key in `phases`."""
        return f"{self.name}-round" if phase == "rounds" else self.name

    def phase_line(self, phase: str) -> str:
        """The line of the first prompt that names the phase to the agent."""
        return "Phase: " + phase.replace("-", " ")

    async def opening_parts(self, ctx: RunContext) -> list[str]:
        """The parts of the first prompt before the coherence groups."""
        return ["\n\n" + self.phase_line(ctx.phase)]

    async def missing(
        self, ctx: RunContext, key: str, after: Mapping[str, Sequence[Mapping[str, object]]]
    ) -> list[DocFinding]:
        """What does the design phase `key` leave out of the document? `after` is the content
        with its changes (`sections_after`)."""
        return phase_missing(key, self.phases[key], ctx.doc_type, after)

    def _threads(self, ctx: RunContext) -> list[ThreadRow]:
        """The items that the rounds work on. A settled question is not one. An open advisory
        research question waits for the owner and is not the round's frontier: it holds no
        round, and the round's list of open questions leaves it out (research trial of
        2026-12-02)."""
        settled = self.settled(ctx.doc_type, ctx.stored)
        research = ctx.stored.section_headers.get(RESEARCH_SECTION)
        return [
            t
            for t in ctx.threads
            if t.block_id not in settled
            and not (t.block_id == research and t.state == "open" and t.severity == "advisory")
        ]

    def phase_of(self, ctx: RunContext) -> str:
        return _design_phase(ctx.stored.structured, self._threads(ctx))

    def scope_key(self, ctx: RunContext) -> str:
        return self.phase_key(ctx.phase)

    def sections(self, ctx: RunContext) -> tuple[str, ...]:
        return self.phases[self.phase_key(ctx.phase)].may_change

    async def prompt_parts(self, ctx: RunContext, groups: list[str]) -> list[str]:
        """It sets `ctx.decision_group` in a round that asks."""
        parts = [*await self.opening_parts(ctx), *groups]
        if ctx.phase == "rounds":
            ancestors = await ctx.service.ancestors(ctx.run.document_id)
            graph = item_graph(ctx.declaration, ctx.stored, ancestors)
            ctx.decision_group = next(
                (
                    g
                    for g in coherence_groups(ctx.declaration, ctx.stored, ancestors, graph)
                    if g.kind in ("choice", "summary")
                ),
                None,
            )  # the TDD group exists once an option is chosen
            if ctx.decision_group is not None:
                parts.append(
                    "\n\nDecision group (it holds every Design Decision; answer it in"
                    ' coherence before you raise the list "The agent\'s calls"):\n'
                    + groups_part([ctx.decision_group], graph)
                )
        threads = self._threads(ctx)
        messages = await ctx.service.thread_messages(ctx.run.document_id)
        if open_refs := [
            t
            for t in threads
            if t.kind == "question" and t.state == "open" and t.class_ != CALLS_CLASS
        ]:
            parts.append(
                "\n\nOpen questions with their refs (a decided Design Decision that records"
                " the answer to one starts its rationale with its ref):\n"
                + "\n".join(
                    f"- {str(t.id)[:8]}: "
                    + next((m.body for m in messages if m.thread_id == t.id), "")
                    for t in open_refs
                )
            )
        if missing := _unrecorded(threads, messages, ctx.stored.structured):
            parts.append(
                "\n\nAccepted questions with no Design Decision (write each as a"
                " decided Design Decision whose rationale starts with its ref):\n"
                + "\n".join(f"- {ref}: {text}" for ref, text in missing)
            )
        return parts

    async def check(self, ctx: RunContext, answer: Answer) -> list[DocFinding]:
        """It sets `answer.calls`, and adds the question that a conflict in the decision group
        asks the owner."""
        asks = ctx.phase == "rounds"
        if len(answer.suggestions) > 1 and (self.one_suggestion_in_round or not asks):
            raise ChecksFailed([self._one_suggestion()])
        answer.calls = calls_item(answer.items)
        key = self.phase_key(ctx.phase)
        found: list[DocFinding] = []
        if asks and self.own_lane:
            # the model's items only: the code's conflict question quotes its note (M1)
            found += _off_lane(key, answer.items, ctx.document.component)
        if ctx.decision_group is not None:
            group_found, asked = _check_decision_group(ctx, ctx.decision_group, answer)
            found += group_found
            if asked is not None:
                answer.items.append(asked)
        if not asks and any(item.parent_item is None for item in answer.items):
            found.append(_phase_asks(key))
        found += await super().check(ctx, answer)
        changes = [c for _, cs in answer.suggestions for c in cs]
        if not asks:
            found += await self.missing(
                ctx, key, sections_after(ctx.declaration, ctx.stored, changes)
            )
        if ctx.phase != "design-2":
            found += await self._check_recorded(ctx, changes)
        if asks:  # each option says what it breaks first
            found += _bare_options(answer.items, answer.calls)
        return found

    def _one_suggestion(self) -> DocFinding:
        return DocFinding(
            code=f"{self.name}-one",
            section=None,
            item=None,
            field=None,
            message=f"A {self.name} round makes at most one suggestion"
            if self.one_suggestion_in_round
            else f"A {self.name} run makes one suggestion",
        )

    async def _check_recorded(
        self, ctx: RunContext, changes: Sequence[Mapping[str, object]]
    ) -> list[DocFinding]:
        """The findings (`{name}-decision-missing`) when the output leaves an
        owner-accepted question with no Design Decision (`_unrecorded`), on the items as the
        store has them after the turn."""
        settled = self.settled(ctx.doc_type, ctx.stored)
        threads = await ctx.service.threads(ctx.run.document_id)
        missing = _unrecorded(
            [t for t in threads if t.block_id not in settled],
            await ctx.service.thread_messages(ctx.run.document_id),
            after(ctx.stored.structured, changes),
        )
        return _decision_missing(self.name, missing)

    async def save(
        self, ctx: RunContext, answer: Answer, attempt: int, usage: dict[str, object]
    ) -> object:
        """It is stored as a round: with the closes, the replies and the marked calls list."""
        answered, replies = answer.output["answered"], answer.output["replies"]
        assert isinstance(answered, list) and isinstance(replies, list)  # the schema's
        if not (answer.suggestions or answer.items or answered or replies):
            # moves nothing (drive 2); ask again. A tool-limit item counts: it tells the owner
            raise ChecksFailed([_EMPTY_ROUND])
        return await ctx.service.submit_round(
            ctx.run.document_id,
            answer.suggestions,
            answer.items,
            answered,
            replies,
            agent(),
            run_id=ctx.run.id,
            attempts=attempt,
            usage=usage,
            calls=answer.calls,
        )
