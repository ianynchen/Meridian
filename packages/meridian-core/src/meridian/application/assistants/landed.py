"""The fix-landed check of a narrow re-check (design-review-loop §4): each accepted answer
fix still holds in the latest revision. Pure functions; nothing here does I/O."""

import re
from collections.abc import Mapping, Sequence

from meridian.application.ports import SuggestionRow, ThreadRow
from meridian.domain.authoring import StoredContent, normalize_markdown, split_paragraphs
from meridian.domain.authoring.model import _normalize_value
from meridian.domain.docmodel import Normalization, ReviewItem

#: A label the accept rewrote to an id: a value that holds one is not compared.
_LABEL = re.compile(r"(?<![\w-])NEW-\d+(?![\w-])")
_SKIP = frozenset({"label", "id"})


def _fields(change: Mapping[str, object]) -> dict[str, object]:
    """The field values a change gives: `text` of a narrative block (its first paragraph),
    else the item's fields; `label`, `id` and values with a label are left out."""
    markdown = change.get("markdown")
    if isinstance(markdown, str):
        parts = split_paragraphs(markdown)
        given: dict[str, object] = {"text": parts[0] if parts else markdown}
    else:
        item = change.get("item")
        given = dict(item) if isinstance(item, Mapping) else {}
    return {k: v for k, v in given.items() if k not in _SKIP and not _LABEL.search(str(v))}


def _same(given: object, saved: object, rules: Normalization, narrative: bool) -> bool:
    if narrative:
        return normalize_markdown(str(given), rules) == saved
    return _normalize_value(given, rules) == _normalize_value(saved, rules)


def _finding(answered: ThreadRow, section: str, anchor: str | None, what: str) -> ReviewItem:
    """The code finding on `anchor` that the fix of `answered` did not land."""
    return ReviewItem.model_validate(
        {
            "kind": "finding",  # the declaration's classed kind; the runner sets it
            "rating": answered.severity or "advisory",
            "class": "missing",
            "section": section,
            "item": anchor,
            "note": f"the fix of item {answered.id} did not land: {what}",
        }
    )


def unlanded(
    fixes: Sequence[tuple[SuggestionRow, ThreadRow]],
    later: Sequence[SuggestionRow],
    latest: StoredContent,
    rules: Normalization,
) -> list[ReviewItem]:
    """A code finding (class `missing`, the rating of the answered item; a comment's is
    advisory) for each change of an accepted answer fix in `fixes` that `latest` does not
    hold: a `replace` field with another normalized value or a gone block, a `delete` block
    that is back, an `insert` with no item of the same values in its section. A field that a
    suggestion of `later` accepted after the fix changed (or a block it deleted) is the later
    one's, and not checked."""
    blocks: dict[str, tuple[str, str | None, Mapping[str, object], bool]] = {}
    for section_id, texts in latest.narrative.items():
        for b in texts:
            blocks[str(b.block_id)] = (section_id, None, {"text": b.text}, True)
    for section_id, items in latest.structured.items():
        for n, i in enumerate(items, 1):
            ref = str(i["id"]) if isinstance(i.get("id"), str) else f"#{n}"
            blocks[str(i["block_id"])] = (section_id, ref, i, False)
    found: list[ReviewItem] = []
    for fix, answered in fixes:
        after = [
            s for s in later if s.decided_at and fix.decided_at and s.decided_at > fix.decided_at
        ]
        redone: dict[str, set[str] | None] = {}  # block id -> fields a later fix gave; None: all
        sections = set()  # shortcut: a later fix in the section excuses an insert (no block id)
        for change in (c for s in after for c in s.changes):
            sections.add(str(change.get("section")))
            block = str(change.get("block_id"))
            if change.get("action") == "delete":
                redone[block] = None
            elif (
                change.get("action") == "replace" and (old := redone.get(block, set())) is not None
            ):
                redone[block] = old | set(_fields(change))
        for change in fix.changes:
            action, section = change.get("action"), str(change.get("section"))
            block = str(change.get("block_id"))
            if action == "delete":
                if block in blocks and block not in redone:
                    where, anchor, _, _ = blocks[block]
                    found.append(
                        _finding(answered, where, anchor, f"{anchor or block} came back after it")
                    )
            elif action == "replace" and (done := redone.get(block, set())) is not None:
                given = {k: v for k, v in _fields(change).items() if k not in done}
                if block not in blocks:
                    if given:
                        what = f"{block} {next(iter(given))} changed after it"
                        found.append(_finding(answered, section, None, what))
                    continue
                where, anchor, saved, narrative = blocks[block]
                if bad := next(
                    (k for k, v in given.items() if not _same(v, saved.get(k), rules, narrative)),
                    None,
                ):
                    what = f"{anchor or block} {bad} changed after it"
                    found.append(_finding(answered, where, anchor, what))
            elif action == "insert" and section not in sections:
                given = _fields(change)
                if not any(
                    all(_same(v, saved.get(k), rules, narrative) for k, v in given.items())
                    for where, _, saved, narrative in blocks.values()
                    if where == section
                ):
                    item = change.get("item")
                    label = item.get("label") if isinstance(item, Mapping) else None
                    what = f"{label or 'the inserted block'} changed after it"
                    found.append(_finding(answered, section, None, what))
    return found
