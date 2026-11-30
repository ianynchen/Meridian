"""The consistency pass of the agent runner (consistency-pass §4): the run that finds the
blocks that a change made stale, before the next review.
"""

import re
from collections.abc import (
    Collection,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, replace
from uuid import UUID

from meridian.application.assistants.engine import (
    AgentSession,
)
from meridian.application.assistants.landed import _blocks
from meridian.application.assistants.prompts import (
    consistency_prompt,
    consistency_repair_prompt,
    consistency_retry_prompt,
    consistency_system,
)
from meridian.application.assistants.sessions import (
    _TEXT,
    _built,
    _json,
    _Sessions,
    _Verb,
)
from meridian.application.authoring import (
    ChecksFailed,
    render_markdown,
)
from meridian.application.authoring.service import AuthoringService
from meridian.application.docmodel import (
    item_graph,
)
from meridian.application.ports import (
    RunRow,
)
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import (
    Declaration,
    DocFinding,
)


def _latest_review(runs: Sequence[RunRow]) -> RunRow | None:
    """The latest succeeded review of `runs`, of any scope, or None."""
    reviews = [r for r in runs if r.verb == "review" and r.state == "succeeded"]
    return max(reviews, key=lambda r: r.started_at, default=None)


_STALE_LABEL = re.compile(  # markdown around a label and its case are allowed
    r"^[\s>#*_-]*(BLOCK|TEXT|WHY)[*_]*\s*:[*_]*\s*(.*)$", re.IGNORECASE
)
_NONE = re.compile(r"^[\s>#*_`-]*NONE[*_`.]*$", re.IGNORECASE)


@dataclass(frozen=True)
class Stale:
    """One block that a consistency pass found stale: its block id, the label the pass
    named it by, the words that are now wrong and why."""

    block_id: str
    label: str
    text: str
    why: str


def _block_labels(
    declaration: Declaration, stored: StoredContent, ids: Mapping[str, str]
) -> dict[str, str]:
    """Label -> block id for each block of `stored`, the labels a consistency pass names
    blocks by: the item id (from `ids`, item id -> block id) when the block has one, else
    "<section>: <first field value>" (60 characters at most), else "<section> paragraph <n>"
    for a narrative block. A label that two blocks give gets " (2)", " (3)" on the later."""
    item_of = {block: item for item, block in ids.items()}
    labels: dict[str, str] = {}

    def add(label: str, block_id: str) -> None:
        unique, n = label, 1
        while unique in labels:
            n += 1
            unique = f"{label} ({n})"
        labels[unique] = block_id

    for section in declaration.document_type(stored.document_type).sections:
        for index, block in enumerate(stored.narrative.get(section.id, ()), 1):
            assert block.block_id is not None  # stored content is minted
            add(f"{section.id} paragraph {index}", block.block_id)
        for item in stored.structured.get(section.id, ()):
            block_id = str(item["block_id"])
            if block_id in item_of:
                add(item_of[block_id], block_id)
                continue
            first = next(
                (v for k, v in item.items() if k not in ("id", "block_id", "authored_by")), ""
            )
            # one line, so that the agent can write it after BLOCK:
            add(f"{section.id}: {' '.join(str(first).split())[:60].strip()}", block_id)
    return labels


def _stale_records(
    text: str, labels: Mapping[str, str], changed: Collection[str]
) -> tuple[list[Stale], list[DocFinding]]:
    """The stale blocks of a consistency output, one per block (the TEXT and WHY of records
    that name the same block joined by a line break), and its `consistency-format` findings.
    A line with no label continues the field before it, and so does each line inside a code
    fence (the fence lines dropped). Text before the first record, and unlabelled text
    outside a fence after an empty line, is ignored."""
    records: list[list[tuple[str, str]]] = []
    none = False
    gap = False  # an empty line outside a fence since the last labelled line
    fenced = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("```"):
            fenced = not fenced
            continue
        if not line:
            gap = gap or not fenced
            continue
        m = _STALE_LABEL.match(line)
        if m and m.group(1).upper() == "BLOCK":
            name = m.group(2).strip()  # the label as written, else without markdown around it
            records.append([("BLOCK", name if name in labels else name.strip("`*_").strip())])
            gap = False
        elif not records:
            none = none or bool(_NONE.match(line))
        elif m:
            records[-1].append((m.group(1).upper(), m.group(2).strip()))
            gap = False
        elif fenced or not gap:
            field_name, value = records[-1][-1]
            records[-1][-1] = (field_name, f"{value}\n{line}".strip())

    def finding(message: str) -> DocFinding:
        return DocFinding(
            code="consistency-format", section=None, item=None, field=None, message=message
        )

    if not records:
        return [], [] if none else [finding("the output has no BLOCK: line and no NONE")]
    found: dict[str, Stale] = {}
    findings: list[DocFinding] = []
    for fields in records:
        label = fields[0][1]
        values = {x: "\n".join(v for k, v in fields[1:] if k == x and v) for x in ("TEXT", "WHY")}
        block_id = labels.get(label)
        if not label:
            findings.append(finding("a BLOCK: line names no block"))
        elif block_id is None:
            findings.append(finding(f"{label} is not a block label of the list"))
        elif block_id in changed:
            findings.append(
                finding(f"{label} is a block that the changes changed; name only other blocks")
            )
        elif missing := [x for x in ("TEXT", "WHY") if not values[x]]:
            findings += [finding(f"{label} has no {x}") for x in missing]
        elif (old := found.get(block_id)) is not None:
            found[block_id] = replace(
                old, text=f"{old.text}\n{values['TEXT']}", why=f"{old.why}\n{values['WHY']}"
            )
        else:
            found[block_id] = Stale(block_id, label, values["TEXT"], values["WHY"])
    return list(found.values()), findings


#: The consistency verb's output: one text field of BLOCK/TEXT/WHY records or NONE
#: (consistency-system.md), which `_stale_records` parses; one text field for the reason of
#: `_DECISIONS_SCHEMA` (MERIDIAN-86).
_CONSISTENCY_SCHEMA: dict[str, object] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["records"],
    "properties": {"records": _TEXT},
}


class _ConsistencyRuns:
    """The consistency run and what only it reads: an object that the runner holds.
    Concurrency: it keeps no state of a run."""

    def __init__(
        self, service: AuthoringService, declaration: Declaration, sessions: _Sessions
    ) -> None:
        self._service = service
        self._declaration = declaration
        self._sessions = sessions
        self._consistency = _built(
            lambda: _Verb(
                consistency_system(),
                _CONSISTENCY_SCHEMA,
                consistency_retry_prompt,
                consistency_repair_prompt,
            )
        )

    async def parent_changes(
        self, document_id: UUID, runs: Sequence[RunRow]
    ) -> tuple[UUID | None, UUID | None, frozenset[str]]:
        """(from, to, blocks) of the parent's changes since the document was last checked
        against it (consistency-pass §7.3): *to* is the parent's latest ratified revision,
        *from* the `parent_revision` that the latest succeeded consistency run recorded, else
        the `parent_diff_base`. No parent, or a draft parent: (from, None, empty)."""
        doc = (await self._service.document_view(document_id)).document
        if doc.parent_id is None:
            return None, None, frozenset()
        recorded: object = None
        for r in sorted(runs, key=lambda r: r.started_at, reverse=True):
            if r.verb != "consistency" or r.state != "succeeded":
                continue
            done = (r.usage or {}).get("consistency")
            if isinstance(done, dict) and done.get("parent_revision"):
                recorded = done["parent_revision"]
                break
        start = (
            UUID(str(recorded)) if recorded else await self._service.parent_diff_base(document_id)
        )
        parent = (await self._service.document_view(doc.parent_id)).document
        ratified = await self._service.latest_ratification(doc.parent_id)
        if parent.state == "draft" or ratified is None or start is None:
            return start, None, frozenset()
        if start == ratified.revision_id:
            return start, ratified.revision_id, frozenset()
        return start, ratified.revision_id, await self._service.changed_since(doc.parent_id, start)

    async def run_consistency(self, run: RunRow) -> list[Stale] | None:
        """Do the work of consistency run `run` (consistency-pass §4.2, §7), as
        `run_decisions` does, with no sources and no web. Attempt 1 sends the blocks changed
        since the latest succeeded review's base revision (each by its label, before and after
        as JSON, "added" or "removed" when it is not on that side), the parent's blocks changed
        since the document was last checked against it (`parent_changes`, by the parent's
        labels), the whole latest document and the block labels; the output's records are
        parsed (`_stale_records`). The usage records the parent revision checked against.
        Returns the stale blocks, or None when the run failed."""
        labels: dict[str, str] = {}
        changed: set[str] = set()
        parent: dict[str, object] = {"changed": 0, "revision": None}
        stale: list[Stale] = []

        def described(
            base: StoredContent,
            stored: StoredContent,
            moved: Collection[str],
            ancestors: Mapping[str, StoredContent],
            prefix: str = "",
        ) -> tuple[dict[str, str], str]:
            """(label -> block of `stored`, the text of each block of `moved`, before and
            after, in document order; a removed block keeps the label it had in `base`).
            `prefix` goes before each label of the text: the parent's labels get "parent: ",
            so that none of them is a label of this document (the two share sections)."""
            old = _block_labels(
                self._declaration, base, item_graph(self._declaration, base, ancestors).ids
            )
            now_labels = _block_labels(
                self._declaration, stored, item_graph(self._declaration, stored, ancestors).ids
            )
            named = {b: label for label, b in (*old.items(), *now_labels.items())}
            then, now = (
                {b: {k: v for k, v in f.items() if k not in ("block_id", "authored_by")}
                 for b, (_, _, f, _) in _blocks(c).items()}
                for c in (base, stored)
            )  # fmt: skip

            def side(blocks: Mapping[str, Mapping[str, object]], block: str, absent: str) -> str:
                return _json(blocks[block]) if block in blocks else absent

            text = "\n\n".join(
                f"{prefix}{named[b]}\nbefore: {side(then, b, 'added')}"
                f"\nafter: {side(now, b, 'removed')}"
                for b in dict.fromkeys((*now_labels.values(), *old.values()))  # document order
                if b in moved
            )
            return now_labels, text

        async def first_prompt() -> tuple[str, _Verb]:
            view = await self._service.document_view(run.document_id)
            # The run lock: nothing saves between `start_review` and here.
            assert view.latest_revision is not None
            stored = StoredContent.model_validate(view.latest_revision.content)
            runs = await self._service.runs_for(run.document_id)
            since = _latest_review(runs)
            assert since is not None and since.base_revision_id is not None  # `consistency_due`
            base = await self._service.stored_revision(since.base_revision_id)
            changed.update(
                await self._service.changed_since(run.document_id, since.base_revision_id)
            )
            ancestors = await self._service.ancestors(run.document_id)
            now_labels, changes = described(base, stored, changed, ancestors)
            labels.update(now_labels)
            start, to, moved = await self.parent_changes(run.document_id, runs)
            parent["revision"] = str(to or start) if (to or start) else None
            parent_text = "None."
            if to is not None and moved:
                parent_id = view.document.parent_id
                assert parent_id is not None and start is not None  # `parent_changes`
                parent["changed"] = len(moved)
                _, parent_text = described(
                    await self._service.stored_revision(start),
                    await self._service.stored_revision(to),
                    moved,
                    await self._service.ancestors(parent_id),
                    prefix="parent: ",
                )
            document = render_markdown(self._declaration, view.document.title, stored)
            prompt = consistency_prompt(changes, document, "\n".join(labels), parent_text)
            return prompt, self._consistency

        async def submit(
            output: Mapping[str, object],
            attempt: int,
            usage: dict[str, object],
            session: AgentSession,
        ) -> None:
            raw = output["records"]
            assert isinstance(raw, str)  # the schema's shape
            found, findings = _stale_records(raw, labels, changed)
            if findings:
                raise ChecksFailed(findings)
            usage["consistency"] = {
                "stale": [s.label for s in found],
                "changed": len(changed),
                "parent_changed": parent["changed"],
                "parent_revision": parent["revision"],
            }
            await self._service.succeed_run(run.id, run.document_id, attempt, usage)
            stale[:] = found

        done = await self._sessions.attempts(run, first_prompt, submit)
        return stale if done.state == "succeeded" else None
