"""Prompts and the declaration carry no word from an eval fixture's product.

An example taken from a fixture gives the eval its answer, so the eval measures the
example, not the rule (evals/README.md). Examples use a neutral domain instead.

Limits: a word list. It checks the `.md` prompts and the text generated from the latest
declaration; it does not catch the shape of a fixture defect, only its words.
"""

import re
from importlib import resources

import pytest

from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.instructions import format_instructions, review_criteria_part

# The products of the eval fixtures: PRD import, Shift Swap, Order Tracker, and their ids.
FIXTURE_WORDS = re.compile(
    r"\b(uploads?|uploaded|imports?|imported|swaps?|nurses?|wards?|clerks?|late orders?"
    r"|order tracker|shift swap|PRI)\b",
    re.IGNORECASE,
)

PROMPTS = resources.files("meridian.application.assistants.prompts")


def _texts() -> list[tuple[str, str]]:
    texts = [(p.name, p.read_text()) for p in PROMPTS.iterdir() if p.name.endswith(".md")]
    declaration = load_declaration()
    for doc_type in declaration.document_types:
        texts.append((f"format:{doc_type.id}", format_instructions(declaration, doc_type.id)))
        for drafting in (False, True):
            part = review_criteria_part(declaration, doc_type.id, drafting=drafting)
            texts.append((f"criteria:{doc_type.id}:{drafting}", part))
    return texts


@pytest.mark.parametrize(
    ("name", "text"), _texts(), ids=lambda v: v if isinstance(v, str) and len(v) < 60 else ""
)
def test_no_prompt_text_names_a_fixture_product(name: str, text: str) -> None:
    hits = sorted({m.group(0) for m in FIXTURE_WORDS.finditer(text)})
    assert not hits, f"{name} names a fixture product: {hits}"


def test_the_guard_catches_a_fixture_word() -> None:
    assert FIXTURE_WORDS.search("a product that receives uploaded files")
    assert FIXTURE_WORDS.search("GOAL-PRI-002")
    assert not FIXTURE_WORDS.search("a member renews a loan; important; reward")
