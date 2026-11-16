"""The PRD draft verb's prompts (journey §3; authoring-pipeline piece 4, decisions 1 and 2).

The format part of the system prompt is `format_instructions`; this module adds only the
verb's own behaviour, the user prompt that carries the brief, and the repair prompt.
"""

from meridian.domain.docmodel import DocFinding

#: The draft verb's block of the system prompt, after `format_instructions(declaration,
#: "prd")`: decision 1 (draft first) and decision 2 (four visible responses to a gap).
PRD_DRAFT_SYSTEM = (
    "Write the complete PRD now, from the title and the brief you are given. "
    "Do not ask the operator anything first.\n"
    "For each thing the brief does not say, do one of four things: recommend content, "
    "ask a question, make an assumption, or ask the operator to confirm an assumption. "
    "Each one is a review item with a kind (recommendation, question, assumption or "
    "confirmation) and a rating, so the operator sees it.\n"
)


def prd_draft_prompt(title: str, brief_problem: str, brief_proposal: str) -> str:
    """The first turn's prompt: the operator's title and brief, quoted verbatim under
    their headings. Nothing is escaped or trimmed."""
    return (
        f"# Title\n\n{title}\n\n"
        f"# The problem users face today\n\n{brief_problem}\n\n"
        f"# What we want to do\n\n{brief_proposal}\n"
    )


def retry_prompt(reason: str) -> str:
    """A repair turn's prompt after a turn with no usable output: the engine's `reason`,
    then the request for the whole document again."""
    return (
        f"Your last turn produced no usable document: {reason}\n\n"
        "Return the whole document in the required format."
    )


def repair_prompt(findings: list[DocFinding]) -> str:
    """A repair turn's prompt: one line per finding, `code — section/item/field — message`
    (an absent part is `-`), then the request for the whole document again."""
    lines = [
        f"- {f.code} — {f.section or '-'}/{f.item or '-'}/{f.field or '-'} — {f.message}"
        for f in findings
    ]
    return (
        "Your document failed these checks:\n"
        + "\n".join(lines)
        + "\n\nReturn the whole corrected document."
    )
