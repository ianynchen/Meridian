"""The surprising examples of a review of an FRD (MERIDIAN-295): the requirements to examine, the
session with its input and the checks of its output, and the items. The rules of an example are in
`authoring/examples.py`."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final
from uuid import UUID, uuid4

from meridian.application.assistants.budget import ReadBudget
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.passes import _RATE_LEAST, _Passes
from meridian.application.assistants.prompts import _json, examples_prompt
from meridian.application.authoring import render_markdown
from meridian.application.authoring.content import CONTROL_CHARS
from meridian.application.authoring.examples import (
    Example,
    criterion_change,
    note_of,
    read_of,
    to_examine,
)
from meridian.application.authoring.render import quotable_texts, quoted
from meridian.application.identity import agent
from meridian.application.ports import RunRow, ThreadRow
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import type_name

logger = logging.getLogger(__name__)

#: The session's own time cap, in seconds.
_EXAMPLE_SECONDS = 300.0
_MOST: Final = 5
#: The parts of an earlier example that the session reads, with its state and its reason.
_EARLIER: Final = ("requirement", "given", "when", "then")


@dataclass(frozen=True)
class Examined:
    """What a review of an FRD does with the examples."""

    examples: list[Example]
    session_id: str | None = None  # the session that found them
    usage: dict[str, object] | None = None  # `usage["examples"]`; None: no session
    withdraw: frozenset[UUID] = frozenset()  # the open examples that are out of date

    def items(self) -> list[dict[str, object]]:
        """Each example as a new item of the review, in their order."""
        return [
            {
                "kind": "question",
                "rating": "blocking",
                "section": "functional-requirements",
                "item": e.requirement,
                "note": note_of(e),
                "session": self.session_id,
            }
            for e in self.examples
        ]


async def _requirements(
    passes: _Passes,
    run: RunRow,
    stored: StoredContent,
    examples: Sequence[tuple[Example, ThreadRow]],
    stale: Sequence[UUID],
) -> list[str]:
    """The requirements that review run `run` examines (`to_examine`). The base is the later
    revision of two: that of the newest review whose session succeeded, and that of the last
    ratification. With no base, `to_examine` takes every requirement. An example that was
    withdrawn after the base counts as a stale one: no session examined its requirement since."""
    service, document_id = passes._service, run.document_id
    bases = {
        r.base_revision_id
        for r in await service.runs_for(document_id)
        if r.is_a("review")
        and r.state == "succeeded"
        and isinstance(usage := (r.usage or {}).get("examples"), Mapping)
        and usage["state"] == "ok"
    }
    if (ratified := await service.latest_ratification(document_id)) is not None:
        bases.add(ratified.revision_id)
    order = [r.id for r in await service.revisions(document_id)]
    base = next((r for r in reversed(order) if r in bases), None)
    changed = None if base is None else await service.changed_since(document_id, base)
    after = set(order if base is None else order[order.index(base) + 1 :])
    again = {
        e.requirement
        for e, t in examples
        if t.id in stale or (t.state == "withdrawn" and t.decided_on_revision in after)
    }
    return to_examine(stored, changed, [(e, t.state) for e, t in examples], again)


async def examine(
    passes: _Passes,
    run: RunRow,
    stored: StoredContent,
    items: Sequence[Mapping[str, object]],
    deadline: float | None,
    on: bool,
) -> Examined:
    """The examples of review run `run` on the FRD `stored`, whose new items are `items`: one
    session (`find_examples`), when the switch is `on` and there is a requirement to examine. The
    stale examples are withdrawn, but not when the session failed: then the next review examines
    the same requirements. It never raises."""
    service = passes._service
    try:
        threads = await service.threads(run.document_id)
        examples = [(e, t) for t in threads if (e := Example.of(t)) is not None]
        stale = [
            t.id for _, t in examples if t.state == "open" and not await service.example_current(t)
        ]
        requirements = await _requirements(passes, run, stored, examples, stale) if on else []
        if not requirements:
            return Examined([], withdraw=frozenset(stale))
        ancestors = await service.ancestors(run.document_id)
    except Exception as exc:  # the review goes on with its own items
        logger.exception("run %s: the examples were not made", run.id)
        reason = f"{type(exc).__name__}: {exc}"
        return Examined(
            [], usage={**_record(0), "state": "failed", "reason": reason} if on else None
        )
    session_id = str(uuid4())
    found, usage = await find_examples(
        passes,
        run,
        stored,
        ancestors,
        requirements,
        items,
        [t for _, t in examples],
        deadline,
        session_id,
    )
    if usage["state"] != "ok":
        return Examined([], usage=usage)
    return Examined(found, session_id, usage, frozenset(stale))


def _record(requirements: int) -> dict[str, object]:
    """`usage["examples"]` with no result yet, for a number of requirements."""
    return {"requirements": requirements, "examples": 0, "dropped": [], "tokens": {}}


def _over(requirements: Sequence[tuple[int, str]]) -> dict[int, str]:
    """The problem of each example (its number and its requirement, in order) that comes after
    another one of its requirement, or after `_MOST` others."""
    kept: set[str] = set()
    problems: dict[int, str] = {}
    for n, requirement in requirements:
        if requirement in kept:
            problems[n] = f"{requirement} has an example already; give one for a requirement"
        elif len(kept) == _MOST:
            problems[n] = f"there are more than {_MOST} examples; give the best {_MOST}"
        else:
            kept.add(requirement)
    return problems


async def find_examples(
    passes: _Passes,
    run: RunRow,
    stored: StoredContent,
    ancestors: Mapping[str, StoredContent],
    requirements: Sequence[str],
    items: Sequence[Mapping[str, object]],
    earlier: Sequence[ThreadRow],
    deadline: float | None,
    session_id: str | None = None,
) -> tuple[list[Example], dict[str, object]]:
    """The surprising examples of review run `run` on the FRD `stored`: one `examples` session
    examines `requirements`, with the review's new `items` and each `earlier` example (its
    item) with the state and the reason of its close. An example that fails a check gets one repair turn; one that still fails is dropped
    alone. Returns the examples and `usage["examples"]`: the number of requirements and of
    examples, the dropped ones (`n`, `problems`), the tokens and the state. The session's time is
    at most `_EXAMPLE_SECONDS` and leaves `_RATE_LEAST` of `deadline` (loop time; None: no cap)
    for the rating pass. `session_id` is the id that the items name. It never raises: a failure
    gives no examples, the state `failed` and the reason."""
    decl, service = passes._declaration, passes._service
    rules = decl.normalization
    tokens: dict[str, object] = {}
    record = {**_record(len(requirements)), "tokens": tokens}
    texts = [t for content in (stored, *ancestors.values()) for t in quotable_texts(decl, content)]

    async def failures(given: Sequence[Example]) -> dict[int, list[str]]:
        """The problems of each example alone, by its number."""
        found: dict[int, list[str]] = {}
        for n, example in enumerate(given, 1):
            parts = {k: v for k, v in example.as_json().items() if isinstance(v, str)}
            problems = [f"{k} is empty" for k, v in parts.items() if not v.strip()]
            problems += [
                f"{k} contains a control character (only tab and newline)"
                for k, v in parts.items()
                if CONTROL_CHARS.search(v)
            ]
            if example.requirement not in requirements:
                problems.append(f"{example.requirement} is not in the list to examine")
            if not quoted(example.quote, texts, rules):
                problems.append(
                    f"the quote {example.quote!r} is not in the text of the document or its parents"
                )
            # the checks of the save that "Correct" makes
            change = [("", [criterion_change(example)])]
            for f in await service.suggestion_findings(run.document_id, change, agent()):
                problems.append(f.message.removeprefix("suggestion 1: "))
            if problems:
                found[n] = problems
        return found

    def examples_of(given: Sequence[Mapping[str, object]]) -> list[Example]:
        return [
            Example(
                **{k: str(v) for k, v in g.items()},
                read=read_of(stored, str(g["requirement"]), rules),
            )
            for g in given
        ]

    repaired = False
    last: list[Mapping[str, object]] | None = None  # the last output with the schema's shape

    async def check(given: list[Mapping[str, object]]) -> list[str]:
        nonlocal repaired, last
        last = given
        if repaired:  # one repair turn; then an example that still fails is dropped alone
            return []
        repaired = True
        examples = examples_of(given)
        found = await failures(examples)
        for n, problem in _over([(n, e.requirement) for n, e in enumerate(examples, 1)]).items():
            found.setdefault(n, []).append(problem)
        return [f"example {n}: {p}" for n in sorted(found) for p in found[n]]

    try:
        title = (await service.document_view(run.document_id)).document.title
        parents = "\n\n".join(  # the ids that `read_items` takes, each with its first words
            render_markdown(decl, f"{title}: the {type_name(above)}", content, full=())
            for above, content in ancestors.items()
        )
        listed = [
            {"n": n, **{k: i.get(k) for k in ("section", "item", "note")}}
            for n, i in enumerate(items, 1)
        ]
        before = [
            {k: getattr(e, k) for k in _EARLIER}
            | {"state": t.state, "state_reason": t.state_reason}
            for t in earlier
            if (e := Example.of(t)) is not None
        ]
        reads = ItemReads(decl, title, stored, ancestors, ReadBudget(passes._read("examples")))
        given = await passes._side_session(
            "examples",
            "examples session",
            passes._examples,
            lambda: examples_prompt(
                render_markdown(decl, title, stored),
                parents,
                _json(list(requirements)),
                _json(listed),
                _json(before),
            ),
            "examples",
            check,
            None if deadline is None else deadline - _RATE_LEAST,
            tokens,
            (reads.tool(),),
            seconds=_EXAMPLE_SECONDS,
            session_id=session_id,
        )
        if isinstance(given, str) and last is not None:
            given = last  # its repair was the last turn: each example that fails is dropped alone
        if isinstance(given, str):
            return [], {**record, "state": "failed", "reason": given}
        examples = examples_of(given)
        failed = await failures(examples)
    except Exception as exc:  # the review goes on with its own items
        logger.exception("run %s: the examples session failed", run.id)
        return [], {**record, "state": "failed", "reason": f"{type(exc).__name__}: {exc}"}
    good = [(n, e.requirement) for n, e in enumerate(examples, 1) if n not in failed]
    failed |= {n: [problem] for n, problem in _over(good).items()}
    kept = [e for n, e in enumerate(examples, 1) if n not in failed]
    dropped = [{"n": n, "problems": failed[n]} for n in sorted(failed)]
    return kept, {**record, "examples": len(kept), "dropped": dropped, "state": "ok"}
