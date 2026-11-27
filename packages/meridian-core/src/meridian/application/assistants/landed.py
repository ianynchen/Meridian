"""The fix-landed check of a narrow re-check (design-review-loop §4): each accepted answer
fix still holds in the latest revision. Pure functions; nothing here does I/O."""

import re
from collections.abc import Mapping, Sequence
from uuid import UUID

from meridian.application.assistants.sources import without_markers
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
    """Equal when normalized, evidence markers left out: Meridian attaches a cite after a
    fix lands (design-review-loop §6), and the fix still holds."""
    given, saved = without_markers(given), without_markers(saved)
    if narrative:
        return normalize_markdown(str(given), rules) == normalize_markdown(str(saved), rules)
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


_Blocks = dict[str, tuple[str, str | None, Mapping[str, object], bool]]


def _blocks(content: StoredContent) -> _Blocks:
    """Block id -> (section, anchor, fields, narrative): the anchor is the item id, `#n` for
    an item with no id, None for a narrative block (whose one field is `text`)."""
    blocks: _Blocks = {}
    for section_id, texts in content.narrative.items():
        for b in texts:
            blocks[str(b.block_id)] = (section_id, None, {"text": b.text}, True)
    for section_id, items in content.structured.items():
        for n, i in enumerate(items, 1):
            ref = str(i["id"]) if isinstance(i.get("id"), str) else f"#{n}"
            blocks[str(i["block_id"])] = (section_id, ref, i, False)
    return blocks


def _changed(
    change: Mapping[str, object], base: _Blocks, rules: Normalization
) -> dict[str, object]:
    """The fields of a `replace` (`_fields`) whose value differs from the block in `base`, the
    revision the suggestion read: a replace gives every field, but changes only some."""
    given = _fields(change)
    old = base.get(str(change.get("block_id")))
    if old is None:
        return given
    _, _, saved, narrative = old
    return {k: v for k, v in given.items() if not _same(v, saved.get(k), rules, narrative)}


def _name(change: Mapping[str, object]) -> str:
    """An inserted item's first text field (a narrative block's text), cut to 60 characters."""
    first = next((v for v in _fields(change).values() if isinstance(v, str)), "")
    return f'"{first[:60]}"'


def unlanded(
    fixes: Sequence[tuple[SuggestionRow, ThreadRow]],
    later: Sequence[SuggestionRow],
    latest: StoredContent,
    bases: Mapping[UUID, StoredContent],
    rules: Normalization,
) -> list[ReviewItem]:
    """A code finding (class `missing`, the rating of the answered item; a comment's is
    advisory) for each change of an accepted answer fix in `fixes` that `latest` does not
    hold: a `replace` field that the fix changed (against its base revision in `bases`, by
    `base_revision_id`) with another normalized value, or a gone block; a `delete` block that
    is back; and one finding for the `insert`s of the fix with no item of the same values in
    their section. A field that a suggestion of `later` accepted after the fix changed (or a
    block it deleted) is the later one's, and not checked."""
    blocks = _blocks(latest)
    found: list[ReviewItem] = []
    for fix, answered in fixes:
        after = [
            s for s in later if s.decided_at and fix.decided_at and s.decided_at > fix.decided_at
        ]
        redone: dict[str, set[str] | None] = {}  # block id -> fields a later fix gave; None: all
        sections = set()  # shortcut: a later fix in the section excuses an insert (no block id)
        for s in after:
            for change in s.changes:
                sections.add(str(change.get("section")))
                block = str(change.get("block_id"))
                if change.get("action") == "delete":
                    redone[block] = None
                elif (
                    change.get("action") == "replace"
                    and (old := redone.get(block, set())) is not None
                ):
                    redone[block] = old | set(
                        _changed(change, _blocks(bases[s.base_revision_id]), rules)
                    )
        base = _blocks(bases[fix.base_revision_id])
        gone: list[tuple[str, str]] = []  # (section, name) of each insert that is gone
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
                given = {k: v for k, v in _changed(change, base, rules).items() if k not in done}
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
                    gone.append((section, _name(change)))
        if len(gone) == 1:
            found.append(
                _finding(answered, gone[0][0], None, f"the inserted item {gone[0][1]} is gone")
            )
        elif gone:
            names = ", ".join(n for _, n in gone)
            found.append(
                _finding(answered, gone[0][0], None, f"the inserted items {names} are gone")
            )
    return found
