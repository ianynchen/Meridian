"""The short verbs of the agent runner: the PRD draft (journey §2), the extraction of an FRD's
features (journey §6), the decision records of a ratified document and the web lookup
(web-lookups).
"""

import re
from collections.abc import (
    Mapping,
    Sequence,
)
from dataclasses import replace
from typing import Final, Literal
from uuid import UUID

from binnacle_core import Actor, Decision

from meridian.application.assistants.decision_inputs import (
    promoted_input,
    scope_input,
    target_ids,
)
from meridian.application.assistants.decision_proposals import (
    RawProposal,
    resolve,
    split_waiting,
    waiting_input,
    waiting_records,
)
from meridian.application.assistants.decisions_part import decisions_in_force
from meridian.application.assistants.engine import (
    AgentSession,
    WebScope,
)
from meridian.application.assistants.lookups import (
    LOOKUP_SCHEMA,
    check_lookup,
    fact_line,
    lookup_item,
    lookup_note,
    lookup_prompt,
    lookup_repair_prompt,
    lookup_retry_prompt,
    lookup_system,
)
from meridian.application.assistants.prompts import (
    _json,
    decisions_prompt,
    decisions_repair_prompt,
    decisions_retry_prompt,
    decisions_system,
    extract_prompt,
    extract_system,
    prd_draft_answers_part,
    prd_draft_prompt,
    prd_draft_research_part,
    prd_draft_system,
    repair_prompt,
    retry_prompt,
    revise_repair_prompt,
    revise_retry_prompt,
)
from meridian.application.assistants.sessions import (
    _TEXT,
    _built,
    _head,
    _Sessions,
    _Sources,
    _suggestions,
    _Verb,
)
from meridian.application.assistants.system_part import ProjectSystemName, project_system
from meridian.application.authoring import (
    RESEARCH_SECTION,
    ChecksFailed,
    render_markdown,
)
from meridian.application.authoring.service import AuthoringService
from meridian.application.decisions.awaiting import AwaitingDesign
from meridian.application.decisions.for_run import RunDecisions
from meridian.application.decisions.scopes import DocumentScopes
from meridian.application.docmodel import output_schema, revise_schema
from meridian.application.domains.model import name_problem, registered_as
from meridian.application.identity import agent
from meridian.application.identity import engine as engine_actor
from meridian.application.ports import (
    NewDomain,
    RunRow,
    ScopeProposal,
    SuggestionRow,
    ThreadMessageRow,
)
from meridian.application.sweep import DecisionSweep, Draft, SweepItem
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import (
    Declaration,
    DocFinding,
)

_RECORD_FIELDS = ("SCENARIO", "DECISION", "RATIONALE", "CONSEQUENCES", "DOMAIN")
_PROPOSAL_FIELDS = ("NEW DOMAIN", "DEFINITION", "WHY NEW")
_SCOPE_FIELDS = ("APPLIES TO", "RELATION", "PART")
_RECORD_LABEL = re.compile(  # markdown around a label and its case are allowed
    r"^[\s>#*_-]*(RECORD|SCENARIO|DECISION|RATIONALE|ALTERNATIVE|REJECTED BECAUSE|CONSEQUENCES"
    r"|NEW DOMAIN|DOMAIN|DEFINITION|WHY NEW|APPLIES TO|RELATION|PART)"
    r"[*_]*\s*:[*_]*\s*(.*)$",
    re.IGNORECASE,
)


NO_RECORD: Final = "the output has no RECORD: line"


def _decision_records(
    text: str,
) -> tuple[list[Draft], list[tuple[str, str | None, str]], dict[str, RawProposal]]:
    """The drafts of a decisions output, one per `RECORD:` line (a record with a problem
    too, so the run's counts see it), its format problems as (code, item, message), and the
    raw text of the labels APPLIES TO, RELATION and PART of each item (the first record's).
    A line with no label continues the field before it. Text before the first record is
    ignored; unlabelled text after an empty line or a code fence is a problem, so that it
    is never stored."""
    records: list[list[tuple[str, str]]] = []
    stray: list[list[str]] = []  # each record's unlabelled lines that belong to no field
    gap = False  # an empty line or a code fence since the last line of a field
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("```"):
            gap = True
            continue
        m = _RECORD_LABEL.match(line)
        label = m.group(1).upper() if m else None
        if label == "RECORD":
            assert m is not None
            records.append([("RECORD", m.group(2).strip().strip("`").strip())])
            stray.append([])
        elif not records:
            pass  # text before the first record
        elif m and label:
            records[-1].append((label, m.group(2).strip()))
        elif len(records[-1]) == 1:
            stray[-1].append(f"the line `{line}` has no known label")
        elif gap:
            stray[-1].append(
                f"the text `{line}` is outside a field; write each field on its own lines,"
                " with no empty line inside it"
            )
        else:  # a continuation of the field before it
            name, value = records[-1][-1]
            records[-1][-1] = (name, f"{value}\n{line}".strip())
        gap = False
    if not records:
        return [], [("decisions-format", None, NO_RECORD)], {}
    drafts: list[Draft] = []
    raws: dict[str, RawProposal] = {}
    problems: list[tuple[str, str | None, str]] = []
    for fields, notes in zip(records, stray, strict=True):
        item = fields[0][1]
        if not item:
            problems.append(("decisions-format", None, "a RECORD: line has no item id"))
            continue
        problems += [("decisions-format", item, f"{item}: {n}") for n in notes]
        values = {label: [v for x, v in fields[1:] if x == label] for label in _RECORD_FIELDS}
        for label in _RECORD_FIELDS:
            if not any(values[label]):
                problems.append(("decisions-format", item, f"{item} has no {label}"))
            elif len(values[label]) > 1:
                problems.append(("decisions-format", item, f"{item} has {label} twice"))
        pairs = [(x, v) for x, v in fields[1:] if x in ("ALTERNATIVE", "REJECTED BECAUSE")]
        options = tuple((pairs[k][1], pairs[k + 1][1]) for k in range(0, len(pairs) - 1, 2))
        if len(pairs) % 2 or any(
            x != want or not v
            for (x, v), want in zip(pairs, ("ALTERNATIVE", "REJECTED BECAUSE") * len(pairs))
        ):
            problems.append(
                (
                    "decisions-format",
                    item,
                    (
                        f"{item}: each ALTERNATIVE needs one REJECTED BECAUSE line after it,"
                        " or remove the ALTERNATIVE line if the document names no alternative"
                    ),
                )
            )
        first = {label: (values[label] or [""])[0] for label in _RECORD_FIELDS}
        for label in _SCOPE_FIELDS:
            if sum(x == label for x, _ in fields[1:]) > 1:
                problems.append(("decisions-format", item, f"{item} has {label} twice"))
        found = [next((v for y, v in fields[1:] if y == x), None) for x in _SCOPE_FIELDS]
        raws.setdefault(item, RawProposal(*found))
        proposal = {x: next((v for y, v in fields[1:] if y == x), "") for x in _PROPOSAL_FIELDS}
        new_domain = None
        if all(proposal.values()):
            new_domain = NewDomain(
                proposal["NEW DOMAIN"].strip("`").strip(),
                proposal["DEFINITION"],
                proposal["WHY NEW"],
            )
        elif any(proposal.values()):
            problems.append(
                (
                    "decisions-new-domain",
                    item,
                    f"{item}: a proposal needs NEW DOMAIN, DEFINITION and WHY NEW",
                )
            )
        drafts.append(
            Draft(
                item=item,
                scenario=first["SCENARIO"],
                decision=first["DECISION"],
                reasoning=first["RATIONALE"],  # the record keeps its name `reasoning`
                options_considered=options,
                consequences=first["CONSEQUENCES"],
                domain=first["DOMAIN"].strip("`").strip(),
                new_domain=new_domain,
            )
        )
    return drafts, problems, raws


#: The decisions verb's output: one text field of labelled records (decisions-system.md),
#: which `_decision_records` parses. Never an array of objects: with one, the API refused
#: the turn as `reasoning_extraction` in 11 of 15 runs, with one text field in 0 of 15
#: (MERIDIAN-86).
_DECISIONS_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["records"],
    "properties": {"records": _TEXT},
}


class _ShortRuns:
    """The PRD draft, extract, decisions and lookup runs: an object that the runner holds.
    `sweep` records the decisions in Binnacle (None: no decisions run). Concurrency: it keeps
    no state of a run."""

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        sessions: _Sessions,
        sweep: DecisionSweep | None,
        scopes: DocumentScopes | None = None,
        awaiting: AwaitingDesign | None = None,
        decisions: RunDecisions | None = None,
        project_system: ProjectSystemName | None = None,
    ) -> None:
        self._project_system = project_system
        self._run_decisions = decisions
        self._service = service
        self._declaration = declaration
        self._sessions = sessions
        self._sweep = sweep
        self._scopes = scopes  # None: no label of scope is asked
        self._awaiting = awaiting  # None: no waiting decision is offered
        self._draft = _built(
            lambda: _Verb(
                _head(declaration, "prd") + prd_draft_system(),
                output_schema(declaration, "prd"),
                retry_prompt,
                repair_prompt,
            )
        )
        self._extract = _built(
            lambda: _Verb(
                _head(declaration, "frd") + extract_system(),
                revise_schema(declaration, "frd"),
                revise_retry_prompt,
                revise_repair_prompt,
            )
        )
        self._decisions = _built(
            lambda: _Verb(
                decisions_system(),
                _DECISIONS_SCHEMA,
                decisions_retry_prompt,
                decisions_repair_prompt,
            )
        )

    async def run_lookup(
        self,
        run: RunRow,
        suggestion: SuggestionRow,
        fact: str,
        scope: WebScope,
        mode: Literal["gated", "observed", "url"],
    ) -> RunRow:
        """Do the work of lookup run `run`, as `run_prd_draft` does. The verdict goes on the
        section of the suggestion's first change as one item; a URL lookup of a fact that has
        an item from an earlier lookup replies on that item, and a `contradicted` verdict also
        raises a new finding."""
        verb = _Verb(lookup_system(mode), LOOKUP_SCHEMA, lookup_retry_prompt, lookup_repair_prompt)
        use = {
            "gated": f"Use only this approved query: {scope.value}",
            "observed": "Pick your own queries.",
            "url": f"Read only this page: {scope.value}",
        }[mode]

        async def first_prompt() -> tuple[str, _Verb]:
            return lookup_prompt(fact, suggestion.reason, use), verb

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> object:
            if problems := check_lookup(output):
                raise ChecksFailed(
                    [
                        DocFinding(
                            code="lookup-output", section=None, item=None, field=None, message=p
                        )
                        for p in problems
                    ]
                )
            calls = await session.web_calls()
            section = str(suggestion.changes[0]["section"])
            earlier = (
                await self._earlier_item(run.document_id, fact) if scope.kind == "url" else None
            )
            if earlier is None:
                await self._service.raise_items(
                    run.document_id,
                    [lookup_item(section, fact, output, calls)],
                    engine_actor(),
                    run_id=run.id,
                )
            else:
                await self._service.reply(
                    earlier, lookup_note(fact, output, calls), engine_actor(), run_id=run.id
                )
                if output["verdict"] == "contradicted":
                    await self._service.raise_items(
                        run.document_id,
                        [lookup_item(section, fact, output, calls)],
                        engine_actor(),
                        run_id=run.id,
                    )
            await self._service.succeed_run(run.id, run.document_id, attempt, usage)
            return None

        return await self._sessions.attempts(run, first_prompt, submit, web=scope)

    async def _earlier_item(self, document_id: UUID, fact: str) -> UUID | None:
        """The newest thread that an earlier lookup of `fact` raised: its first message is the
        engine's and has the fact's line."""
        messages = await self._service.thread_messages(document_id)
        first: dict[UUID, ThreadMessageRow] = {}
        for message in messages:
            first.setdefault(message.thread_id, message)
        mine = [
            t.id
            for t in await self._service.threads(document_id)
            if (m := first.get(t.id)) is not None
            and m.author == engine_actor().as_str()
            and fact_line(fact) in m.body.splitlines()
        ]
        return mine[-1] if mine else None  # threads come oldest first

    async def run_prd_draft(
        self, run: RunRow, research_skip: tuple[str | Mapping[str, str], Actor] | None = None
    ) -> RunRow:
        """Do the work of `run` and return its final row.

        Attempt 1 sends the title and brief. A turn with no structured output, or output
        that fails the checks, is an attempt; the reason or the findings go back in the
        same session, up to the verb's `max_attempts`. Any other error fails the run with
        `"<type>: <message>"`. The session is always closed. Does not raise for a failed
        run; a run already ended elsewhere (failed at restart) is logged and left as is.
        """

        async def first_prompt() -> tuple[str, _Verb]:
            view = await self._service.document_view(run.document_id)
            doc = view.document
            prompt = prd_draft_prompt(doc.title, doc.brief_problem or "", doc.brief_proposal or "")
            if part := await project_system(self._project_system, doc):
                prompt += "\n\n" + part
            if part := await decisions_in_force(self._run_decisions, doc.id):
                prompt += "\n\n" + part
            # the research before the draft (research.md §4.7): the claims of revision 1
            if view.latest_revision is not None:
                stored = StoredContent.model_validate(view.latest_revision.content)
                claims = [  # a skipped claim states no fact
                    c
                    for c in stored.structured.get(RESEARCH_SECTION, ())
                    if c.get("status") != "skipped"
                ]
                if claims:
                    shown = [{k: v for k, v in c.items() if k not in ("block_id", "authored_by")}
                             for c in claims]  # fmt: skip
                    prompt += "\n\n" + prd_draft_research_part(_json(shown))
                if answers := await self._research_answers(
                    run.document_id, stored.section_headers.get(RESEARCH_SECTION)
                ):
                    prompt += "\n\n" + prd_draft_answers_part(_json(answers))
            return prompt, self._draft

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> object:
            return await self._service.submit_draft(
                run.document_id,
                output,
                agent(),
                run_id=run.id,
                attempts=attempt,
                usage=usage,
                research_skip=research_skip,
            )

        return await self._sessions.attempts(run, first_prompt, submit)

    async def _research_answers(
        self, document_id: UUID, header: str | None
    ) -> list[dict[str, object]]:
        """Each question on the Research section (`header`) that the owner answered, with the
        owner's replies, oldest first."""
        if header is None:
            return []
        messages: dict[UUID, list[ThreadMessageRow]] = {}
        for message in await self._service.thread_messages(document_id):
            messages.setdefault(message.thread_id, []).append(message)
        answers: list[dict[str, object]] = []
        for t in await self._service.threads(document_id):
            if t.kind != "question" or t.block_id != header or t.id not in messages:
                continue
            first, *rest = messages[t.id]  # the first message is the question
            owner = [m.body for m in rest if m.author.startswith("human:")]
            if owner:
                answers.append({"question": first.body, "answer": owner})
        return answers

    async def run_extract(self, run: RunRow, operator: Actor) -> RunRow:
        """Do the work of extract run `run` on a PRD, as `run_prd_draft` does. Attempt 1
        sends the PRD's latest revision (ratified) with its block markers; the output is
        an FRD revise's, and `submit_extraction` creates the FRD from it, its revision 1
        saved by `operator`. A goal no feature claims goes back as a finding."""

        async def first_prompt() -> tuple[str, _Verb]:
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_extract` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            markdown = render_markdown(self._declaration, view.document.title, stored)
            prompt = extract_prompt(markdown)
            if part := await decisions_in_force(self._run_decisions, run.document_id):
                prompt += "\n\n" + part
            return prompt, self._extract

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> object:
            return await self._service.submit_extraction(
                run.document_id,
                *_suggestions(output),
                agent(),
                operator=operator,
                run_id=run.id,
                attempts=attempt,
                usage=usage,
            )

        return await self._sessions.attempts(run, first_prompt, submit)

    async def waiting(self, document_id: UUID) -> list[Decision]:
        """The decisions that wait for the scope of this design, as `AwaitingDesign.offered`
        decides; none when no `AwaitingDesign` or no scopes are wired."""
        if self._awaiting is None or self._scopes is None:
            return []
        return await self._awaiting.offered(document_id, await self._scopes.of(document_id))

    async def run_decisions(
        self,
        run: RunRow,
        items: Sequence[SweepItem],
        sources: _Sources | None = None,
        waiting: Sequence[Decision] = (),
    ) -> RunRow:
        """Do the work of decisions run `run`, as `run_extract` does. Attempt 1 sends the
        ratified revision the run is based on and `items` as JSON; the output's text is
        parsed (`_decision_records`) and checked (each record has every field, each item
        has one record, no other item has one), recorded in Binnacle, and the
        run marked succeeded. A Binnacle error fails the run; a new run skips what is
        recorded. `waiting` are the decisions that wait for the scope of this design (the TDD's
        scope is not None): each gets a WAITING record after the last RECORD, and its proposal
        is stored once the items are recorded."""
        assert self._sweep is not None
        sweep = self._sweep
        wanted = [i.item_id for i in items]
        known = await sweep.known_domains()  # one read for the whole run
        names = [n for n, _ in known]
        scope = await self._scopes.of(run.document_id) if self._scopes else None
        promoted = await sweep.promoted_for(scope.ids()) if scope else []
        targets = target_ids(promoted)

        async def first_prompt() -> tuple[str, _Verb]:
            assert run.base_revision_id is not None
            doc = (await self._service.document_view(run.document_id)).document
            stored = await self._service.stored_revision(run.base_revision_id)
            markdown = render_markdown(self._declaration, doc.title, stored)
            listed = [
                {
                    "item": i.item_id,
                    "fields": dict(i.fields),
                    "alternatives": [{"item": a, "why_rejected": why} for a, why in i.alternatives],
                }
                for i in items
            ]
            return decisions_prompt(
                markdown,
                _json(listed),
                _json([{"domain": n, "definition": d} for n, d in known]),
                _json(scope_input(scope)),
                _json(promoted_input(promoted, scope)),
                _json(waiting_input(waiting)),
            ), self._decisions

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> object:
            raw = output["records"]
            assert isinstance(raw, str)  # the schema's shape
            head, tail = split_waiting(raw)
            drafts, problems, raws = _decision_records(head)
            if not wanted:  # a run with only WAITING records has no RECORD
                problems = [p for p in problems if p[2] != NO_RECORD]
            counts = {i: sum(d.item == i for d in drafts) for i in {d.item for d in drafts}}
            for d in drafts:
                if d.domain and d.domain not in dict(known):  # empty: a format problem
                    problems.append(
                        (
                            "decisions-domain",
                            d.item,
                            (
                                f"{d.item}: DOMAIN `{d.domain}` is not a registered domain;"
                                f" use one of: {', '.join(n for n, _ in known)}"
                            ),
                        )
                    )
                if d.new_domain is None:
                    continue
                name = d.new_domain.name
                if (same := registered_as(name, names)) is not None:
                    message = (
                        f"{d.item}: the domain `{same}` exists already;"
                        " write it in DOMAIN and remove NEW DOMAIN"
                    )
                elif name_problem(name, ()) == "bad":
                    message = (
                        f"{d.item}: NEW DOMAIN `{name}` must have lowercase letters,"
                        " digits and hyphens only"
                    )
                else:
                    continue
                problems.append(("decisions-new-domain", d.item, message))
            for k, d in enumerate(drafts):
                got = resolve(raws.get(d.item, RawProposal(None, None, None)), scope, targets)
                if isinstance(got, list):
                    problems += [(c, d.item, f"{d.item}: {m}") for c, m in got]
                else:
                    drafts[k] = replace(d, proposal=got)
            answers, found = waiting_records(tail)
            problems += found
            offered = {d.decision_id for d in waiting}
            proposals: dict[UUID, ScopeProposal] = {}
            for did, answer in answers.items():
                if did not in offered:
                    problems.append(
                        (
                            "decisions-waiting-unknown",
                            str(did),
                            f"{did} is not a waiting decision to record",
                        )
                    )
                elif isinstance(got := resolve(answer, scope, targets), list):
                    problems += [(c, str(did), f"{did}: {m}") for c, m in got]
                elif got is not None:
                    proposals[did] = got
            problems += [
                ("decisions-waiting-missing", str(i), f"{i} has no WAITING record")
                for i in offered - answers.keys()
            ]
            problems += [
                ("decisions-missing", i, f"{i} has no record") for i in wanted if i not in counts
            ]
            problems += [
                ("decisions-unknown", i, f"{i} is not a decision to record")
                for i in counts
                if i not in wanted
            ]
            problems += [
                ("decisions-twice", i, f"{i} has more than one record")
                for i, n in counts.items()
                if n > 1
            ]
            if problems:
                raise ChecksFailed(
                    [
                        DocFinding(code=c, section=None, item=i, field=None, message=m)
                        for c, i, m in problems
                    ]
                )
            doc = (await self._service.document_view(run.document_id)).document
            await sweep.record(
                document_id=run.document_id,
                title=doc.title,
                run_id=run.id,
                items=items,
                drafts=drafts,
            )
            if self._awaiting is not None:
                await self._awaiting.propose(proposals)
            await self._service.succeed_run(run.id, run.document_id, attempt, usage)
            return None

        return await self._sessions.attempts(run, first_prompt, submit, sources)
