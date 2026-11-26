"""`read_items`: the full text of items and blocks of the document and its ancestors.

Code records each block it returns (`seen`); a later step lets a run change only a block
it has in full text or has read."""

import re
from collections.abc import Mapping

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
    ) -> None:
        self.budget = budget  # the run's one count, shared with the source reads
        self._declaration = declaration
        self._title = title
        self._docs = (*ancestors.values(), stored)
        self._ids = item_graph(declaration, stored, ancestors).ids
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

    def tool(self) -> EngineTool:
        return EngineTool(
            "read_items",
            "Read the full text of items or blocks of the document and its parents, by item id"
            " (such as DD-PRI4-17) or block id.",
            {
                "type": "object",
                "properties": {"ids": {"type": "array", "items": {"type": "string"}}},
                "required": ["ids"],
                "additionalProperties": False,
            },
            self.read_items,
        )
