"""The session that finds surprising examples in an FRD (MERIDIAN-295): its input and the
checks of its output. The rules of an example are in `authoring/examples.py`."""

import logging
from collections.abc import Mapping, Sequence
from typing import Final

from meridian.application.assistants.budget import ReadBudget
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.passes import _RATE_LEAST, _Passes
from meridian.application.assistants.prompts import _json, examples_prompt
from meridian.application.authoring import render_markdown
from meridian.application.authoring.content import CONTROL_CHARS
from meridian.application.authoring.examples import Example, criterion_change, read_of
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
) -> tuple[list[Example], dict[str, object]]:
    """The surprising examples of review run `run` on the FRD `stored`: one `examples` session
    examines `requirements`, with the review's new `items` and each `earlier` example (its
    item) with the state and the reason of its close. An example that fails a check gets one repair turn; one that still fails is dropped
    alone. Returns the examples and `usage["examples"]`: the number of requirements and of
    examples, the dropped ones (`n`, `problems`), the tokens and the state. The session's time is
    at most `_EXAMPLE_SECONDS` and leaves `_RATE_LEAST` of `deadline` (loop time; None: no cap)
    for the rating pass. It never raises: a failure gives no examples, the state `failed` and the
    reason."""
    decl, service = passes._declaration, passes._service
    rules = decl.normalization
    tokens: dict[str, object] = {}
    record: dict[str, object] = {
        "requirements": len(requirements), "examples": 0, "dropped": [], "tokens": tokens,
    }  # fmt: skip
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
