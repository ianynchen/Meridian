"""`read_items`: the full text of items and blocks of the document, its ancestors and, for a
low-level TDD, its ratified siblings (MERIDIAN-107: a caller names the builder's details).

Code records each block it returns (`seen`); a later step lets a run change only a block
it has in full text or has read."""

import re
from collections.abc import Mapping, Sequence

from meridian.application.assistants.budget import BUDGET_USED, ReadBudget
from meridian.application.assistants.engine import EngineTool
from meridian.application.authoring.render import render_markdown
from meridian.application.docmodel import item_graph
from meridian.domain.authoring import StoredContent
from meridian.domain.docmodel import Declaration

# a rendered block starts at its marker; a heading has no marker of its own
_PART = re.compile(r"\n\n(?=<!-- mdid:|## )")
_MARKER = re.compile(r"<!-- mdid:(.+?) -->\n")


class ItemReads:
    def __init__(
        self,
        declaration: Declaration,
        title: str,
        stored: StoredContent,
        ancestors: Mapping[str, StoredContent],
        budget: ReadBudget,
        siblings: Sequence[tuple[str, StoredContent]] = (),
    ) -> None:
        self.budget = budget  # the run's one count, shared with the source reads
        self._declaration = declaration
        self._title = title
        self._siblings = siblings  # (title, ratified content): read only
        self._docs = (*ancestors.values(), *(s for _, s in siblings), stored)
        self._ids: dict[str, str] = {}
        for _, sibling in siblings:
            self._ids.update(item_graph(declaration, sibling, ancestors).ids)
        self._ids.update(item_graph(declaration, stored, ancestors).ids)  # its own ids win
        self._blocks = frozenset().union(*(d.block_ids() for d in self._docs))
        self.seen: set[str] = set()

    async def read_items(self, ids: list[str]) -> str:
        """The full text of each item id or block id; an unknown id is named."""
        wanted = {i: self._ids.get(i, i) for i in ids}
        unknown = [i for i, block in wanted.items() if block not in self._blocks]
        full = {block for block in wanted.values() if block in self._blocks}
        texts: dict[str, str] = {}
        for doc in self._docs:
            markdown = render_markdown(self._declaration, self._title, doc, full=full)
            for part in _PART.split(markdown):
                if (m := _MARKER.match(part)) and m.group(1) in full:
                    texts[m.group(1)] = part
        unknown += [
            i for i, block in wanted.items() if block in self._blocks and block not in texts
        ]
        out = [texts[b] for b in dict.fromkeys(wanted.values()) if b in texts]
        if unknown:
            out.append(
                "Unknown ids (not an item or a block of this document): " + ", ".join(unknown)
            )
        text = "\n\n".join(out)
        if not self.budget.charge(text):
            return BUDGET_USED
        self.seen |= texts.keys()
        return text

    def _sibling_index(self) -> str:
        """One line for each sibling: its title and its contract details with their operations."""
        lines = []
        for title, content in self._siblings:
            details = []
            for e in content.structured.get("contract-details", ()):
                ops = e.get("operations")
                names = ", ".join(str(o) for o in ops) if isinstance(ops, list) else ""
                details.append(f"{e.get('id')} ({names})")
            lines.append(f"{title}: {'; '.join(details) or 'no contract details'}")
        if not lines:
            return ""
        return (
            " It also reads the ratified low-level TDD of each sibling component, read only: "
            + " | ".join(lines)
            + "."
        )

    def tool(self) -> EngineTool:
        return EngineTool(
            "read_items",
            "Read the full text of items or blocks of the document and its parents, by item id"
            " (such as DD-PRI4-17) or block id." + self._sibling_index(),
            {
                "type": "object",
                "properties": {"ids": {"type": "array", "items": {"type": "string"}}},
                "required": ["ids"],
                "additionalProperties": False,
            },
            self.read_items,
        )
