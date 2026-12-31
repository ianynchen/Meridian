"""The agents' prompts. The text lives in the Markdown files beside this module, so the
owner can read and edit it without reading Python; this module only loads and fills it
(`$name` placeholders, `string.Template`)."""

import hashlib
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
from importlib.resources import files
from string import Template
from typing import NamedTuple

from meridian.application.systems.model import strip_userinfo
from meridian.domain.docmodel import DocFinding, type_name

#: The prompt files of the current run, `{file: hash}` (prompt-versions §3); None outside a run.
_record: ContextVar[dict[str, str] | None] = ContextVar("prompt_record", default=None)
#: The prompt files whose text the open agent session receives, `{file: hash}`; None: no session.
_session: ContextVar[dict[str, str] | None] = ContextVar("session_prompts", default=None)
#: Texts that take the place of prompt files, `{file: text}`.
_under_test: ContextVar[Mapping[str, str] | None] = ContextVar("texts_under_test", default=None)
#: The parts of the review prompt that a replayed review tests, so that a loop may change them.
REVIEW_PARTS: tuple[str, ...] = ("review-find.md", "review-worth.md", "review-write.md")
#: The files of the review prompt.
_REVIEW_FILES = ("review-system.md", *REVIEW_PARTS)
#: The stored version of the review prompt that the process uses, `({file: text}, number)`;
#: None: the files. Not a context variable: each run starts in its own task.
_in_use: tuple[Mapping[str, str], int] | None = None
#: The version of each stored text that was in use, `{(file, hash): number}`: a run that started
#: before a change keeps its number.
_versions: dict[tuple[str, str], int] = {}


class PromptFile(NamedTuple):
    """A prompt file: its text without the frontmatter, the hash of that text, its version."""

    body: str
    digest: str
    version: int


class ActivePrompt(NamedTuple):
    """A prompt that is in use: its file without `.md`, its version, the hash of its text."""

    name: str
    version: int
    digest: str


def open_prompt_record() -> dict[str, str]:
    """Open a new, empty record in the current context and return it; each prompt file
    read after this in the context (and in the tasks it starts) is added to it. It closes
    the open session list: a new run never writes to the list of another run's session."""
    record: dict[str, str] = {}
    _record.set(record)
    _session.set(None)
    return record


def prompt_record() -> dict[str, str]:
    """The record open in the current context; a new one when none is open."""
    record = _record.get()
    return open_prompt_record() if record is None else record


def open_session_prompts(*parts: Mapping[str, str]) -> dict[str, str]:
    """Start the list of the next session in the current context, with the files of `parts`
    (read earlier for a part of its prompt); each file read after this is added to it."""
    listed = {name: digest for part in parts for name, digest in part.items()}
    _session.set(listed)
    return listed


@contextmanager
def session_prompts(*parts: Mapping[str, str]) -> Iterator[dict[str, str]]:
    """`open_session_prompts` for the block; the list that was open before is open again after
    it."""
    before = _session.get()
    try:
        yield open_session_prompts(*parts)
    finally:
        _session.set(before)


def current_session_prompts() -> dict[str, str] | None:
    """The live list, or None when no place opened one."""
    return _session.get()


class NextPrompt:
    """The files of the next prompt of the open session. They go to its list when the prompt is
    sent, because a run can end between: a prompt that is never sent is not listed."""

    def __init__(self) -> None:
        self._files: dict[str, str] = {}

    @contextmanager
    def read(self) -> Iterator[None]:
        """The block makes the prompt; its files take the place of those of the prompt before."""
        with session_prompts() as self._files:
            yield

    def sent(self) -> None:
        """Call it immediately before the turn."""
        if (listed := _session.get()) is not None:
            listed.update(self._files)


def named_prompts(files: Mapping[str, str]) -> list[dict[str, object]]:
    """The files of a list as `{title, version, hash}`, sorted by title."""
    return [
        {"title": name.removesuffix(".md"), "version": _version(name, digest), "hash": digest}
        for name, digest in sorted(files.items())
    ]


def _version(name: str, digest: str) -> int:
    """The version of the text of file `name` that has `digest`: that of the file, else that of
    the stored version that had it, else 0 (a text under test)."""
    file = _load(name)
    return file.version if digest == file.digest else _versions.get((name, digest), 0)


def _parse(name: str, raw: str) -> PromptFile:
    """Prompt file `name`: its body, without its frontmatter, and the frontmatter's `hash` (the
    body's sha256, first 12 hex characters; a test checks it against the body) and `version`."""
    head, _, body = raw.partition("\n---\n") if raw.startswith("---\n") else ("", "", raw)

    def value(key: str) -> str:
        for line in head.splitlines():
            if line.startswith(f"{key}: "):
                return line.removeprefix(f"{key}: ")
        raise ValueError(f"prompt file {name} has no `{key}:` in its frontmatter")

    return PromptFile(body.rstrip("\n"), value("hash"), int(value("version")))


@cache
def _load(name: str) -> PromptFile:
    return _parse(name, files(__package__).joinpath(name).read_text(encoding="utf-8"))


@contextmanager
def texts_under_test(texts: Mapping[str, str]) -> Iterator[None]:
    """For the block, in the current context only: each file of `texts` reads as its text."""
    token = _under_test.set(texts)
    try:
        yield
    finally:
        _under_test.reset(token)


def use_version(texts: Mapping[str, str] | None, version: int = 0) -> None:
    """For the process, from now on: each file of `texts` reads as its text, which is version
    `version` of the review prompt. None: the files."""
    global _in_use
    _in_use = None if texts is None else (dict(texts), version)
    for name, text in (texts or {}).items():
        if text != _load(name).body:  # an unchanged text is the file, with the file's version
            _versions[name, _digest(text)] = version


def _current(name: str) -> tuple[str, str]:
    """The text in use of file `name` and its hash; never a text under test."""
    text = None if _in_use is None else _in_use[0].get(name)
    if text is None:
        return _load(name).body, _load(name).digest
    return text, _digest(text)


def _read(name: str) -> tuple[str, str]:
    """What a prompt gets for file `name`, with its hash."""
    text = (_under_test.get() or {}).get(name)
    return _current(name) if text is None else (text, _digest(text))


def texts_in_use(names: Sequence[str]) -> dict[str, str]:
    """The texts in use of the files `names`; never a text under test."""
    return {name: _current(name)[0] for name in names}


def review_files() -> dict[str, str]:
    """The bodies of the files of the review prompt, as they are on disk."""
    return part_texts(_REVIEW_FILES)


def review_file_version() -> int:
    """The version of the review prompt on disk."""
    return _load("review-system.md").version


def review_prompt_version() -> int:
    """The version of the review prompt in use: the stored one, else that of its file."""
    return review_file_version() if _in_use is None else _in_use[1]


def review_key() -> str:
    """The hash of the texts that `review_system()` reads now; it records no file."""
    return _digest("".join(_read(name)[1] for name in _REVIEW_FILES))


def part_texts(names: Sequence[str]) -> dict[str, str]:
    """The bodies of the files `names`, as they are on disk."""
    return {name: _load(name).body for name in names}


def active_prompts() -> list[ActivePrompt]:
    """The prompts that this process uses: the text in use of each file, never a text under
    test."""
    names = sorted(f.name for f in files(__package__).iterdir() if f.name.endswith(".md"))
    return [
        ActivePrompt(name.removesuffix(".md"), _version(name, digest), digest)
        for name in names
        for digest in [_current(name)[1]]
    ]


def _digest(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()[:12]


def _text(name: str) -> str:
    body, digest = _read(name)
    for listed in (_record.get(), _session.get()):
        if listed is not None:
            listed[name] = digest
    return body


def _json(value: object) -> str:
    """`value` as the JSON that a prompt shows."""
    return json.dumps(value, ensure_ascii=False, indent=2)


def ste_system() -> str:
    """The first block of every verb's system prompt: the agent writes in ASD-STE100."""
    return _text("ste.md")


def prd_draft_system() -> str:
    """The draft verb's block of the system prompt, after `format_instructions(declaration,
    "prd")` (authoring-pipeline piece 4, decisions 1 and 2)."""
    return _text("prd-draft-system.md")


def revise_system() -> str:
    """The revise verb's block of the system prompt, after `format_instructions(declaration,
    type_id)` (DEC-0020 rule 2; journey §2)."""
    return _text("revise-system.md")


def review_system() -> str:
    """The review verb's block of the system prompt, after `format_instructions(declaration,
    type_id)`: the rules of piece 4 and the balance (journey §3, §4; DEC-0019)."""
    parts = {n.removeprefix("review-").removesuffix(".md"): _text(n) for n in REVIEW_PARTS}
    return Template(_text("review-system.md")).substitute(parts)


def extract_system() -> str:
    """The extract verb's block of the system prompt, after `format_instructions(declaration,
    "frd")`: the feature test of FR-1.14a and DEC-0014's split and merge rules."""
    return _text("extract-system.md")


def decisions_system() -> str:
    """The decisions verb's system prompt: what a decision record is."""
    return _text("decisions-system.md")


def builder_system() -> str:
    """The builder verb's system prompt: the planner who lists the questions it would have to
    guess (design-review-loop §5)."""
    return _text("builder-system.md")


def consistency_system() -> str:
    """The consistency verb's system prompt: what a stale block is, and the record format
    (consistency-pass §4.2)."""
    return _text("consistency-system.md")


def rate_system(ratings: str) -> str:
    """The rate verb's system prompt: the blocking test, with the declaration's `ratings` (one
    `- id: meaning` line each), and the output (rating-pass §3.4)."""
    return Template(_text("rate-system.md")).substitute(ratings=ratings)


def explain_system() -> str:
    """The explain verb's system prompt: the four parts of an explanation, their rules and an
    example (readable-items §3.4)."""
    return _text("explain-system.md")


def owner_brief_system() -> str:
    """The owner brief verb's system prompt: the five parts, the citations, the words rule and
    an example (owner-brief §3.3)."""
    return _text("owner-brief-system.md")


def complete_system(ratings: str) -> str:
    """The complete verb's system prompt: the four checks of a low-level TDD, their rules, the
    output with the declaration's `ratings` (one `- id: meaning` line each) and an example
    (completeness-pass §3.3)."""
    return Template(_text("complete-system.md")).substitute(ratings=ratings)


def examples_system() -> str:
    """The examples verb's system prompt: how to find a surprising case, its four conditions,
    the output, one good example and the cases that must not be given (MERIDIAN-295)."""
    return _text("examples-system.md")


def lookup_system() -> str:
    """The lookup verb's system prompt: the shared rules and one section for each mode (see
    `lookups.lookup_system`)."""
    return _text("lookup-system.md")


def prd_draft_prompt(title: str, brief_problem: str, brief_proposal: str) -> str:
    """The first turn's prompt: the owner's title and brief, verbatim under their headings."""
    return Template(_text("prd-draft.md")).substitute(
        title=title, brief_problem=brief_problem, brief_proposal=brief_proposal
    )


def retry_prompt(reason: str) -> str:
    """A repair turn's prompt after a turn with no usable output."""
    return Template(_text("retry.md")).substitute(reason=reason)


def repair_prompt(findings: list[DocFinding]) -> str:
    """A repair turn's prompt: one line per finding, `code — section/item/field — message`
    (an absent part is `-`)."""
    return Template(_text("repair.md")).substitute(findings=_finding_lines(findings))


def revise_prompt(
    markdown_with_markers: str, items: str, waiting: str, note: str, parent: str | None
) -> str:
    """The revise run's first prompt: the saved document with its block markers, the
    parent's (`None`: `no-parent.md`), every item, the waiting suggestions' reasons and
    the owner's note, each verbatim."""
    return Template(_text("revise.md")).substitute(
        document=markdown_with_markers,
        parent=_parent(parent),
        items=items,
        waiting=waiting,
        note=note,
    )


def answer_note(item_id: str) -> str:
    """The note of a revise run that turns the owner's answer on item `item_id` into a
    suggestion."""
    return Template(_text("revise-answer.md")).substitute(item=item_id)


def revise_retry_prompt(reason: str) -> str:
    """A revise repair turn's prompt after a turn with no usable output."""
    return Template(_text("revise-retry.md")).substitute(reason=reason)


def revise_repair_prompt(findings: list[DocFinding]) -> str:
    """A revise repair turn's prompt, its findings as in `repair_prompt`."""
    return Template(_text("revise-repair.md")).substitute(findings=_finding_lines(findings))


def review_prompt(
    markdown_with_markers: str,
    items: str,
    requests: str,
    parent: str | None,
    parent_diff: str | None,
    changed: str = "full",
) -> str:
    """The review run's first prompt: the latest revision with its block markers, the
    parent's (`None`: `no-parent.md`), every item, the open review requests, the
    parent's diff (`None`: `no-parent-change.md`) and the changed blocks (`full`, or a narrow
    re-check's JSON list), each verbatim."""
    return Template(_text("review.md")).substitute(
        changed=changed,
        document=markdown_with_markers,
        parent=_parent(parent),
        items=items,
        requests=requests,
        parent_diff=_text("no-parent-change.md") if parent_diff is None else parent_diff,
    )


def builder_prompt(markdown_with_markers: str, parent: str | None) -> str:
    """The builder run's first prompt: the low-level TDD with its block markers and its
    ancestors (`None`: `no-parent.md`), each verbatim."""
    return Template(_text("builder.md")).substitute(
        document=markdown_with_markers, parent=_parent(parent)
    )


def builder_retry_prompt(reason: str) -> str:
    """A builder repair turn's prompt after a turn with no usable output."""
    return Template(_text("builder-retry.md")).substitute(reason=reason)


def consistency_prompt(
    changes: str, document: str, labels: str, parent_changes: str = "None."
) -> str:
    """The consistency run's first prompt: the round's changes, the parent's changes since the
    document was last checked against it (consistency-pass §7), the whole latest document and
    the labels the records must use, each verbatim (consistency-pass §4.2)."""
    return Template(_text("consistency.md")).substitute(
        changes=changes, parent_changes=parent_changes, document=document, labels=labels
    )


def consistency_retry_prompt(reason: str) -> str:
    """A consistency repair turn's prompt after a turn with no usable output."""
    return Template(_text("consistency-retry.md")).substitute(reason=reason)


def consistency_repair_prompt(findings: list[DocFinding]) -> str:
    """A consistency repair turn's prompt, its findings as in `repair_prompt`."""
    return Template(_text("consistency-repair.md")).substitute(findings=_finding_lines(findings))


def consistency_fix_note(records: str) -> str:
    """The note of the revise run after a consistency pass: the fixed note of §4.3 and the
    records, one BLOCK, TEXT and WHY group for each stale block (consistency-pass §4.3)."""
    return Template(_text("consistency-fix.md")).substitute(records=records)


def rate_prompt(items: str) -> str:
    """A rater session's first prompt: the findings to rate (`items`, JSON, each with its `n`
    and its block), verbatim (rating-pass §3.3)."""
    return Template(_text("rate.md")).substitute(items=items)


def rate_repair_prompt(problems: str) -> str:
    """A rater session's repair turn: the reason its last turn had no usable output, or the
    failed checks, one line each (rating-pass §3.4)."""
    return Template(_text("rate-repair.md")).substitute(problems=problems)


def explain_prompt(document: str, items: str) -> str:
    """An explain session's first prompt: the whole document (`document`, markdown) and the
    items to explain (`items`, JSON, each with its `n` and its block), verbatim
    (readable-items §3.3)."""
    return Template(_text("explain.md")).substitute(document=document, items=items)


def explain_repair_prompt(problems: str) -> str:
    """An explain session's repair turn: the reason its last turn had no usable output, or the
    failed checks, one line each (readable-items §3.4)."""
    return Template(_text("explain-repair.md")).substitute(problems=problems)


def owner_brief_prompt(document: str, follows: str) -> str:
    """An owner brief session's first prompt: the whole reviewed revision (`document`,
    markdown) and the parent decisions it follows (`follows`, JSON), verbatim (owner-brief
    §3.2)."""
    return Template(_text("owner-brief.md")).substitute(document=document, follows=follows)


def owner_brief_repair_prompt(problems: str) -> str:
    """An owner brief session's repair turn: the reason its last turn had no usable output, or
    the failed checks, one line each (owner-brief §3.4)."""
    return Template(_text("owner-brief-repair.md")).substitute(problems=problems)


def complete_prompt(document: str, items: str, open_items: str) -> str:
    """A completeness session's first prompt: the whole document (`document`, markdown), the
    review's new items (`items`, JSON) and the notes of the document's open items
    (`open_items`, JSON), verbatim (completeness-pass §3.2)."""
    return Template(_text("complete.md")).substitute(
        document=document, items=items, open_items=open_items
    )


def complete_repair_prompt(problems: str) -> str:
    """A completeness session's repair turn: the reason its last turn had no usable output, or
    the gaps that failed an item check, one line each (completeness-pass §3.4)."""
    return Template(_text("complete-repair.md")).substitute(problems=problems)


def examples_prompt(
    document: str, parents: str, requirements: str, items: str, earlier: str
) -> str:
    """The first prompt of a session that finds surprising examples (MERIDIAN-295): the whole FRD
    (`document`, markdown), its ancestors in outline (`parents`, markdown), the ids to examine
    (`requirements`), the review's new `items` and the `earlier` examples with their states and
    reasons (each JSON), verbatim."""
    return Template(_text("examples.md")).substitute(
        document=document, parents=parents, requirements=requirements, items=items, earlier=earlier
    )


def examples_repair_prompt(problems: str) -> str:
    """The repair turn of an examples session: the reason its last turn had no usable output, or
    the examples that failed a check, one line for each problem."""
    return Template(_text("examples-repair.md")).substitute(problems=problems)


def executor_system() -> str:
    """The executor session's system prompt: the coding agent who lists the questions it
    would have to guess to build one work order (plan §5.3)."""
    return _text("executor-system.md")


def code_system() -> str:
    """The coding session's system prompt: the agent who builds one work order from its
    brief, test first, in a clone."""
    return _text("code-system.md")


def code_prompt(repo: str, branch: str, base: str, brief_path: str, report_path: str) -> str:
    """The first prompt of a coding run: the repository, the branch, the base branch and the
    paths of the brief and the run report."""
    return Template(_text("code.md")).substitute(
        repo=repo, branch=branch, base=base, brief_path=brief_path, report_path=report_path
    )


#: The words of a plan's prompts that differ by the type of its parent (integration plan spec,
#: "The run"): a component plan's parent is the low-level TDD of the component, an integration
#: plan's the TDD of the system, which takes each gap too (the plan has no clarifications).
_PARENT_WORDS = {
    "low-level-tdd": {
        "whole": "component",
        "example": "LF-LIB3-02",
        "module_example": "MOD-LIB3-02",
        "gap": "and the owner's answer to it is a clarification of the plan",
        "agent_call": 'Meridian puts all calls of this review on one list "The\n'
        "  agent's calls\". When the owner keeps the list, each call becomes an entry of\n"
        "  Clarifications, and the coding agent gets it with its work order.",
        "owner_answer": "Meridian raises a blocking question on the work order. The owner's"
        " answer\n  becomes an item of Clarifications of the plan, and the design is not opened"
        " again.",
        "asked_items": "an open question, an open finding, or a line of an open list"
        ' "The agent\'s calls"',
        "asked_closed": " When the item is closed\n  and its answer is in the Clarifications of the"
        " plan, give `answered` with a quote of the\n  entry, not `asked`.",
        "owner_refused": "an `owner` entry with no `home`",
        "unanswered_example": "When no document says it, give `owner` with the home\n"
        "`design`: another component sees the result.",
        "fix_clarifications": "For a finding on an item of Clarifications, change its `home` or"
        " the words of its\n   `answer`. Do not delete an item of Clarifications, and do not"
        " change what the owner\n   decided.",
        "plan_rules": "one work order is one pull request and a slice, not a layer;\n   each"
        " item of `builds` is built in full; a work order builds at most 3 modules, or its\n"
        "   `goal` says why it cannot be smaller; a work order has a `proof`, or a `no_proof`"
        " with\n   the reason; a new work order, or one whose work you change, gets a `tier` and a\n"
        "   `tier_reason`: judge what the coding agent must still work out, not the size;\n"
        "   `standard` is the default, also when you are not sure; `complex` when the way to\n"
        "   build it is open, when it changes a contract that existing code calls, or when its\n"
        "   result depends on timing or on recovery; `small` only for a mechanical change with\n"
        "   nothing to decide; do not add a tier to a work order that you do not change; no\n"
        "   code, no file path and no line number.",
    },
    "tdd": {
        "whole": "system",
        "example": "FLOW-LIB-02",
        "module_example": "FLOW-LIB-02",
        "gap": "and you raise it on the TDD too: an integration plan has no clarifications",
        "agent_call": "It raises no item: the coding agent makes the call itself.",
        "owner_answer": "But an integration plan asks the owner nothing: Meridian refuses an"
        " `owner`\n  entry, so give this gap as `parent`.",
        "asked_items": "an open question or an open finding",
        "asked_closed": "",
        "owner_refused": "an `owner` entry",
        "unanswered_example": "When no document says it, give `parent` on the item\n"
        "of the TDD that does not have the fact, with the fact in `call`.",
        "fix_clarifications": "An integration plan has no Clarifications: a fact that the TDD"
        " does not have\n   is a finding on the TDD (rule 4).",
        "plan_rules": "one work order is one pull request, and after it one or more\n"
        "   scenarios pass that did not pass before; `waits` names the fewest work orders that"
        "\n   its scenarios need; no code, no file path and no line number.",
    },
}


def _parent_words(parent: str) -> dict[str, str]:
    """The template values of a plan prompt that name the plan's parent, type id `parent`."""
    return {"parent_type": type_name(parent), **_PARENT_WORDS[parent]}


def executor_prompt(work_order: str, summary: str, before: str, design: str, parent: str) -> str:
    """An executor session's first prompt: one work order and the plan summary (JSON), the
    work orders done before it (`before`, JSON), and the design (the plan's parent, of type
    `parent`) with the items that the work order names in full."""
    return Template(_text("executor.md")).substitute(
        work_order=work_order,
        summary=summary,
        before=before,
        design=design,
        **_parent_words(parent),
    )


def review_executor_part(questions: str, parent: str) -> str:
    """The part the review of a plan after an executor pass adds to its first prompt: the
    coding agent's questions (`questions`, JSON, each with its `n`) and how to sort them
    (plan §5.3). An integration plan (`parent` the TDD) asks the owner nothing: its note
    says so (integration plan spec, "The run")."""
    note = "\n\n" + _text("review-executor-integration.md") if parent == "tdd" else ""
    return Template(_text("review-executor.md")).substitute(
        questions=questions, note=note, **_parent_words(parent)
    )


def review_builder_part(questions: str) -> str:
    """The part the review after a builder pass adds to its first prompt: the planner's
    questions (`questions`, JSON, each with its `n`) and how to sort them (§5)."""
    return Template(_text("review-builder.md")).substitute(questions=questions)


def extract_prompt(prd_markdown_with_markers: str) -> str:
    """The extract run's first prompt: the PRD's latest ratified revision with its block
    markers, verbatim."""
    return Template(_text("extract.md")).substitute(prd=prd_markdown_with_markers)


def decisions_prompt(
    markdown: str,
    items_json: str,
    domains_json: str,
    scope_json: str,
    promoted_json: str,
    waiting_json: str,
) -> str:
    """The decisions run's first prompt: the ratified document with its block markers, the
    items to record, the registered domains with their definitions, the document's scope,
    the promoted decisions it may relate to and the decisions that wait for its design, each
    as JSON and verbatim."""
    return Template(_text("decisions.md")).substitute(
        document=markdown,
        items=items_json,
        domains=domains_json,
        scope=scope_json,
        promoted=promoted_json,
        waiting=waiting_json,
    )


def decisions_retry_prompt(reason: str) -> str:
    """A decisions repair turn's prompt after a turn with no usable output."""
    return Template(_text("decisions-retry.md")).substitute(reason=reason)


def decisions_repair_prompt(findings: list[DocFinding]) -> str:
    """A decisions repair turn's prompt, its findings as in `repair_prompt`."""
    return Template(_text("decisions-repair.md")).substitute(findings=_finding_lines(findings))


def details_note(feature_id: str) -> str:
    """The note of a revise run that drafts the details of feature `feature_id`."""
    return Template(_text("details.md")).substitute(feature=feature_id)


def describe_note(sources: str, prd_current_state: str, today: str) -> str:
    """The note of a describe run: each chosen source as `name@commit`, the PRD's Current
    State text (or "none"), the rules of the describe verb and `today` for `as_of`."""
    return Template(_text("describe.md")).substitute(
        sources=sources, prd_current_state=prd_current_state, today=today
    )


def options_note() -> str:
    """The note of an options run: the rules of the options verb. The PRD comes with the
    parent in the run's prompt."""
    return _text("options.md") + "\n\n" + _text("research-use.md")


def design_note() -> str:
    """The note of a design run: the rules of the design verb."""
    return _text("design.md") + "\n\n" + _text("research-use.md")


def systems_part(systems: str) -> str:
    """The part that each revise run on a TDD adds to its first prompt: the Systems list
    (`systems`, one line for each system with its modules, then the repos) and how to name the
    system and the repo of each component (MERIDIAN-144)."""
    return Template(_text("systems.md")).substitute(systems=systems)


def project_system_part(name: str, *, tdd: bool = False) -> str:
    """The part that gives the system of the project (MERIDIAN-277). `name` is text that a
    person typed, so it goes in as one JSON string. `tdd` adds the rule of a TDD."""
    part, _, rule = _text("project-system.md").partition("\n## TDD\n")
    shown = Template(part).substitute(name=json.dumps(name, ensure_ascii=False)).strip()
    return f"{shown}\n\n{rule.strip()}" if tdd else shown


def decisions_apply_part(lines: str) -> str:
    """The part that a run adds to its first prompt (and the brief of a coding run adds): the
    promoted decisions in force, one line each (`lines`; empty: none applies), and the rule to
    obey them."""
    return Template(_text("decisions-apply.md")).substitute(
        decisions=lines or "No promoted decision applies."
    )


def decisions_code_rule(exceptions: str) -> str:
    """The rule of the part "Decisions in force" of a coding brief: obey each decision, or stop
    with a design gap. `exceptions`: the open deferrals; empty: no part "Known exceptions"."""
    rule, heading, known = _text("decisions-code.md").partition("### Known exceptions")
    if not exceptions:
        return rule.rstrip()
    return rule + heading + Template(known).substitute(exceptions=exceptions)


def review_web_note() -> str:
    """The part a review with web search adds to its first prompt (tdd-decide-first §2.2)."""
    return _text("review-web.md")


def review_evidence_part(evidence: str) -> str:
    """The part a `verified` review adds to its first prompt: the cites to read (`evidence`,
    one line each: never verified, or changed since their commit), and the answer for each
    (design-evidence §1.4)."""
    return Template(_text("review-evidence.md")).substitute(evidence=evidence)


def parent_items_part(items: str) -> str:
    """The part a low-level round or review adds to its first prompt: how to raise a finding
    on an ancestor (`parent_item`) and the items that the document raised there, open or
    closed by the owner with a reason (`items`, JSON; design-evidence §2)."""
    return Template(_text("parent-items.md")).substitute(items=items)


def design_details_note() -> str:
    """The note of a design-details run: the rules of the design-details verb."""
    return _text("design-details.md") + "\n\n" + _text("research-use.md")


def low_level_design_note() -> str:
    """The note of a low-level-design run: the rules of the low-level-design verb."""
    return _text("low-level-design.md") + "\n\n" + _text("research-use.md")


def plan_parent_items_part(items: str, parent: str) -> str:
    """The part a plan review adds to its first prompt: how to raise a finding on the plan's
    parent, of type `parent` (`parent_item`), and the items that the plan raised there, open or
    closed by the owner with a reason (`items`, JSON). The plan run has the same rules in its note (`plan.md`)."""
    return Template(_text("plan-parent-items.md")).substitute(items=items, **_parent_words(parent))


def plan_fix_note(findings: str, checks: str, items: str, parent: str) -> str:
    """The note of a plan-fix run (plan §5.5): the blocking findings to fix (`findings`, one
    line each), the checks that code runs on a plan (`checks`) and the items that the plan
    raised on its parent, of type `parent`, open or closed by the owner with a reason
    (`items`, JSON)."""
    return Template(_text("plan-fix.md")).substitute(
        findings=findings, checks=checks, items=items, **_parent_words(parent)
    )


def plan_note(checks: str, items: str) -> str:
    """The note of a plan run (docs/components/plan.md §4): the rules of the plan verb, the
    checks that code runs on a plan (`checks`, one line each) and the items that the plan
    raised on its low-level TDD, open or closed by the owner with a reason (`items`, JSON)."""
    return Template(_text("plan.md")).substitute(checks=checks, items=items)


def integration_plan_note(checks: str, table: str, components: str, items: str) -> str:
    """The note of a plan run on an integration plan (integration plan spec, "The run"): its
    rules, the checks that code runs on it (`checks`, one line each), the work orders that
    build each operation of a key flow (`table`, one line each), each component's input
    with its repo (`components`, JSON) and the items that the plan raised on the TDD, open or
    closed by the owner with a reason (`items`, JSON)."""
    return Template(_text("integration-plan.md")).substitute(
        checks=checks, table=table, components=components, items=items
    )


def system_review_prompt(
    dependencies: str, work_orders: str, scenarios: str, findings: str, decisions: str
) -> str:
    """The first turn of a review of all plans (MERIDIAN-132, "The input, built by code"): the
    four kinds of problem and the rules, then one block for each dependency
    (`dependencies`), each plan's work orders in short (`work_orders`, one line each), the
    system scenarios with their key flows (`scenarios`) and the earlier findings of this
    review with their state and reason (`findings`, JSON) and the promoted decisions in
    force of the TDD, one line each (`decisions`; MERIDIAN-222)."""
    return Template(_text("system-review.md")).substitute(
        dependencies=dependencies,
        work_orders=work_orders,
        scenarios=scenarios,
        findings=findings,
        decisions=decisions,
    )


def sources_part(sources: str, skipped: str, *, review: bool, current_architecture: bool) -> str:
    """The part a run on a design-stream document adds to its first prompt: the read tools
    at each source's commit (`sources`, one `name@commit` per line; "": `no-sources.md`),
    the sources with no commit (`skipped`, names) and, for a review, the check of the
    entries against the code. The sentences about the Current Architecture section (their
    evidence, the ban without sources, the check) are for a type that has it
    (`current_architecture`)."""
    line = Template(_text("sources-skipped.md")).substitute(names=skipped) + "\n" if skipped else ""
    if not sources:
        part = Template(_text("no-sources.md")).substitute(skipped=line)
        return (
            part + "\n" + _text("no-sources-evidence.md") if current_architecture else part.rstrip()
        )
    part = Template(_text("sources.md")).substitute(sources=sources, skipped=line)
    if not current_architecture:
        return part.rstrip() + "\n\n" + _text("sources-limit.md")
    part += "\n" + _text("sources-evidence.md") + "\n\n" + _text("sources-limit.md")
    return part + "\n\n" + _text("review-sources.md") if review else part


def review_retry_prompt(reason: str) -> str:
    """A review repair turn's prompt after a turn with no usable output."""
    return Template(_text("review-retry.md")).substitute(reason=reason)


def review_repair_prompt(findings: list[DocFinding]) -> str:
    """A review repair turn's prompt, its findings as in `repair_prompt`."""
    return Template(_text("review-repair.md")).substitute(findings=_finding_lines(findings))


def _parent(markdown_with_markers: str | None) -> str:
    return _text("no-parent.md") if markdown_with_markers is None else markdown_with_markers


def _finding_lines(findings: list[DocFinding]) -> str:
    return "\n".join(
        f"- {f.code} — {f.section or '-'}/{f.item or '-'}/{f.field or '-'} — {f.message}"
        for f in findings
    )


def review_decisions_part(promoted: str, provisional: str, not_checked: str) -> str:
    """The part a review of a deciding document adds to its first prompt: the promoted and
    the provisional decisions, one line each (this function turns an empty `promoted`
    into the text of `no-promoted.md` and an empty `provisional` into `no-decisions.md`), the
    lines `not_checked` names, and the conflict rule."""
    return Template(_text("review-decisions.md")).substitute(
        promoted=promoted or _text("no-promoted.md"),
        provisional=provisional or _text("no-decisions.md"),
        not_checked=_not_checked(not_checked),
    )


def _not_checked(lines: str) -> str:
    """The "cannot check" heading with `lines`; empty when there are no lines."""
    return f"\n\nWhat this review cannot check:\n{lines}" if lines else ""


def review_no_binnacle_part(not_checked: str) -> str:
    """The same part when no Binnacle is configured: no lists, the lines `not_checked` names."""
    return Template(_text("review-no-binnacle.md")).substitute(
        not_checked=_not_checked(not_checked)
    )


def research_system() -> str:
    """The system prompt of a research session (docs/components/research.md §4.3): the rule
    of the cite, how to research, and the rules of each claim."""
    return _text("research-system.md")


def research_subject_part(subject: str, decisions: str = "", doc_type: str = "") -> str:
    """The subject part of a research session's first prompt: what `subject` is and its
    questions, from `research-<doc_type>-<subject>.md` when the type has its own form (a
    PRD's `pitfalls` are of products, a TDD's of systems), else `research-<subject>.md`;
    `decisions` fills the list of recorded decisions (the subject `decisions`). Raises
    `FileNotFoundError` for a subject with no file."""
    own = f"research-{doc_type}-{subject}.md"
    name = (
        own if doc_type and files(__package__).joinpath(own).is_file() else f"research-{subject}.md"
    )
    return Template(_text(name)).safe_substitute(decisions=decisions)


def research_web_part(mode: str) -> str:
    """The web access of a research session, the section `mode` of `research-web.md`:
    "open" (search and pages), "search" (no page) or "off"."""
    sections = ("\n" + _text("research-web.md")).split("\n## ")[1:]
    return next(s for s in sections if s.startswith(mode + "\n")).split("\n", 1)[1].strip()


def research_sources_part(sources: str) -> str:
    """The sources part of a research session's first prompt: `sources`, one `name@commit`
    for each line; "": no source was chosen."""
    if not sources:
        return _text("research-no-sources.md")
    return Template(_text("research-sources.md")).substitute(sources=sources)


def research_prompt(
    subject: str, subject_part: str, web: str, sources: str, document: str, parents: str | None
) -> str:
    """A research session's first prompt: its one subject with its questions, the web
    access, the sources part, the document and its parents (`None`: `no-parent.md`)."""
    return Template(_text("research.md")).substitute(
        subject=subject,
        subject_part=subject_part,
        web=web,
        sources=sources,
        document=document,
        parents=_parent(parents),
    )


def research_retry_prompt(reason: str) -> str:
    """A research session's second turn after a turn with no usable output."""
    return Template(_text("research-retry.md")).substitute(reason=reason)


def research_repair_prompt(problems: Sequence[str]) -> str:
    """A research session's one repair turn: the claims that code refused, one for each line."""
    return Template(_text("research-repair.md")).substitute(
        problems="\n".join(f"- {p}" for p in problems)
    )


def research_join_system() -> str:
    """The system prompt of the join session of a research run (research.md §4.3, rule 17)."""
    return _text("research-join-system.md")


def research_join_prompt(claims: str, questions: str) -> str:
    """The join session's first prompt: the numbered claims and questions, as JSON."""
    return Template(_text("research-join.md")).substitute(claims=claims, questions=questions)


def research_join_repair_prompt(problems: Sequence[str]) -> str:
    """The join session's one repair turn: the parts of its answer that code refused."""
    return Template(_text("research-join-repair.md")).substitute(
        problems="\n".join(f"- {p}" for p in problems)
    )


def research_join_retry_prompt(reason: str) -> str:
    """The join session's second turn after a turn with no usable output."""
    return Template(_text("research-join-retry.md")).substitute(reason=reason)


def research_skip_prompt(subjects: str, sources: str, document: str, parents: str | None) -> str:
    """The research-skip check's first prompt (research.md §4.5): the rule, the subjects to
    judge (each with its subject part), the sources part ("none": no source), the document
    and its parents (`None`: `no-parent.md`)."""
    return Template(_text("research-skip.md")).substitute(
        subjects=subjects, sources=sources, document=document, parents=_parent(parents)
    )


def research_skip_repair_prompt(problems: Sequence[str]) -> str:
    """The research-skip check's one repair turn: what code refused, one for each line."""
    return Template(_text("research-skip-repair.md")).substitute(
        problems="\n".join(f"- {p}" for p in problems)
    )


def research_brief_part(problem: str, proposal: str) -> str:
    """The owner's brief, for a research session on a document that has no draft yet."""
    return Template(_text("research-brief.md")).substitute(problem=problem, proposal=proposal)


def prd_draft_answers_part(answers: str) -> str:
    """The owner's answers to the research questions that a PRD draft gets (research.md §16):
    with no draft yet, no answer run can put them in the document."""
    return Template(_text("prd-draft-answers.md")).substitute(answers=answers)


def prd_draft_research_part(claims: str) -> str:
    """The research that a PRD draft gets (research.md §4.7): the claims, as JSON, and the
    rule to follow each claim's `use` and to name the claims that an item rests on."""
    return (
        Template(_text("prd-draft-research.md")).substitute(claims=claims)
        + "\n\n"
        + _text("research-use.md")
    )


def check_propose_system() -> str:
    """The check-propose verb's system prompt: the order of trust of the files and the rules
    of the check command (MERIDIAN-151) and of the start command (MERIDIAN-293)."""
    return _text("check-propose-system.md")


def check_propose_prompt(name: str, url: str, branch: str, files: Sequence[tuple[str, str]]) -> str:
    """The check-propose first prompt: the repo (its URL with no `user:password@`) and each
    file's path and text. `substitute` does not read a `$` inside a value."""
    # the fence is longer than any run of backticks in the text, so a text cannot close it
    parts = []
    for path, text in files:
        fence = "`" * max([3, *(len(m) + 1 for m in re.findall(r"`+", text))])
        parts.append(f"## {path}\n\n{fence}\n{text}\n{fence}")
    return Template(_text("check-propose.md")).substitute(
        repo=f"Name: {name}\nURL: {strip_userinfo(url)}\nBranch: {branch}",
        files="\n\n".join(parts),
    )


def code_review_system() -> str:
    """The code-review verb's system prompt: the review, the re-review and the dispute answer."""
    return _text("code-review-system.md")


def code_review_prompt(
    sources: str, brief: str, report: str, instructions: str, known: str, package: str
) -> str:
    """The first prompt of a review of the change."""
    return Template(_text("code-review.md")).substitute(
        sources=sources, brief=brief, report=report, instructions=instructions, known=known,
        package=package,
    )  # fmt: skip


def re_review_prompt(
    sources: str, brief: str, instructions: str, findings: str, fix_package: str, report: str
) -> str:
    """The prompt of a re-review of the findings that a fix claims to close."""
    return Template(_text("re-review.md")).substitute(
        sources=sources, brief=brief, instructions=instructions, findings=findings,
        fix_package=fix_package, report=report,
    )  # fmt: skip


def dispute_answer_prompt(
    lens: str, sources: str, instructions: str, finding: str, dispute: str
) -> str:
    """The prompt of the answer to a dispute of one finding."""
    return Template(_text("dispute-answer.md")).substitute(
        lens=lens, sources=sources, instructions=instructions, finding=finding, dispute=dispute
    )


def dispute_red_proof_prompt(
    sources: str, brief: str, instructions: str, package: str, finding: str, dispute: str
) -> str:
    """The prompt of the answer to a dispute of a red proof finding."""
    return Template(_text("dispute-red-proof.md")).substitute(
        sources=sources, brief=brief, instructions=instructions, package=package, finding=finding,
        dispute=dispute,
    )  # fmt: skip


def dispute_planted_bug_prompt(
    sources: str, brief: str, instructions: str, package: str, finding: str, dispute: str
) -> str:
    """The prompt of the answer to a dispute of a planted bug finding."""
    return Template(_text("dispute-planted-bug.md")).substitute(
        sources=sources, brief=brief, instructions=instructions, package=package, finding=finding,
        dispute=dispute,
    )  # fmt: skip


def dispute_decision_prompt(
    sources: str, brief: str, instructions: str, finding: str, dispute: str
) -> str:
    """The prompt of the answer to a dispute of a finding of the decision check."""
    return Template(_text("dispute-decision.md")).substitute(
        sources=sources, brief=brief, instructions=instructions, finding=finding, dispute=dispute
    )


def decision_check_system() -> str:
    """The system prompt of the check of a change against the promoted decisions."""
    return _text("decision-check-system.md")


def decision_check_prompt(
    sources: str, brief: str, instructions: str, decisions: str, deferrals: str, earlier: str,
    package: str,
) -> str:  # fmt: skip
    """The first prompt of a decision check."""
    return Template(_text("decision-check.md")).substitute(
        sources=sources, brief=brief, instructions=instructions, decisions=decisions,
        deferrals=deferrals, earlier=earlier, package=package,
    )  # fmt: skip


def decision_check_retry_prompt(missing: str) -> str:
    """The second turn of a decision check: `missing` names what the first answer did not give."""
    return Template(_text("decision-check-retry.md")).substitute(missing=missing)


def earlier_tests_system() -> str:
    """The system prompt of the check of the changed tests of earlier scenarios."""
    return _text("earlier-tests-system.md")


def earlier_tests_prompt(
    sources: str, brief: str, instructions: str, scenarios: str, files: str, package: str
) -> str:
    """The first prompt of a check of the changed tests of earlier scenarios."""
    return Template(_text("earlier-tests.md")).substitute(
        sources=sources, brief=brief, instructions=instructions, scenarios=scenarios, files=files,
        package=package,
    )  # fmt: skip


def earlier_tests_retry_prompt(problems: str) -> str:
    """The second turn: `problems` names the scenarios to answer again."""
    return Template(_text("earlier-tests-retry.md")).substitute(problems=problems)


def pr_review_system() -> str:
    """The system prompt of a lens of the pull request review and of its dispute answer."""
    return _text("pr-review-system.md")


def pr_lens(name: str) -> str:
    """The focus of one lens: the body of `pr-lens-<name>.md`."""
    return _text(f"pr-lens-{name}.md")


def pr_review_prompt(
    lens: str, sources: str, brief: str, instructions: str, package: str, pr_text: str
) -> str:
    """The first prompt of a lens."""
    return Template(_text("pr-review.md")).substitute(
        lens=lens, sources=sources, brief=brief, instructions=instructions, package=package,
        pr_text=pr_text,
    )  # fmt: skip


def verify_system() -> str:
    """The verify verb's system prompt."""
    return _text("verify-system.md")


def verify_prompt(sources: str, brief: str, instructions: str, package: str, findings: str) -> str:
    """The first prompt of the verifier."""
    return Template(_text("verify.md")).substitute(
        sources=sources, brief=brief, instructions=instructions, package=package,
        findings=findings,
    )  # fmt: skip


def review_brief_system() -> str:
    """The system prompt of the review brief turn."""
    return _text("review-brief-system.md")


def review_brief_prompt(
    work_order: str, sources: str, package: str, findings: str, gate: str, calls: str, tests: str
) -> str:
    """The prompt of the review brief turn."""
    return Template(_text("review-brief.md")).substitute(
        work_order=work_order, sources=sources, package=package, findings=findings, gate=gate,
        calls=calls, tests=tests,
    )  # fmt: skip


def code_fix_prompt(round: int, cap: int, findings: str, exceptions: str, services: str) -> str:
    """The prompt of a fix turn in the coding session. `exceptions`: the open deferrals; `services`:
    the line that says if the session has Docker."""
    return Template(_text("code-fix.md")).substitute(
        round=round, cap=cap, findings=findings, exceptions=exceptions or "None.",
        services=services,
    )  # fmt: skip


def code_fresh_prompt(
    attempts: int, round: int, cap: int, brief_path: str, report_path: str, base: str,
    findings: str, exceptions: str, services: str,
) -> str:  # fmt: skip
    """The first prompt of a fresh coding session that fixes the findings. `exceptions`: the open
    deferrals; `services`: the line that says if the session has Docker."""
    return Template(_text("code-fresh.md")).substitute(
        attempts=attempts, round=round, cap=cap, brief_path=brief_path, report_path=report_path,
        base=base, findings=findings, exceptions=exceptions or "None.", services=services,
    )  # fmt: skip


def integration_test_system() -> str:
    """The system prompt of the test agent of an integration run: it writes the system tests and
    never the product code (MERIDIAN-158). The correction agent has `code_system`."""
    return _text("integration-test-system.md")


def integration_test_prompt(
    repo: str, branch: str, base: str, brief_path: str, report_path: str
) -> str:
    """The first prompt of the test agent, also on a new start of the run."""
    return Template(_text("integration-test.md")).substitute(
        repo=repo, branch=branch, base=base, brief_path=brief_path, report_path=report_path
    )


def integration_test_fix_prompt(
    round: int, cap: int, brief_path: str, report_path: str, base: str, findings: str,
    exceptions: str, services: str,
) -> str:  # fmt: skip
    """The prompt of a fix round of the test agent, in its own session or in a new one.
    `base`: the base branch; `exceptions`: the open deferrals; `services`: the line that says if the
    session has Docker."""
    return Template(_text("integration-test-fix.md")).substitute(
        round=round, cap=cap, brief_path=brief_path, report_path=report_path, base=base,
        findings=findings, exceptions=exceptions or "None.", services=services,
    )  # fmt: skip


def integration_correct_prompt(
    round: int, cap: int, brief_path: str, report_path: str, base: str, findings: str,
    exceptions: str, services: str, protected: Sequence[str],
) -> str:  # fmt: skip
    """The prompt of a round of the correction agent, in its own session or in a new one.
    `protected`: the paths of the files that it cannot change."""
    return Template(_text("integration-correct.md")).substitute(
        round=round, cap=cap, brief_path=brief_path, report_path=report_path, base=base,
        findings=findings, exceptions=exceptions or "None.", services=services,
        protected="\n".join(f"- `{path}`" for path in protected),
    )  # fmt: skip


def pin_propose_system() -> str:
    """The pin-propose verb's system prompt: what a decision applies to, the domain and the
    reason (MERIDIAN-234)."""
    return _text("pin-propose-system.md")


def pin_propose_prompt(
    decisions: Sequence[dict[str, object]],
    entries: Sequence[tuple[str, str, Sequence[str]]],
    domains: Sequence[tuple[str, str]],
) -> str:
    """The pin-propose first prompt: the batch (each decision as a dict), the `(name, kind,
    systems)` of each system and module (`systems` is the systems of a module), and the
    `(name, definition)` of each domain."""
    return Template(_text("pin-propose.md")).substitute(
        decisions=_json(list(decisions)),
        entries="\n".join(_entry_line(name, kind, systems) for name, kind, systems in entries)
        or "(none)",
        domains="\n".join(f"- {name}: {definition}" for name, definition in domains),
    )


def _entry_line(name: str, kind: str, systems: Sequence[str]) -> str:
    if kind != "module":
        return f"- {name} ({kind})"
    if not systems:
        return f"- {name} (module, of no system)"
    return f"- {name} (module, of the system{'s' if len(systems) > 1 else ''} {', '.join(systems)})"


def appraise_system() -> str:
    """The appraise verb's system prompt for the items that agents raised (MERIDIAN-256): what is
    needed, where, how the item was raised, and what the review as a whole did not ask."""
    return _text("appraise-system.md")


def appraise_missed_system() -> str:
    """The appraise verb's system prompt for the problems that somebody else found."""
    return _text("appraise-missed-system.md")


def appraise_prompt(
    chain: str, criteria: str, parents: str | None, doc_type: str, document: str, earlier: str,
    items: str, *, no_review: bool, narrow: bool,
) -> str:  # fmt: skip
    """The first prompt of an appraise session: the document types (`chain`), the criteria of
    `doc_type`, the parents (`None`: `no-parent.md`), the document, and the earlier items and the
    items (JSON). `no_review`: the items are of a draft, so there is no review to judge as a whole;
    `narrow`: the review read only the changed blocks, so it is not judged as a whole."""
    why = (
        "The items are not from a review" if no_review
        else "The review read only the changed blocks" if narrow
        else ""
    )  # fmt: skip
    whole = f" {why}: give empty lists in `not_asked` and `later_text`." if why else ""
    return Template(_text("appraise.md")).substitute(
        chain=chain, criteria=criteria, parents=_parent(parents), doc_type=doc_type,
        document=document, earlier=earlier, items=items, whole=whole,
    )  # fmt: skip


def appraise_repair_prompt(problems: str) -> str:
    """An appraise session's repair turn: what is wrong with its last answer, one line each."""
    return Template(_text("appraise-repair.md")).substitute(problems=problems)


def match_defects_system() -> str:
    """The match-defects verb's system prompt: when a finding reports a known defect
    (MERIDIAN-259)."""
    return _text("match-defects-system.md")


def match_defects_prompt(
    defects: Mapping[str, str], findings: Sequence[Mapping[str, object]]
) -> str:
    """The prompt of a match-defects session: the known defects (`{id: text}`) and the
    findings with their place; each gets its number `n` here, from 1."""
    numbered = [{"n": n, **finding} for n, finding in enumerate(findings, 1)]
    return Template(_text("match-defects.md")).substitute(
        defects=_json(defects), findings=_json(numbered)
    )


def review_around() -> str:
    """The text of the review verb's block that is not in `REVIEW_PARTS`, as it is on disk, with a
    mark at the place of each part."""
    marks = {
        n.removeprefix("review-").removesuffix(".md"): f'<part name="{n}"/>' for n in REVIEW_PARTS
    }
    return Template(_load("review-system.md").body).substitute(marks)


def improve_system() -> str:
    """The improve verb's system prompt: how to write a better text from the faults of the last
    reviews (MERIDIAN-259)."""
    return _text("improve-system.md")


def improve_prompt(
    parts: Mapping[str, str],
    around: str,
    faults: Mapping[str, Sequence[Mapping[str, object]]],
    refusals: Sequence[str],
    *,
    now: int,
    most: int,
) -> str:
    """The first prompt of an improve session: the current `parts` (`{file: text}`), the fixed
    text `around` them, what the judge counts, the `faults` of each case, the reasons of the owner's
    `refusals`, and the characters of all parts together: `now`, and at `most`."""
    shown = "\n\n".join(f'<part name="{name}">\n{text}\n</part>' for name, text in parts.items())
    return Template(_text("improve.md")).substitute(
        parts=shown,
        around=around,
        judge=appraise_system(),
        faults=_json(faults),
        refusals=_json([*refusals]),
        now=now,
        most=most,
    )
