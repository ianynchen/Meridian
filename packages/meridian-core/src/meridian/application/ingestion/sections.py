"""Split a record body into `## ` sections and read them as decision fields (spec §3)."""

from collections.abc import Mapping, Sequence
from typing import Final

# The spec §3 table: field -> accepted headings. Matched after strip() and casefold().
FIELD_HEADINGS: Final[Mapping[str, tuple[str, ...]]] = {
    "scenario": ("Scenario", "Context", "The question"),
    "outcome": ("Outcome", "Decision", "The decision"),
    "reasoning": ("Reasoning", "Rationale", "Why (ranked)"),
    "consequences": ("Consequences", "Consequences and risks", "Risks accepted"),
    "options_considered": ("Options considered", "Alternatives rejected", "What was evaluated"),
    "revisit_trigger": ("Revisit trigger", "Revisit when"),
}
# A record without one of these cannot become a decision; it is a finding, not a guess.
REQUIRED_FIELDS: Final = ("scenario", "outcome", "reasoning")

_FENCES: Final = ("```", "~~~")


def split_sections(body: str) -> list[tuple[str, str]]:
    """Split `body` at its `## ` lines, in document order.

    Returns `(heading text, section text)` pairs. Only level-two headings open a section
    (a `###` line stays inside its section), and a `## ` line inside a fenced code block
    does not. Text before the first heading belongs to no section. Section text is the raw
    lines up to the next heading, unstripped.
    """
    sections: list[tuple[str, list[str]]] = []
    fence: str | None = None
    for line in body.split("\n"):
        marker = next((f for f in _FENCES if line.lstrip().startswith(f)), None)
        if marker is not None:
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
        elif fence is None and line.startswith("## "):
            sections.append((line[3:].strip(), []))
            continue
        if sections:
            sections[-1][1].append(line)
    return [(heading, "\n".join(lines)) for heading, lines in sections]


def field_text(sections: Sequence[tuple[str, str]], field: str) -> str | None:
    """The text of the section(s) whose heading is a synonym of `field`.

    One match gives its stripped text. Several matches give each as `## <heading>` plus its
    text, joined by a blank line in document order. `None` when nothing matches or every
    match is whitespace only. `field` must be a key of `FIELD_HEADINGS` (else `KeyError`).
    """
    accepted = {heading.casefold() for heading in FIELD_HEADINGS[field]}
    matches = [
        (heading, text.strip())
        for heading, text in sections
        if heading.strip().casefold() in accepted and text.strip()
    ]
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0][1]
    return "\n\n".join(f"## {heading}\n{text}" for heading, text in matches)
