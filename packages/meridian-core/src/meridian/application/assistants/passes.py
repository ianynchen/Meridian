"""The side passes of the agent runner: the rating pass (rating-pass §3), the completeness
pass (completeness-pass §3), the explain session (readable-items §3) and the owner brief
session (owner-brief §3). Each is one side session (`_Passes._side_session`) with its prompt
input, its checks and what code stores. A pass never fails the run that calls it.

`_Passes` is an object that the runner (`DraftRunner._passes`), its review run and its revise
run hold: it has its own state and builds its own verbs.
"""

import asyncio
import inspect
import json
import logging
import re
from collections.abc import (
    Awaitable,
    Callable,
    Collection,
    Mapping,
    Sequence,
)
from uuid import UUID, uuid4

from meridian.application.assistants.actions.table import limits_for
from meridian.application.assistants.budget import (
    ReadBudget,
    ToolNotAllowed,
    fit,
    governed,
    size_for,
)
from meridian.application.assistants.engine import AgentEngine, AgentSession, EngineTool
from meridian.application.assistants.item_reads import ItemReads
from meridian.application.assistants.prompts import (
    _json,
    builder_retry_prompt,
    complete_prompt,
    complete_repair_prompt,
    complete_system,
    examples_repair_prompt,
    examples_system,
    executor_prompt,
    executor_system,
    explain_prompt,
    explain_repair_prompt,
    explain_system,
    owner_brief_prompt,
    owner_brief_repair_prompt,
    owner_brief_system,
    prompt_record,
    rate_prompt,
    rate_repair_prompt,
    rate_system,
    repair_prompt,
    session_prompts,
    ste_system,
)
from meridian.application.assistants.run_scope import run_step
from meridian.application.assistants.sessions import (
    _built,
    _Verb,
    add_usage,
)
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring import (
    render_markdown,
)
from meridian.application.authoring.content import CONTROL_CHARS, review_item_findings
from meridian.application.authoring.render import folded, quotable_places, quotable_texts, quoted
from meridian.application.authoring.service import (
    AuthoringService,
    listed,
)
from meridian.application.docmodel import (
    ItemGraph,
    builder_schema,
    complete_schema,
    examples_schema,
    explain_schema,
    item_graph,
    rate_schema,
    work_order_section,
)
from meridian.application.docmodel.integration import integration_work_order_section
from meridian.application.docmodel.work_orders import TIER_FIELDS, named_ids
from meridian.application.identity import engine as engine_actor
from meridian.application.ports import (
    RunRow,
)
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import (
    Declaration,
    DocFinding,
    Normalization,
    type_name,
)

logger = logging.getLogger(__name__)

#: The start of the note of a finding that the quote rule set advisory (design-review-loop §6).
_QUOTE_NOT_FOUND = "(quote not found) "


def _quote_rule(
    items: Sequence[Mapping[str, object]],
    texts: Sequence[str],
    far: Sequence[str],
    rules: Normalization,
    false_claims: Sequence[str] = (),
    decisions: Sequence[str] = (),
) -> tuple[list[dict[str, object]], list[DocFinding]]:
    """The quote rule of a review (design-review-loop §6) on the model's new `items`: an item
    whose `quote` is not in `texts` (the document; for a routed item, `far` too, the
    ancestors) is set advisory and its note starts with `_QUOTE_NOT_FOUND`. A routed item
    (`parent_item`) gets a repair finding `review-quote-missing` instead, so that it reaches
    the parent with the parent's own words. A `conflict` needs both
    quotes, in either order: one so, the other in `texts`, `far` or `decisions` (the folded
    lines of the decisions that the prompt showed: they hold a second quote only). Code
    findings are not given here."""
    everything = [*texts, *far]

    def held(quote: object, where: Sequence[str]) -> bool:
        return isinstance(quote, str) and quoted(quote, where, rules)

    out: list[dict[str, object]] = []
    problems: list[DocFinding] = []
    for n, item in enumerate(items, 1):
        one, other = item.get("quote"), item.get("quote_other")
        own = everything if item.get("parent_item") else texts
        found = (
            any(
                held(a, own) and held(b, [*everything, *decisions])
                for a, b in ((one, other), (other, one))
            )
            if item.get("class") == "conflict"
            else held(one, own)
        ) or any(  # a false claim's finding quotes the claim, with no second document quote
            held(c, [folded(one, rules)]) for c in false_claims
        )
        if found:
            out.append(dict(item))
        elif item.get("parent_item"):
            out.append(dict(item))
            other_part = (
                ", and the other text in `quote_other`, from this document, its parents or a"
                " decision that the prompt gives"
                if item.get("class") == "conflict"
                else ""
            )
            message = (
                f"new item {n}: the quote {one!r} is not in the text of this document or its parents; give"
                f" the exact words of the parent item{other_part}"
            )
            problems.append(
                DocFinding(
                    code="review-quote-missing",
                    section=None,
                    item=None,
                    field=None,
                    message=message,
                )
            )
        else:
            out.append(
                {**item, "rating": "advisory", "note": f"{_QUOTE_NOT_FOUND}{item.get('note')}"}
            )
    return out, problems


#: The completeness session's own time cap, in seconds (completeness-pass §3.1).
_COMPLETE_SECONDS = 300.0
#: The start of a gap's note: the check that found it (completeness-pass §3.4).
_COMPLETE_CHECK = re.compile(r"\[complete: (endings|names|inputs|errors)\]")
#: The fields of a stored item that are not its text.
_NOT_TEXT = ("block_id", "authored_by")


def _fields(item: Mapping[str, object]) -> dict[str, object]:
    """A stored item as a prompt shows it: with no block id and no author."""
    return {k: v for k, v in item.items() if k not in _NOT_TEXT}


def _rated(item: Mapping[str, object]) -> bool:
    """Whether the rating pass rates a review's own or `agent-call` item (rating-pass §3.2):
    not one that the quote rule set advisory, and not a `goals-fit` one (a prompt rule)."""
    note = str(item.get("note"))
    return not note.startswith(_QUOTE_NOT_FOUND) and not note.startswith("[goals-fit]")


def quotes_decision(
    item: Mapping[str, object], decisions: Sequence[str], rules: Normalization
) -> bool:
    """Whether `item` is a `conflict` with a quote in `decisions`: the rating pass does not
    rate it, as its rating is a rule of the prompt (like `_rated`)."""
    return item.get("class") == "conflict" and any(
        isinstance(q, str) and quoted(q, decisions, rules)
        for q in (item.get("quote"), item.get("quote_other"))
    )


def _entry_text(
    content: StoredContent | None, section: str | None, ref: str
) -> dict[str, object] | None:
    """The fields of the item `ref` names (its id, `#n`, or `<id>.<operation>`) in `section`
    of `content` (None: any section), with its section; None when there is no such item."""
    if content is None:
        return None
    for sid, entries in content.structured.items():
        if section not in (None, sid):
            continue
        for n, e in enumerate(entries, 1):
            if ref in (e.get("id"), f"#{n}") or ref.rpartition(".")[0] == e.get("id"):
                return {"section": sid, **{k: v for k, v in e.items() if k not in _NOT_TEXT}}
    return None


def _ancestor_entry(ancestors: Sequence[StoredContent], ref: str) -> dict[str, object] | None:
    """The item `ref` names on the nearest of `ancestors` (the parent first) that holds it."""
    return next((e for c in ancestors if (e := _entry_text(c, None, ref)) is not None), None)


def _rate_items(
    items: Sequence[Mapping[str, object]],
    wanted: Sequence[int],
    stored: StoredContent,
    ancestors: Sequence[StoredContent],
    budget: int | None,
) -> str:
    """The rater's input (rating-pass §3.3), JSON: for each index in `wanted`, the item's `n`
    (index + 1), class, note and quotes, and `on`, the block it is on (the item's fields; for an
    item on a whole section, its narrative text and the first line of each of its items), or
    `parent`, the item on the nearest ancestor that holds it (`ancestors`: the parent first).
    Over `budget` (the size rule), the sections' item lines go."""
    parts: list[tuple[str, str | None]] = []
    for i in wanted:
        item = items[i]
        entry: dict[str, object] = {
            "n": i + 1,
            **{k: item.get(k) for k in ("class", "note", "quote", "quote_other")},
        }
        section = str(item.get("section"))
        if (ref := item.get("parent_item")) is not None:
            parts.append((_json({**entry, "parent": _ancestor_entry(ancestors, str(ref))}), None))
        elif (ref := item.get("item")) is not None:
            parts.append((_json({**entry, "on": _entry_text(stored, section, str(ref))}), None))
        else:
            text = [b.text for b in stored.narrative.get(section, ())]
            lines = []
            for n, e in enumerate(stored.structured.get(section, ()), 1):
                first = next((v for k, v in e.items() if k not in ("id", *_NOT_TEXT)), "")
                lines.append(f"{e.get('id', f'#{n}')}: {' '.join(str(first).split())[:200]}")
            on = {"section": section, "text": text}
            parts.append(
                (_json({**entry, "on": {**on, "items": lines}}), _json({**entry, "on": on}))
            )
    texts, _ = fit(parts, budget)
    return "[\n" + ",\n".join(texts) + "\n]"


def _rating_problems(
    given: Sequence[Mapping[str, object]], numbers: Collection[int], ratings: Collection[str]
) -> list[str]:
    """The checks of a rater's output (rating-pass §3.4): one entry for each of `numbers`, a
    rating of `ratings`, and a `why` that is not empty and has no control character (the service
    refuses such a note)."""
    count = {n: sum(e.get("n") == n for e in given) for n in numbers}
    problems = [f"finding {n} has no entry" for n, c in count.items() if not c]
    problems += [f"finding {n} has {c} entries" for n, c in count.items() if c > 1]
    problems += [f"there is no finding {e.get('n')}" for e in given if e.get("n") not in count]
    problems += [
        f"finding {e.get('n')}: {e.get('rating')!r} is not a rating; give one of"
        f" {', '.join(ratings)}"
        for e in given
        if e.get("rating") not in ratings
    ]
    problems += [
        f"finding {e.get('n')}: why contains a control character (only tab and newline)"
        for e in given
        if CONTROL_CHARS.search(str(e.get("why")))
    ]
    problems += [
        f"finding {e.get('n')}: why is empty" for e in given if not str(e.get("why") or "").strip()
    ]
    return problems


#: The text an explanation gets when code dropped one of its quotes (readable-items §3.4).
_QUOTE_DROPPED = "(a quote was dropped: not in the text)"


def _explain_items(
    items: Sequence[Mapping[str, object]],
    wanted: Sequence[int],
    stored: StoredContent,
    ancestors: Sequence[StoredContent],
    budget: int | None,
) -> str:
    """The explain session's items (readable-items §3.3), JSON: each entry of `_rate_items`
    (`n`, class, note, quotes and the block it is on). Over `budget` (the size rule), the
    items' blocks (`on`, `parent`) go, item by item; the item's own fields stay."""
    parts: list[tuple[str, str | None]] = []
    for i in wanted:
        [entry] = json.loads(_rate_items(items, [i], stored, ancestors, None))
        entry = {"n": entry.pop("n"), "kind": items[i].get("kind"), **entry}  # a question too
        bare = {k: v for k, v in entry.items() if k not in ("on", "parent")}
        parts.append((_json(entry), _json(bare)))
    texts, _ = fit(parts, budget)
    return "[\n" + ",\n".join(texts) + "\n]"


def _explain_problems(given: Sequence[Mapping[str, object]], numbers: Collection[int]) -> list[str]:
    """The checks of an explain session's output that get a repair turn (readable-items §3.4):
    one entry for each of `numbers`, and no control character in its text."""
    count = {n: sum(e.get("n") == n for e in given) for n in numbers}
    problems = [f"item {n} has no entry" for n, c in count.items() if not c]
    problems += [f"item {n} has {c} entries" for n, c in count.items() if c > 1]
    problems += [f"there is no item {e.get('n')}" for e in given if e.get("n") not in count]
    for e in given:
        says = e.get("says")
        texts = [e.get(k) for k in ("background", "plain", "absent", "effect")]
        texts += offered if isinstance(offered := e.get("choices"), list) else []
        texts += (
            [v for q in says if isinstance(q, Mapping) for v in q.values()]
            if isinstance(says, list)
            else []
        )
        if any(CONTROL_CHARS.search(t) for t in texts if isinstance(t, str)):
            problems.append(
                f"item {e.get('n')}: a text contains a control character (only tab and newline)"
            )
    return problems


#: A choice that only means "another answer" (the trial of 2026-12-01: "Use another form:
#: the owner gives the exact values"). The page has "Other:" for it. A net under the prompt
#: rule: it knows these shapes only. An answer that only names the owner is real ("B: the
#: owner chooses the model"), so the net matches the whole shape, not a word.
_ANOTHER_ANSWER = re.compile(
    # the whole choice is the catch-all ("Other", "C: other", "Something else: say what")
    r"^\W*(?:[a-z0-9][:.)]\s*)?(?:other|another answer|something else|none of (?:these|the above))"
    r"(?:\W*$|\s*:)"
    # or it hands the answer back ("Use another form: the owner gives the exact values")
    r"|^\W*(?:[a-z0-9][:.)]\s*)?use another \w+(?: \w+)?: the owner"
    r" (?:gives|decides|chooses|names|writes)\b",
    re.IGNORECASE,
)


def _explanation(
    entry: Mapping[str, object],
    texts: Sequence[str],
    in_item: Callable[[str, str], bool],
    rules: Normalization,
) -> tuple[dict[str, object], list[str]]:
    """The stored explanation of an explain session's `entry` (readable-items §3.4, §3.5): the
    four parts, without `n`. A `says` quote that is in none of `texts` is dropped, and `absent`
    ends with `_QUOTE_DROPPED`; a quote keeps its id only when `in_item(id, quote)`, else its
    id is None. Returns the explanation and the dropped quotes."""
    says: list[dict[str, object]] = []
    dropped: list[str] = []
    for q in entry["says"]:  # type: ignore[attr-defined]  # the schema's shape
        quote, at = str(q["quote"]), q["id"]
        if not quoted(quote, texts, rules):
            dropped.append(quote)
            continue
        says.append(
            {"id": at if at is not None and in_item(str(at), quote) else None, "quote": quote}
        )
    absent = entry.get("absent")
    if dropped:
        absent = f"{absent} {_QUOTE_DROPPED}" if absent else _QUOTE_DROPPED
    parts = {k: entry.get(k) for k in ("background", "plain")}
    offered = entry.get("choices")
    choices = (
        [c.strip() for c in offered if isinstance(c, str) and c.strip()]
        if isinstance(offered, list)
        else []
    )
    explanation: dict[str, object] = {
        **parts,
        "says": says,
        "absent": absent,
        "effect": entry.get("effect"),
    }
    # The page keys a button by its text, and it adds "Other:" with a text box itself.
    choices = [
        c
        for c in dict.fromkeys(choices)
        # an exact value (a number, or code text) makes it a real answer
        if not _ANOTHER_ANSWER.search(c) or re.search(r"[0-9`]", c.split(":", 1)[-1])
    ]
    if choices:  # one answer is a choice too: the owner takes it, or writes another one
        explanation["choices"] = choices
    return explanation, dropped


#: The parts of an owner brief, each with the least and the most statements (owner-brief §3.3).
_BRIEF_PARTS = {
    "what": (3, 5),
    "how": (3, 8),
    "decisions": (0, 8),
    "risks": (0, 5),
    "not_built": (0, 5),
}
#: The text parts of an owner brief's entries: no item id in them (owner-brief §3.4).
_BRIEF_TEXTS = ("text", "background", "choice", "effect")
#: The document types whose review writes an owner brief (owner-brief §3.1).
_BRIEF_TYPES = frozenset({"tdd", "low-level-tdd"})


def _closed(properties: dict[str, object]) -> dict[str, object]:
    """A JSON Schema object in strict-mode style: closed, every property required."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(properties),
    }


_CITES = {"type": "array", "items": {"type": "string"}}
_STATEMENTS = {
    "type": "array",
    "items": _closed({"text": {"type": "string"}, "cites": _CITES}),
}
#: An owner brief session's output (owner-brief §3.3): a list of one brief; each statement
#: `{text, cites}` (`cites`: block ids), each decision `{id, background, choice, effect, cites}`.
_OWNER_BRIEF_SCHEMA = _closed(
    {
        "owner_brief": {
            "type": "array",
            "items": _closed(
                {
                    **{part: _STATEMENTS for part in _BRIEF_PARTS},
                    "decisions": {
                        "type": "array",
                        "items": _closed(
                            {
                                **{k: {"type": "string"} for k in ("id", *_BRIEF_TEXTS[1:])},
                                "cites": _CITES,
                            }
                        ),
                    },
                }
            ),
        }
    }
)


def _owner_brief_problems(given: Sequence[Mapping[str, object]], graph: ItemGraph) -> list[str]:
    """The checks of an owner brief session's output that get a repair turn (owner-brief §3.4):
    a list of one, every part present with its count, and no control character and no id (an
    item id or a block id of `graph`, the document's and its ancestors') in a text part."""
    label = {block: item for item, block in graph.ids.items()}
    if len(given) != 1:
        return [f"the list has {len(given)} entries; give 1"]
    problems: list[str] = []
    for part, (least, most) in _BRIEF_PARTS.items():
        entries = given[0].get(part)
        if not isinstance(entries, list):
            problems.append(f"{part} is missing")
            continue
        if not least <= len(entries) <= most:
            problems.append(f"{part} has {len(entries)} entries; give {least} to {most}")
        for n, entry in enumerate(entries, 1):
            for key in _BRIEF_TEXTS:
                if not isinstance(text := entry.get(key), str):
                    continue
                if CONTROL_CHARS.search(text):
                    problems.append(
                        f"{part} {n}: {key} contains a control character (only tab and newline)"
                    )
                if named := sorted(label.get(b, b) for b in graph.named_in(text)):
                    problems.append(
                        f"{part} {n}: {key} names {named[0]}; put an id only in cites or id"
                    )
    return problems


def _block_places(content: StoredContent, document_id: UUID) -> dict[str, dict[str, str | None]]:
    """Each block of `content` with a section, as an owner brief's resolved citation
    `{document_id, section_id, block_id}` (owner-brief §3.5). A section's header block resolves
    to the section only (`block_id` None): the page has no anchor for a header."""
    places: dict[str, dict[str, str | None]] = {
        b: {"document_id": str(document_id), "section_id": s, "block_id": None}
        for s, b in content.section_headers.items()
    }
    for section_id, blocks in content.narrative.items():
        for block in blocks:
            if block.block_id is not None:
                places[block.block_id] = {"document_id": str(document_id),
                                          "section_id": section_id, "block_id": block.block_id}  # fmt: skip
    for section_id, items in content.structured.items():
        for item in items:
            b = str(item["block_id"])
            places[b] = {"document_id": str(document_id), "section_id": section_id, "block_id": b}
    return places


def _owner_brief(
    brief: Mapping[str, object],
    places: Mapping[str, Mapping[str, str | None]],
    decisions: Mapping[str, Mapping[str, str | None]],
) -> tuple[dict[str, list[dict[str, object]]], list[dict[str, object]]]:
    """The stored owner brief of a session's checked `brief` (owner-brief §3.4, §3.5): each
    citation resolved by `places` (a block id that is not in it is dropped), a statement with
    no citation left dropped, and a decision whose `id` is not in `decisions`, or is the id of an
    earlier kept decision, dropped; a kept decision gets the `block` of its id. Returns the brief and the drops (`part`, `n`,
    `reason`)."""
    out: dict[str, list[dict[str, object]]] = {}
    dropped: list[dict[str, object]] = []
    for part in _BRIEF_PARTS:
        kept: list[dict[str, object]] = []
        entries = brief[part]
        assert isinstance(entries, list)  # the schema's shape
        for n, entry in enumerate(entries, 1):
            cites = []
            for cite in entry["cites"]:
                if cite in places:
                    cites.append(places[cite])
                else:
                    dropped.append({"part": part, "n": n, "reason": f"{cite!r} is not a block"})
            if part == "decisions" and entry["id"] not in decisions:
                reason = f"{entry['id']!r} is not a Design Decision of the document or its follows"
                dropped.append({"part": part, "n": n, "reason": reason})
                continue
            if part == "decisions" and any(d["id"] == entry["id"] for d in kept):
                dropped.append({"part": part, "n": n, "reason": f"a second {entry['id']!r}"})
                continue
            if not cites:
                dropped.append({"part": part, "n": n, "reason": "no citation is left"})
                continue
            kept.append({**entry, "cites": cites})
            if part == "decisions":
                kept[-1]["block"] = decisions[entry["id"]]
        out[part] = kept
    return out, dropped


#: The rater's own time cap, the time it leaves the review's cap, and the least time left for
#: it to start (rating-pass §3.6), in seconds.
_RATE_SECONDS, _RATE_MARGIN, _RATE_LEAST = 300.0, 30.0, 60.0


class _Passes:
    """The side passes: each takes the items or the content of a run and never raises.

    `settings` gives the budgets and the limits of each pass. Concurrency: an
    instance keeps no state of a run, so the passes of different runs can run at the same time.
    """

    def __init__(
        self,
        service: AuthoringService,
        declaration: Declaration,
        engine: AgentEngine,
        settings: RunnerSettings,
    ) -> None:
        self._settings = settings
        self._service = service
        self._declaration = declaration
        self._engine = engine

        self._rate = _built(
            lambda: _Verb(
                rate_system("\n".join(f"- {r.id}: {r.meaning}" for r in declaration.ratings)),
                rate_schema(declaration),
                rate_repair_prompt,
                repair_prompt,  # never sent: a failed check is sent as `rate_repair_prompt` too
            )
        )
        self._explain = _built(
            lambda: _Verb(
                explain_system(),
                explain_schema(),
                explain_repair_prompt,
                repair_prompt,  # never sent: a failed check is sent as `explain_repair_prompt`
            )
        )
        self._owner_brief = _built(
            lambda: _Verb(
                owner_brief_system(),
                _OWNER_BRIEF_SCHEMA,
                owner_brief_repair_prompt,
                repair_prompt,  # never sent: a failed check is sent as `owner_brief_repair_prompt`
            )
        )
        self._executor = _built(
            lambda: _Verb(
                executor_system(),
                builder_schema(),
                builder_retry_prompt,
                repair_prompt,  # never sent: an executor output has no check
            )
        )
        self._complete = _built(
            lambda: _Verb(
                complete_system("\n".join(f"- {r.id}: {r.meaning}" for r in declaration.ratings)),
                complete_schema(declaration, "low-level-tdd"),
                complete_repair_prompt,
                repair_prompt,  # never sent: a failed check is sent as `complete_repair_prompt`
            )
        )
        self._examples = _built(
            lambda: _Verb(
                examples_system(),
                examples_schema(),
                examples_repair_prompt,
                repair_prompt,  # never sent: a failed check is sent as `examples_repair_prompt`
            )
        )

    def _prompt(self, verb: str) -> int | None:
        """The prompt budget of a pass: the size of its verb, or of its agent type."""
        return size_for(self._settings.limits, verb, "prompt_chars", self._settings.prompt_chars)

    def _read(self, verb: str) -> int | None:
        """The read budget of a pass: the size of its verb, or of its agent type."""
        return size_for(self._settings.limits, verb, "read_chars", self._settings.read_chars)

    async def executor_pass_on(
        self,
        title: str,
        plan: StoredContent,
        ancestors: Mapping[str, StoredContent],
        deadline: float | None,
    ) -> dict[str, object]:
        """The executor pass of a plan (plan §5.3): one `executor` session for each work
        order, all at the same time. A session gets its work order, the plan summary, the
        work orders that it depends on, and the design (the parent of `plan`, the first of
        `ancestors`) with the items that the work order names in full; it lists the
        questions that a coding agent would have to guess. An integration plan's work order
        (integration plan spec, "The review") gets the scenarios of its `proof`, which are
        in the plan, and its design is the TDD. Returns the `builder` record of
        the run: `questions` (each with `block`, the block of its work order, `work_order`,
        `about`, the design item that the session named, and `session`, the id of that
        session), `failed` (the work orders whose session gave no list, with the reason) and
        `tokens`. It never raises for a failed session: that work order has no questions and is
        in `failed`."""
        doc_type = self._declaration.document_type(plan.document_type)
        section = work_order_section(doc_type) or integration_work_order_section(doc_type)
        orders: list[Mapping[str, object]] = []
        if section is not None:
            # a `small` tier can make a session expect no question: the prompt and the reads omit it
            orders = [
                {k: v for k, v in o.items() if k not in TIER_FIELDS}
                for o in plan.structured.get(section.id, ())
            ]
            plan = plan.model_copy(
                update={"structured": {**plan.structured, section.id: tuple(orders)}}
            )
        design = next(iter(ancestors.values()), None)
        tokens: dict[str, object] = {}
        if design is None or not orders:
            return {"questions": [], "failed": [], "tokens": tokens}
        gate = next(s.id for s in doc_type.sections if s.role == "gate")
        summary = [_fields(item) for item in plan.structured.get(gate, ())]
        by_id = {str(o.get("id")): o for o in orders}
        blocks = {  # the block of each design item, by its id
            str(item["id"]): str(item["block_id"])
            for items in design.structured.values()
            for item in items
            if isinstance(item.get("id"), str)
        }
        own = {  # the plan's items: an integration plan's `proof` names its own scenarios
            str(item["id"]): item
            for held in plan.structured.values()
            for item in held
            if isinstance(item.get("id"), str)
        }
        items = own | {
            str(item["id"]): item
            for held in design.structured.values()
            for item in held
            if isinstance(item.get("id"), str)
        }
        parent = doc_type.parent
        assert parent is not None  # a plan's parent: its low-level TDD, or the TDD
        design_title = f"{title}: the {type_name(parent)}"

        async def one(
            order: Mapping[str, object], session_id: str
        ) -> list[Mapping[str, object]] | str:
            try:
                # the id comes from code; the block id is there when it is missing
                with run_step(f"work order: {order.get('id') or order['block_id']}"):
                    return await session_of(order, session_id)
            except Exception as exc:
                logger.exception("the executor session of %s did not start", order.get("id"))
                return f"{type(exc).__name__}: {exc}"

        async def session_of(
            order: Mapping[str, object], session_id: str
        ) -> list[Mapping[str, object]] | str:
            named = named_ids(order, items, ("builds", "follows", "proof"))
            full = {blocks[i] for i in named if i in blocks}
            before = [
                {k: by_id[str(d)].get(k) for k in ("id", "title", "goal", "builds")}
                for d in listed(order.get("depends_on"))
                if str(d) in by_id
            ]
            scenarios = [_fields(own[str(p)]) for p in listed(order.get("proof")) if str(p) in own]
            reads = ItemReads(
                self._declaration, design_title, plan, ancestors, ReadBudget(self._read("executor"))
            )
            return await self._side_session(
                "executor",
                "executor session",
                self._executor,
                lambda: executor_prompt(
                    _json(_fields(order) | ({"scenarios": scenarios} if scenarios else {})),
                    _json(summary),
                    _json(before),
                    render_markdown(self._declaration, design_title, design, full=full),
                    parent,
                ),
                "questions",
                lambda given: [],
                deadline,
                tokens,
                (reads.tool(),),
                session_id=session_id,
            )

        ids = [str(uuid4()) for _ in orders]
        results = await asyncio.gather(*map(one, orders, ids))
        questions: list[dict[str, object]] = []
        failed: list[dict[str, object]] = []
        for order, session_id, given in zip(orders, ids, results, strict=True):
            if isinstance(given, str):
                failed.append({"work_order": order.get("id"), "reason": given})
                continue
            questions += [
                {
                    "question": q.get("question"),
                    "why": q.get("why"),
                    "block": order["block_id"],  # the review raises its item on the work order
                    "work_order": order.get("id"),
                    "about": q.get("block"),
                    "session": session_id,
                }
                for q in given
            ]
        return {"questions": questions, "failed": failed, "tokens": tokens}

    async def _side_session(
        self,
        verb: str,
        who: str,
        spec: _Verb,
        first: Callable[[], str],
        key: str,
        check: Callable[[list[Mapping[str, object]]], list[str] | Awaitable[list[str]]],
        deadline: float | None,
        tokens: dict[str, object],
        tools: Sequence[EngineTool] = (),
        seconds: float | None = None,
        session_id: str | None = None,
    ) -> list[Mapping[str, object]] | str:
        """A second session of a review run, `who` (rating-pass §3.6, readable-items §3.6): a
        `verb` session of `spec` with `tools`, whose first prompt is `first()` and whose output's
        `key` list must pass `check` (the problems, one each; none: it passes). At most 2 turns,
        the second a repair; the tokens are added to `tokens`. Its time is the smaller of
        `seconds` (None: `_RATE_SECONDS`) and the time to `deadline` (loop time; None: no cap) less
        `_RATE_MARGIN`; with less than `_RATE_LEAST` left it does not run. Returns the list, or
        the reason it failed: both turns failed, the time ended or the engine failed. A caller whose
        results become items gives the `session_id`. It never raises; the session is closed."""
        seconds = _RATE_SECONDS if seconds is None else seconds
        if deadline is not None:
            left = deadline - asyncio.get_running_loop().time()
            if left < _RATE_LEAST:
                return f"{left:.0f} seconds left of the run's time cap"
            seconds = min(seconds, left - _RATE_MARGIN)
        prompt_record().update(spec.prompts)  # the run's record: only the review's so far
        with session_prompts(spec.prompts):
            first_prompt = first()
            cap = asyncio.timeout(seconds)
            session: AgentSession | None = None
            reason = "no turn"
            try:
                async with cap:
                    session = await self._engine.open_session(
                        session_id=session_id or str(uuid4()),
                        system_prompt=ste_system() + "\n\n" + spec.system,
                        output_schema=spec.schema,
                        tools=tuple(governed(tools, limits_for(self._settings.limits, verb), verb)),
                        verb=verb,
                    )
                    prompt = first_prompt
                    for _ in range(2):
                        turn = await session.turn(prompt)
                        add_usage(tokens, turn.usage)
                        if not turn.ok or turn.structured_output is None:
                            reason = turn.reason or "no structured output"
                            prompt = spec.retry(reason) + "\n\n" + first_prompt
                            continue
                        given = turn.structured_output[key]
                        assert isinstance(given, list)  # the schema's shape
                        problems = check(given)
                        if inspect.isawaitable(problems):  # a check that reads the store
                            problems = await problems
                        if problems:
                            reason = "; ".join(problems[:3])
                            prompt = spec.retry("\n".join(f"- {p}" for p in problems))
                            continue
                        return given
            except Exception as exc:  # any engine error too: the review is not failed (§3.6)
                if isinstance(exc, TimeoutError) and cap.expired():
                    reason = f"the {who} stopped at its time cap of {seconds:g} seconds"
                elif isinstance(exc, ToolNotAllowed):  # a configuration fact, not a fault
                    logger.warning("the %s session did not start: %s", verb, exc)
                    reason = str(exc)
                else:  # the engine's own timeout (an SDK or socket one) is an engine error
                    logger.exception("the %s session failed", verb)
                    reason = f"{type(exc).__name__}: {exc}"
            finally:
                if session is not None:
                    try:  # a close error never fails the review
                        await session.close()
                    except Exception:
                        logger.exception("the %s session did not close", verb)
            return reason

    async def rating_pass_on(
        self,
        items: Sequence[Mapping[str, object]],
        candidates: Sequence[int],
        stored: StoredContent,
        ancestors: Sequence[StoredContent],
        deadline: float | None,
    ) -> tuple[list[dict[str, object]], dict[str, object]]:
        """The rating pass of a review (rating-pass §3): one `rate` session rates each item of
        `items` at an index in `candidates` that `_rated` keeps. Returns the items in their
        order, each rated one with the rater's rating (a changed one's note ends with
        "(Rating pass: <why>)"), and `usage["rating"]`: the number rated, each change (`n`,
        `from`, `to`; `n` is the index + 1), the rater's `tokens` and the `state`. At most 2
        turns, the second a repair. The rater's time is the smaller of `_RATE_SECONDS` and the
        time to `deadline` (loop time; None: no cap) less `_RATE_MARGIN`; with less than
        `_RATE_LEAST` left it does not run. When both turns fail, the time ends or the engine
        fails, the items stay as they are and the state is `failed` with the `reason`."""
        out = [dict(i) for i in items]
        wanted = [i for i in candidates if _rated(items[i])]
        tokens: dict[str, object] = {}
        changes: list[dict[str, object]] = []
        record: dict[str, object] = {"rated": len(wanted), "changes": changes, "tokens": tokens}
        if not wanted:
            return out, {**record, "state": "ok"}
        ratings = [r.id for r in self._declaration.ratings]
        given = await self._side_session(
            "rate",
            "rater",
            self._rate,
            lambda: rate_prompt(
                _rate_items(items, wanted, stored, ancestors, self._prompt("rate"))
            ),
            "ratings",
            lambda given: _rating_problems(given, [i + 1 for i in wanted], ratings),
            deadline,
            tokens,
        )
        if isinstance(given, str):
            return out, {**record, "state": "failed", "reason": given}
        by_n = {e["n"]: e for e in given}
        for i in wanted:
            to, was = by_n[i + 1]["rating"], out[i].get("rating")
            if to != was:
                note = f"{out[i].get('note')} (Rating pass: {by_n[i + 1]['why']})"
                out[i] = {**out[i], "rating": to, "note": note}
                changes.append({"n": i + 1, "from": was, "to": to})
        return out, {**record, "state": "ok"}

    async def completeness_pass_on(
        self,
        run: RunRow,
        items: Sequence[Mapping[str, object]],
        stored: StoredContent,
        deadline: float | None,
    ) -> tuple[list[dict[str, object]], dict[str, object]]:
        """The completeness pass of full review run `run` on a low-level TDD (completeness-pass
        §3): one `complete` session runs the four checks over the whole document `stored`, with
        the review's new `items` and the notes of the open items not to repeat. Each gap becomes
        a new item of the classed kind and class `missing`; the quote rule applies, then the item
        checks of `apply_review` (`review_item_findings`). A gap that fails them gets one repair
        turn; a gap that still fails is dropped alone. Returns the gaps and `usage["complete"]`:
        the number of gaps, the number by check (the note's prefix; `none` without one), the
        dropped ones (`n`, `problems`), the tokens and the state. The session's time is at most
        `_COMPLETE_SECONDS` and leaves `_RATE_LEAST` of `deadline` for the rating pass. It never
        raises: a failure gives no gaps, the state `failed` and the reason."""
        tokens: dict[str, object] = {}
        dropped: list[dict[str, object]] = []
        record: dict[str, object] = {
            "gaps": 0,
            "by_check": {},
            "dropped": dropped,
            "tokens": tokens,
        }
        decl = self._declaration
        texts = quotable_texts(decl, stored)

        def gap_items(given: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
            raw = [
                {
                    "kind": decl.classed_kind,
                    **{k: g[k] for k in ("rating", "section", "item", "note", "quote")},
                    "class": "missing",
                    "quote_other": None,
                }
                for g in given
            ]
            # with no `parent_item`, a quote not found never gives a repair finding (§3.4)
            out, _ = _quote_rule(raw, texts, (), decl.normalization)
            return out

        def failures(given: Sequence[Mapping[str, object]]) -> dict[int, list[str]]:
            found = {
                n: [f.message for f in review_item_findings(decl, stored, [i])]
                for n, i in enumerate(gap_items(given), 1)
            }
            return {n: ms for n, ms in found.items() if ms}

        repaired = False
        last: list[Mapping[str, object]] | None = None  # the last output with the schema's shape

        def check(given: list[Mapping[str, object]]) -> list[str]:
            nonlocal repaired, last
            last = given
            if repaired:  # one repair turn; then a gap that still fails is dropped alone
                return []
            repaired = True
            return [f"gap {n}: {m}" for n, ms in failures(given).items() for m in ms]

        session_id = str(uuid4())
        try:
            title = (await self._service.document_view(run.document_id)).document.title
            ancestors = await self._service.ancestors(run.document_id)
            first: dict[UUID, str] = {}
            for message in await self._service.thread_messages(run.document_id):
                first.setdefault(message.thread_id, message.body)
            threads = await self._service.threads(run.document_id)
            open_notes = [first.get(t.id) for t in threads if t.state == "open"]
            listed_items = [
                {"n": n, **{k: i.get(k) for k in ("section", "item", "note")}}
                for n, i in enumerate(items, 1)
            ]
            reads = ItemReads(decl, title, stored, ancestors, ReadBudget(self._read("complete")))
            given = await self._side_session(
                "complete",
                "completeness session",
                self._complete,
                lambda: complete_prompt(
                    render_markdown(decl, title, stored), _json(listed_items), _json(open_notes)
                ),
                "gaps",
                check,
                None if deadline is None else deadline - _RATE_LEAST,
                tokens,
                (reads.tool(),),
                seconds=_COMPLETE_SECONDS,
                session_id=session_id,
            )
        except Exception as exc:  # the review goes on with its own items (§3.1)
            logger.exception("run %s: the completeness pass failed", run.id)
            return [], {**record, "state": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        if isinstance(given, str) and last is not None:
            given = last  # its repair was the last turn: each gap that fails is dropped alone
        if isinstance(given, str):
            return [], {**record, "state": "failed", "reason": given}
        failed = failures(given)
        dropped += [{"n": n, "problems": ms} for n, ms in failed.items()]
        kept = [g for n, g in enumerate(given, 1) if n not in failed]
        by_check: dict[str, int] = {}
        for g in kept:
            check_name = m.group(1) if (m := _COMPLETE_CHECK.match(str(g["note"]))) else "none"
            by_check[check_name] = by_check.get(check_name, 0) + 1
        gaps = [{**g, "session": session_id} for g in gap_items(kept)]
        return gaps, {**record, "gaps": len(gaps), "by_check": by_check, "state": "ok"}

    async def explain_pass_on(
        self,
        run: RunRow,
        items: Sequence[Mapping[str, object]],
        candidates: Sequence[int],
        threads: Sequence[UUID],
        stored: StoredContent,
        ancestor_contents: Sequence[StoredContent],
        texts: Sequence[str],
        deadline: float | None,
    ) -> None:
        """The explain session of review run `run` (readable-items §3), after its items are
        stored as `threads` (in the order of `items`): one `explain` session explains each item
        at an index in `candidates` that has a quote (not `(quote not found)`), and one store
        call writes the explanations (`_explanation`, its quotes checked against `texts`, the
        review's sort texts). `usage["explain"]` records the number explained, the dropped
        quotes (`n`, `quote`), the tokens and the state (`ok`, or `failed` with the reason).
        It never raises: a failure loses only the explanations."""
        wanted = [
            i for i in candidates if not str(items[i].get("note")).startswith(_QUOTE_NOT_FOUND)
        ]
        tokens: dict[str, object] = {}
        dropped: list[dict[str, object]] = []
        record: dict[str, object] = {"explained": 0, "dropped": dropped, "tokens": tokens}
        state: dict[str, object] = {"state": "ok"}
        try:
            if wanted:
                title = (await self._service.document_view(run.document_id)).document.title
                ancestors = await self._service.ancestors(run.document_id)
                document = render_markdown(self._declaration, title, stored)
                budget = (
                    None
                    if (budget := self._prompt("explain")) is None
                    else max(0, budget - len(document))
                )
                reads = ItemReads(
                    self._declaration, title, stored, ancestors, ReadBudget(self._read("explain"))
                )
                given = await self._side_session(
                    "explain",
                    "explain session",
                    self._explain,
                    lambda: explain_prompt(
                        document, _explain_items(items, wanted, stored, ancestor_contents, budget)
                    ),
                    "items",
                    lambda given: _explain_problems(given, [i + 1 for i in wanted]),
                    deadline,
                    tokens,
                    (reads.tool(),),
                )
                if isinstance(given, str):
                    state = {"state": "failed", "reason": given}
                else:
                    ids = item_graph(self._declaration, stored, ancestors).ids
                    by_block: dict[str, list[str]] = {}
                    for content in (stored, *ancestors.values()):
                        for block, _, text in quotable_places(self._declaration, content):
                            by_block.setdefault(block, []).append(text)
                    rules = self._declaration.normalization

                    def in_item(at: str, quote: str) -> bool:  # an item's id, never a block's
                        block = ids.get(at)
                        return block is not None and quoted(quote, by_block.get(block, ()), rules)

                    by_n = {e["n"]: e for e in given}
                    rows: list[tuple[UUID, dict[str, object]]] = []
                    for i in wanted:
                        explanation, lost = _explanation(by_n[i + 1], texts, in_item, rules)
                        dropped += [{"n": i + 1, "quote": q} for q in lost]
                        rows.append((threads[i], explanation))
                    await self._service.set_explanations(rows)
                    record["explained"] = len(rows)
        except Exception as exc:  # the review is stored: only the explanations are lost
            logger.exception("run %s: the explanations were not stored", run.id)
            state = {"state": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        try:
            await self._service.add_run_usage(
                run.id, {"explain": {**record, **state}, "prompts": dict(prompt_record())}
            )
        except Exception:
            logger.exception("run %s: the explain usage was not stored", run.id)

    async def owner_brief_pass_on(
        self, run: RunRow, stored: StoredContent, deadline: float | None
    ) -> None:
        """The owner brief session of review run `run` on a TDD or a low-level TDD (owner-brief
        §3), after its items are stored: one `owner_brief` session reads the reviewed revision
        `stored` whole, with the parent decisions its Design Summary `follows`, and code stores
        the checked brief (`_owner_brief`) on `run.base_revision_id`. `usage["owner_brief"]`
        records the counts per part, the drops, the tokens and the state (`ok`, or `failed`
        with the reason). It never raises: a failure loses only the owner brief."""
        tokens: dict[str, object] = {}
        dropped: list[dict[str, object]] = []
        record: dict[str, object] = {"counts": {}, "dropped": dropped, "tokens": tokens}
        state: dict[str, object] = {"state": "ok"}
        decl = self._declaration
        try:
            doc = (await self._service.document_view(run.document_id)).document
            title = doc.title
            ancestors = await self._service.ancestors(run.document_id)
            places: dict[str, dict[str, str | None]] = {}
            while doc.parent_id is not None:  # the ancestors are keyed by their type
                doc = (await self._service.document_view(doc.parent_id)).document
                if doc.doc_type in ancestors:
                    places.update(_block_places(ancestors[doc.doc_type], doc.id))
            places.update(_block_places(stored, run.document_id))
            summary = next(iter(stored.structured.get("design-summary", ())), {})
            follows = summary.get("follows")
            follows = follows if isinstance(follows, list) else []
            parent = ancestors.get("tdd")
            followed = [
                e
                for e in ([] if parent is None else parent.structured.get("design-decisions", []))
                if e.get("id") in follows
            ]
            decisions = {
                str(e["id"]): places[str(e["block_id"])]
                for e in [*stored.structured.get("design-decisions", ()), *followed]
                if "id" in e
            }
            follows_part = _json(
                [
                    {"block": e["block_id"], **{k: v for k, v in e.items() if k not in _NOT_TEXT}}
                    for e in followed
                ]
            )
            graph = item_graph(decl, stored, ancestors)
            reads = ItemReads(decl, title, stored, ancestors, ReadBudget(self._read("owner_brief")))
            given = await self._side_session(
                "owner_brief",
                "owner brief session",
                self._owner_brief,
                lambda: owner_brief_prompt(render_markdown(decl, title, stored), follows_part),
                "owner_brief",
                lambda given: _owner_brief_problems(given, graph),
                deadline,
                tokens,
                (reads.tool(),),
            )
            if isinstance(given, str):
                state = {"state": "failed", "reason": given}
            else:
                brief, lost = _owner_brief(given[0], places, decisions)
                dropped += lost
                record["counts"] = {part: len(brief[part]) for part in _BRIEF_PARTS}
                if empty := [part for part in ("what", "how") if not brief[part]]:
                    reason = f"no statement of {' and '.join(empty)} has a citation left"
                    state = {"state": "failed", "reason": reason}
                else:
                    assert run.base_revision_id is not None  # a review's is set
                    await self._service.set_owner_brief(run.base_revision_id, brief)
                    # This run's evidence attach (`_attach`, before this pass) saved the next
                    # revision with the same blocks: it is the latest, so it gets the brief too.
                    latest = (await self._service.document_view(run.document_id)).latest_revision
                    if (
                        latest is not None
                        and latest.id != run.base_revision_id
                        and latest.saved_by == engine_actor().as_str()
                        and (latest.note or "").endswith(f"(review {run.id})")
                    ):
                        await self._service.set_owner_brief(latest.id, brief)
        except Exception as exc:  # the review is stored: only the owner brief is lost
            logger.exception("run %s: the owner brief was not stored", run.id)
            state = {"state": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        try:
            await self._service.add_run_usage(
                run.id, {"owner_brief": {**record, **state}, "prompts": dict(prompt_record())}
            )
        except Exception:
            logger.exception("run %s: the owner brief usage was not stored", run.id)
