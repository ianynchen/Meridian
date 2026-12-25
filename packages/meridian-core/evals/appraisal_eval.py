"""The one-time check of the appraisal against joint answers (MERIDIAN-256; the design, "Verify the
appraisal, one time").

`choose` takes 25 findings that nobody has judged from an export of the trial databases, and writes
`sheet.md` (the owner answers in it, and it shows no other answer), a file for each finding with the
whole document and its parents, and `chosen.json` (what `run` needs, with the texts of that time and
the items that were raised before). The databases are only read. After the owner and Claude agree
on each answer, `run` gives each finding to the product's appraiser, prints each difference and the
total, and ends with 1 below 21.
Usage: `appraisal_eval.py choose --items FILE --judged FILE --out DIR` (DIR must be new), then
`appraisal_eval.py run --chosen DIR/chosen.json --answers FILE`.
"""

import argparse
import asyncio
import json
import random
import re
import sys
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import psycopg
from common import MODEL, live_engine
from dsn_guard import require_test_dsn
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from pydantic import TypeAdapter

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.appraisal import Appraiser, Group, RaisedItem
from meridian.application.assistants.appraisal_groups import (
    _markdown,
    judged_items,
    raised_before,
)
from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.authoring.reads import DocumentReads
from meridian.application.docmodel import load_declaration
from meridian.application.docmodel.evidence import without_markers
from meridian.application.ports import AppraisalRow, ThreadMessageRow, ThreadRow

#: How many findings of each document type.
CHOICE = {"prd": 7, "frd": 6, "tdd": 6, "low-level-tdd": 6}
SEED = 256
PASS = 21
#: A shorter document has too little text to judge a finding on it.
MIN_TEXT_CHARS = 3000
#: The sheet shows no more of a section.
MAX_SECTION_CHARS = 7000
#: The answers of the sheet. The appraiser can also say `not-decided`: that is a difference.
NEEDS = ("decision", "correction", "nothing")
#: The start of each finding that code writes: no prompt can improve it.
BY_CODE = (
    "Sextant is absent",
    "The tool limit was reached",
    "Extraction decomposed the PRD without knowledge",
    "the fix of item",
)

SHEET_HEAD = """# 25 findings: what is needed, and in which document?

For each finding, keep one word on each of the two lines.

- **decision**: there are two or more good answers, and the documents do not choose.
- **correction**: there is one sensible answer, which follows from what is already decided.
- **nothing**: the finding is not true, the point is already settled, or the change has no effect.
- **Document**: the highest document where the decision is missing or the text is wrong. It can be
  another document than the one with the finding. For "nothing" it does not count.
"""


@dataclass(frozen=True)
class Chosen:
    """One finding of the check, alone in its group. Its number is its place in the list."""

    title: str  # of the document
    group: Group


@dataclass(frozen=True)
class Answer:
    need: str
    document: str | None  # None: only with `nothing`


_CHOSEN = TypeAdapter(list[Chosen])


# -- choose ------------------------------------------------------------------


def _usable(item: Mapping[str, Any]) -> bool:
    """A finding of an agent on its own document, not of a test seed."""
    first = item["msgs"][0]
    return bool(
        item["kind"] == "finding"
        and "Acme" not in item["doc_title"]
        and "integ" not in item["db"]
        and item["origin_document_id"] in (None, item["document_id"])
        and (item["raised_on_revision"] or item["raised_on_proposal"])
        and first["author"].startswith("agent:")
        and not first["body"].startswith(BY_CODE)
    )


def candidates(
    items: Sequence[Mapping[str, Any]], judged: Collection[str]
) -> list[Mapping[str, Any]]:
    """The usable findings of the types of `CHOICE` that nobody has judged."""
    return [i for i in items if i["doc_type"] in CHOICE and i["id"] not in judged and _usable(i)]


def judgeable(group: Group) -> bool:
    """Whether the text and each parent, up to the PRD, were there when the finding was raised."""
    declaration = load_declaration()
    chain: list[str] = []
    above = declaration.document_type(group.doc_type).parent
    while above is not None:
        chain.insert(0, above)
        above = declaration.document_type(above).parent
    return [t for t, _ in group.parents] == chain and len(group.text) >= MIN_TEXT_CHARS


def choose(items: Sequence[Mapping[str, Any]], seed: int = SEED) -> list[Mapping[str, Any]]:
    """The number of `CHOICE` for each type. Each next one comes from the document, then the
    database, with the fewest so far: some databases are copies of one document."""
    rnd = random.Random(seed)
    pool = sorted(items, key=lambda i: i["id"])
    rnd.shuffle(pool)
    chosen: list[Mapping[str, Any]] = []
    for doc_type, count in CHOICE.items():
        left = [i for i in pool if i["doc_type"] == doc_type]
        if len(left) < count:
            raise ValueError(f"{doc_type}: {len(left)} findings to choose from, {count} needed")
        used: Counter[str] = Counter()
        for _ in range(count):
            found = min(left, key=lambda i: (used[i["document_id"]], used[i["db"]]))
            left.remove(found)
            used.update((found["document_id"], found["db"]))
            chosen.append(found)
    return chosen


def dsn_of(database: str) -> str:
    """A local trial database, only to read. Raises when its name does not end in `_test`."""
    read_only = "-c default_transaction_read_only=on"
    dsn = make_conninfo(host="localhost", dbname=database, options=read_only)
    return str(require_test_dsn(dsn))


def round_of(
    finding: str, doc_type: str, items: Sequence[Mapping[str, Any]], run: Mapping[str, Any] | None
) -> dict[str, Any]:
    """The fields of the group that come from the round: the review `run` that raised the finding
    (None when `run` is another step), if it was full, and the earlier of the document's `items`."""
    threads = [_thread(i) for i in items]
    messages = [m for i in items for m in _messages(i)]
    at = next(t.created_at for t in threads if str(t.id) == finding)
    review = run if run is not None and run["verb"] == "review" else None
    return {
        "run_id": review and review["id"],
        "full": review is None or (review["usage"] or {}).get("review_scope") == "full",
        "earlier": raised_before(
            judged_items(threads, messages, doc_type), review["started_at"] if review else at
        ),
    }


def _thread(item: Mapping[str, Any]) -> ThreadRow:
    return TypeAdapter(ThreadRow).validate_python({**item, "class_": item["class"]})


def _messages(item: Mapping[str, Any]) -> tuple[ThreadMessageRow, ...]:
    return TypeAdapter(tuple[ThreadMessageRow, ...]).validate_python(item["msgs"])


def _round_in_database(item: Mapping[str, Any], doc_type: str) -> dict[str, Any]:
    """`round_of` from the finding's own database: the export has each item one time, but some
    databases are copies that went on apart. The store cannot read them: they lack new columns."""
    with psycopg.connect(dsn_of(item["db"]), row_factory=dict_row) as conn:
        items = conn.execute(
            "SELECT t.*, (SELECT json_agg(m ORDER BY m.created_at, m.id)"
            " FROM meridian.thread_message m WHERE m.thread_id = t.id) AS msgs"
            " FROM meridian.thread t WHERE t.document_id = %s ORDER BY t.created_at, t.id",
            (item["document_id"],),
        ).fetchall()
        run = conn.execute(
            "SELECT id, verb, started_at, usage FROM meridian.agent_run"
            " WHERE document_id = %s AND started_at <= %s ORDER BY started_at DESC LIMIT 1",
            (item["document_id"], item["created_at"]),
        ).fetchone()
    return round_of(item["id"], doc_type, items, run)


async def group_of(item: Mapping[str, Any]) -> Group:
    """The finding alone, with the texts that the agent of that time read and the items before its
    review. The product's own selection cannot make it: it needs the agent session, which these
    databases do not have."""
    thread, messages = _thread(item), _messages(item)
    store = MeridianStore(dsn_of(item["db"]))
    try:
        reads = DocumentReads(store)
        document = await reads.document(thread.document_id)
        if thread.raised_on_proposal is not None:
            proposal = await store.get_proposal(thread.raised_on_proposal)
            assert proposal is not None  # a foreign key
            text = _markdown(load_declaration(), document.title, proposal.content)
        else:
            revision = await store.get_revision(cast(UUID, thread.raised_on_revision))
            assert revision is not None  # a foreign key
            declaration = load_declaration(revision.declaration_version)
            text = _markdown(declaration, document.title, revision.content)
        parents = tuple(
            (doc.doc_type, _markdown(load_declaration(r.declaration_version), doc.title, r.content))
            for doc, r in reversed(await reads.ancestor_revisions(document, thread.created_at))
        )
    finally:
        await store.aclose()
    raised = RaisedItem(thread, messages, document.doc_type)
    return Group(
        document_id=document.id, doc_type=document.doc_type, view="raised", text=text,
        parents=parents, items=(raised,), **_round_in_database(item, document.doc_type),
    )  # fmt: skip


def block_text(markdown: str, block_id: str) -> str:
    """The text between the marker of the block and the next marker; for the heading of a section,
    the whole section."""
    marker = re.escape(f"<!-- mdid:{block_id} -->\n")
    found = re.search(marker + r"(.*?)(?=\n\n<!-- mdid:|\Z)", markdown, re.DOTALL)
    if found is None:
        raise ValueError(f"block {block_id} is not in the text")
    text = found[1].strip()
    return _section(markdown[found.start(1) :]) if text.startswith("## ") else text


def _section(markdown: str) -> str:
    """The section that `markdown` starts with, with no marker, cut at `MAX_SECTION_CHARS`."""
    own = re.split(r"\n\n(?:<!-- mdid:\S+ -->\n)?(?=## )", markdown, maxsplit=1)[0]
    text = _unmarked(own)
    if "\n" not in text:
        return f"{text}\n\n(the section is empty)"
    if len(text) <= MAX_SECTION_CHARS:
        return text
    return (
        f"{text[:MAX_SECTION_CHARS]}\n\n(cut: the section has {len(text)} characters,"
        f" and this is the first {MAX_SECTION_CHARS})"
    )


def _unmarked(markdown: str) -> str:
    return re.sub(r"<!-- mdid:\S+ -->\n", "", markdown).strip()


def _quoted(text: str) -> str:
    return "\n".join(f"> {line}".rstrip() for line in text.splitlines())


def sheet(chosen: Sequence[Chosen]) -> str:
    """The Markdown for the owner. It shows no state, no reply and no answer of an agent."""
    needs = " / ".join(NEEDS)
    documents = " / ".join(_plain(t.id) for t in load_declaration().document_types)
    parts = [SHEET_HEAD]
    for n, one in enumerate(chosen, 1):
        (item,) = one.group.items
        note = str(without_markers(item.messages[0].body))
        block = block_text(one.group.text, item.thread.block_id)
        parts.append(
            f"## {n}. {_plain(one.group.doc_type)}: {one.title}\n\n"
            f"**The finding**\n\n{_quoted(note)}\n\n"
            f"**The text that it is on**\n\n{_quoted(block)}\n\n"
            f"[The whole document and its parents]({_file(n)})\n\n"
            f"Needed: {needs}\n\nDocument: {documents}\n"
        )
    return "\n".join(parts)


def _file(n: int) -> str:
    return f"finding-{n:02}.md"


def whole_texts(n: int, one: Chosen) -> str:
    """The file of finding `n`: the document, then its parents, the nearest first. It shows only
    the texts: no earlier item, state, reply or answer."""
    parts = [f"> Finding {n}: the document with the finding, {_plain(one.group.doc_type)}",
             _unmarked(one.group.text)]  # fmt: skip
    for doc_type, text in reversed(one.group.parents):
        parts += [f"---\n\n> A parent: {_plain(doc_type)}", _unmarked(text)]
    return "\n\n".join(parts) + "\n"


def _plain(doc_type: str) -> str:
    """`low-level-tdd` as `low-level TDD`."""
    words = doc_type.replace("low-level-", "low-level ").replace("integration-", "integration ")
    return re.sub(r"\b(prd|frd|tdd)\b", lambda m: m[0].upper(), words)


def saved(chosen: list[Chosen]) -> bytes:
    return _CHOSEN.dump_json(chosen, indent=1)


def loaded(content: bytes) -> list[Chosen]:
    return _CHOSEN.validate_json(content)


async def write_choice(items: Path, judged: Path, out: Path) -> None:
    found = candidates(json.loads(items.read_text()), set(json.loads(judged.read_text())))
    pool = [item for item in found if judgeable(await group_of(item))]
    for name, some in (("not judged", found), ("a person can judge", pool)):
        print(f"{name}: {dict(Counter(i['doc_type'] for i in some))}")
    found = choose(pool)
    chosen = [Chosen(item["doc_title"], await group_of(item)) for item in found]
    text = sheet(chosen)
    out.mkdir(parents=True)  # a new folder: a second choice never overwrites the answers
    (out / "chosen.json").write_bytes(saved(chosen))
    (out / "sheet.md").write_text(text)
    for n, one in enumerate(chosen, 1):
        (out / _file(n)).write_text(whole_texts(n, one))
    print(f"{len(chosen)} findings: {out / 'sheet.md'}, {out / 'chosen.json'}")


# -- run ---------------------------------------------------------------------


def answers_in(raw: Mapping[str, Any], count: int) -> list[Answer]:
    """The joint answers of the findings 1 to `count`: `{"1": {"need": …, "document": …}, …}`.
    For `nothing` the document can be left out."""
    types = [t.id for t in load_declaration().document_types]
    found: list[Answer] = []
    for n in range(1, count + 1):
        given = raw.get(str(n)) or {}
        need, document = given.get("need"), given.get("document")
        if need not in NEEDS or (need != "nothing" and document not in types):
            raise ValueError(f"answer {n}: give `need` ({NEEDS}) and `document` ({types})")
        found.append(Answer(need, document))
    return found


def _agrees(joint: Answer, row: AppraisalRow) -> bool:
    if joint.need == row.need == "nothing":  # the document says nothing then
        return True
    return (joint.need, joint.document) == (row.need, row.document)


async def check(chosen: Sequence[Chosen], joint: Sequence[Answer], engine: AgentEngine) -> bool:
    """Judge each finding, print each difference and the total; whether the check passes."""
    nothing = cast(Any, None)  # `judge` reads no document and no store
    appraiser = Appraiser(nothing, nothing, engine, load_declaration(), RunnerSettings())
    free = asyncio.Semaphore(5)

    async def judged(one: Chosen) -> AppraisalRow:
        async with free:
            return (await appraiser.judge(one.group))[0]  # the item, then what the round gives

    rows = await asyncio.gather(*(judged(one) for one in chosen), return_exceptions=True)
    same = 0
    for n, (answer, row) in enumerate(zip(joint, rows, strict=True), 1):
        if isinstance(row, BaseException):
            print(f"{n}. no result: {row!r}")
        elif _agrees(answer, row):
            same += 1
        else:
            print(
                f"{n}. joint: {answer.need}, {answer.document}."
                f" agent: {row.need}, {row.document}. {row.reason}"
            )
    print(f"need and document: {same} of {len(chosen)}, pass at {PASS}")
    return same >= PASS


async def run(chosen_file: Path, answers_file: Path) -> bool:
    chosen = loaded(chosen_file.read_bytes())
    joint = answers_in(json.loads(answers_file.read_text()), len(chosen))
    print(f"model: {MODEL}")
    async with live_engine() as engine:
        return await check(chosen, joint, engine)


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the appraisal against joint answers.")
    commands = parser.add_subparsers(dest="command", required=True)
    choosing = commands.add_parser("choose", help="choose 25 findings and write the sheet")
    running = commands.add_parser("run", help="judge them and compare with the joint answers")
    for name in ("--items", "--judged", "--out"):
        choosing.add_argument(name, type=Path, required=True)
    for name in ("--chosen", "--answers"):
        running.add_argument(name, type=Path, required=True)
    given = parser.parse_args()
    if given.command == "choose":
        asyncio.run(write_choice(given.items, given.judged, given.out))
        return 0
    return 0 if asyncio.run(run(given.chosen, given.answers)) else 1


if __name__ == "__main__":
    sys.exit(main())
