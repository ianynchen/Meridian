"""The ref graph of a document and its ancestors.

Nodes are block ids. An edge `a -> b` means block `a` names block `b`: a `ref`
field of an item holds `b`'s id, or an id appears in the text of `a`. Later
steps (slices, coherence groups, narrow re-checks) read this one graph.
"""

import re
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass

from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration

_META = frozenset({"id", "block_id", "authored_by"})


@dataclass(frozen=True)
class ItemGraph:
    """`names[b]`: the blocks `b` names. `named_by[b]`: the blocks that name `b`.
    `ids` maps an item id to its block id, the ancestors' items included."""

    names: Mapping[str, frozenset[str]]
    named_by: Mapping[str, frozenset[str]]
    ids: Mapping[str, str]

    def hop(self, blocks: Collection[str]) -> frozenset[str]:
        """The blocks, plus each block they name and each block that names them."""
        out = set(blocks)
        for block in blocks:
            out |= self.names.get(block, frozenset()) | self.named_by.get(block, frozenset())
        return frozenset(out)

    def named_in(self, text: str) -> frozenset[str]:
        """The blocks whose item id (a whole word, as an edge) or block id (a whole word) is
        in `text`."""
        found = _id_pattern(self.ids)
        by_id = set() if found is None else {self.ids[m] for m in found.findall(text)}
        return frozenset(by_id | {w for w in re.findall(r"[\w-]+", text) if w in self.names})


def _id_pattern(ids: Collection[str]) -> re.Pattern[str] | None:
    """Any of `ids` as a whole word; None without ids. Longest id first, and no id letter,
    digit or ".N" after it: CON-PRI-0 and CON-PRI-05x name nothing."""
    if not ids:
        return None
    return re.compile(
        r"(?<![\w-])(?:"
        + "|".join(map(re.escape, sorted(ids, key=len, reverse=True)))
        + r")(?!\w|\.\d)",
        re.ASCII,
    )


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for entry in value.values():
            yield from _strings(entry)
    elif isinstance(value, list | tuple):
        for entry in value:
            yield from _strings(entry)


def item_graph(
    declaration: Declaration,
    stored: StoredContent,
    ancestors: Mapping[str, StoredContent] | None = None,
) -> ItemGraph:
    """The graph of `stored`; `ancestors` add nodes and their own edges."""
    ids: dict[str, str] = {}
    for doc in (*(ancestors or {}).values(), stored):
        for items in doc.structured.values():
            for item in items:
                if isinstance(item_id := item.get("id"), str):
                    ids[item_id] = str(item["block_id"])
    found = _id_pattern(ids)
    docs = (*(ancestors or {}).values(), stored)
    blocks = {block for doc in docs for block in doc.block_ids()}
    names: dict[str, set[str]] = {block: set() for block in (*blocks, *ids.values())}

    def link(source: str, text: str) -> None:
        if found is not None:
            names[source].update(ids[m] for m in found.findall(text))

    for doc in docs:
        doc_type = declaration.document_type(doc.document_type)
        for section_id, narrative in doc.narrative.items():
            for block in narrative:
                if block.block_id is not None:
                    link(block.block_id, str(block.text))
        for section_id, items in doc.structured.items():
            section = doc_type.section(section_id)
            fields = {f.name: f.type for f in section.item.fields} if section.item else {}
            for item in items:
                source = str(item["block_id"])
                for key, value in item.items():
                    if key in _META:
                        continue
                    for text in _strings(value):
                        if fields.get(key) == "ref" and text in ids:
                            names[source].add(ids[text])
                        elif fields.get(key) == "block" and text in blocks:
                            names[source].add(text)
                        else:
                            link(source, text)
    for source, targets in names.items():
        targets.discard(source)
    named_by: dict[str, set[str]] = {block: set() for block in names}
    for source, targets in names.items():
        for target in targets:
            named_by[target].add(source)
    return ItemGraph(
        {b: frozenset(t) for b, t in names.items()},
        {b: frozenset(t) for b, t in named_by.items()},
        ids,
    )
