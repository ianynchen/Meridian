"""The `verified` review's code check of the markers (design-evidence §1.4): the cites the
code cannot check, and the exact link of an answer to its item."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from meridian.application.assistants.runner import DraftRunner, _names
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
    runner = DraftRunner(None, load_declaration(), None)  # type: ignore[arg-type]
    markers = await runner._markers(content(), None, set())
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
    runner = DraftRunner(None, load_declaration(), None)  # type: ignore[arg-type]
    [marker] = [m for m in await runner._markers(content(), None, set()) if m.cite.raw == GIT]
    changed = marker.__class__(marker.cite, marker.section, marker.item, "c" * 40)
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
