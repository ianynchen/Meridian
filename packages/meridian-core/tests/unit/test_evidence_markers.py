"""The `verified` review's code check of the markers (design-evidence §1.4): the cites the
code cannot check, and the exact link of an answer to its item."""

from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from meridian.application.assistants.review import _names, _to_read
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring import ChecksFailed
from meridian.application.docmodel import load_declaration
from meridian.application.ports import RunRow
from meridian.domain.authoring import StoredContent

GIT = "github.com/acme/shop@4f2a91c:orders/api.py"
BINNACLE = "binnacle:shop:DEC-0007"


@pytest.mark.parametrize(
    ("note", "cite", "found"),
    [
        (f"Changed: {GIT}#L10-L14 says POST.", GIT, False),
        (f"Changed: {GIT}#L12.", f"{GIT}#L1", False),
        (f"Changed: {GIT}#L1.", f"{GIT}#L1", True),
        (f"See ({GIT}) and more", GIT, True),
        (f"x{GIT}", GIT, False),
        (GIT, GIT, True),
    ],
)
def test_an_answer_names_a_whole_cite(note: str, cite: str, found: bool) -> None:
    assert _names(note, cite) is found


def content() -> StoredContent:
    meta = {"block_id": "b1", "authored_by": "agent:x"}
    return StoredContent(
        document_type="tdd",
        prefix="ACME",
        document_header="h",
        section_headers={"current-architecture": "h1"},
        narrative={},
        structured={"current-architecture": ({**meta, "evidence": [GIT, BINNACLE]},)},
    )


async def test_with_no_sources_and_no_binnacle_each_cite_is_a_blocking_finding() -> None:
    runner = DraftRunner(MagicMock(), load_declaration(), None)._review_runs  # type: ignore[arg-type]
    markers = await runner._markers(content(), None, {}, {})
    assert [(m.cite.raw, m.result) for m in markers] == [(GIT, None), (BINNACLE, None)]
    assert "did not read" in str(markers[0].note)
    assert "Binnacle is not connected" in str(markers[1].note)
    run = RunRow(
        uuid4(), uuid4(), "review", uuid4(), "running", None, 0, None, datetime.now(UTC), None
    )
    output: dict[str, Any] = {"new_items": [], "replies": [], "answered": [], "judgements": []}
    out, rows = runner._evidence_output(run, output, markers)
    assert [(i["rating"], i["class"], i["item"]) for i in out["new_items"]] == [  # type: ignore[union-attr]
        ("blocking", "missing", "#1"),
        ("blocking", "missing", "#1"),
    ]
    threads = [uuid4(), uuid4()]
    assert [(r.result, r.thread_id) for r in rows(threads)] == list(
        zip(["finding", "finding"], threads, strict=True)
    )


async def test_a_finding_answer_must_name_the_whole_cite() -> None:
    runner = DraftRunner(MagicMock(), load_declaration(), None)._review_runs  # type: ignore[arg-type]
    [marker] = [m for m in await runner._markers(content(), None, {}, {}) if m.cite.raw == GIT]
    changed = marker.__class__(
        marker.cite, marker.section, marker.item, marker.block_hash, commit="c" * 40
    )
    run = RunRow(
        uuid4(), uuid4(), "review", uuid4(), "running", None, 0, None, datetime.now(UTC), None
    )
    item = {"kind": "finding", "rating": "blocking", "class": "conflict",
            "section": "current-architecture", "item": None, "note": f"See {GIT}#L10-L14."}  # fmt: skip
    output = {
        "new_items": [item],
        "replies": [],
        "answered": [],
        "judgements": [],
        "evidence_checks": [{"evidence": GIT, "result": "finding"}],
    }
    with pytest.raises(ChecksFailed) as failed:
        runner._evidence_output(run, output, [changed])
    assert "no new item cites it" in failed.value.findings[0].message


class FakeSweep:
    async def record_text(self, record_id: str) -> str | None:
        return (
            f"{record_id}: Use Postgres\nContext: one store"
            if record_id == "shop:DEC-0007"
            else None
        )


async def test_a_binnacle_cite_is_read_with_its_record_text_until_verified() -> None:
    runner = DraftRunner(MagicMock(), load_declaration(), None, sweep=FakeSweep())._review_runs  # type: ignore[arg-type]
    markers = [
        m for m in await runner._markers(content(), None, {}, {}) if m.cite.kind == "binnacle"
    ]
    assert [(m.result, m.note) for m in markers] == [(None, None)]
    assert _to_read(markers) == (
        f"- {BINNACLE}, the record as Binnacle holds it:\n"
        "  shop:DEC-0007: Use Postgres\n  Context: one store"
    )
    run = RunRow(
        uuid4(), uuid4(), "review", uuid4(), "running", None, 0, None, datetime.now(UTC), None
    )
    output: dict[str, Any] = {"new_items": [], "replies": [], "answered": [], "judgements": [],
                              "evidence_checks": [{"evidence": BINNACLE, "result": "verified"}]}  # fmt: skip
    _, rows = runner._evidence_output(run, output, markers)
    assert [(r.result, r.record_id) for r in rows([])] == [("verified", "shop:DEC-0007")]

    again = await runner._markers(content(), None, {(BINNACLE, markers[0].block_hash): None}, {})
    [binnacle] = [m for m in again if m.cite.kind == "binnacle"]
    assert binnacle.result == "current" and _to_read([binnacle]) == ""


async def test_an_old_form_cite_is_one_blocking_code_finding_and_not_raised_twice() -> None:
    old = "meridian@abc1234:docs/x.md"
    text = f"The store is local [evidence: {old}]."
    block = type("B", (), {"block_id": "b1", "markdown": text})()
    stored = content().model_copy(
        update={"structured": {}, "narrative": {"current-architecture": (block,)}}
    )
    runner = DraftRunner(MagicMock(), load_declaration(), None)._review_runs  # type: ignore[arg-type]
    [marker] = await runner._markers(stored, None, {}, {})
    assert marker.cite.raw == old and marker.result is None
    assert str(marker.note).startswith("evidence-form:") and old in str(marker.note)
    run = RunRow(
        uuid4(), uuid4(), "review", uuid4(), "running", None, 0, None, datetime.now(UTC), None
    )
    output: dict[str, Any] = {"new_items": [], "replies": [], "answered": [], "judgements": []}
    out, rows = runner._evidence_output(run, output, [marker])
    assert [(i["rating"], i["class"]) for i in out["new_items"]] == [("blocking", "missing")]  # type: ignore[union-attr]
    thread = uuid4()
    assert [(r.result, r.thread_id) for r in rows([thread])] == [("finding", thread)]

    # while the item is open, the next review links it and raises nothing
    key = (old, marker.block_hash)
    [again] = await runner._markers(stored, None, {}, {key: thread})
    assert (again.result, again.thread, again.note) == ("finding", thread, None)
    out, _ = runner._evidence_output(run, output, [again])
    assert out["new_items"] == []
