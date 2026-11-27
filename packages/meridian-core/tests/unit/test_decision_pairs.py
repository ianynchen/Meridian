"""The decisions decided together (design-review-loop §3, the decision check): block hashes by
block id, and the pairs of decided Design Decisions whose block changed in one revision."""

from docmodel_fixtures import _stored

from meridian.application.assistants.groups import decided_together
from meridian.application.docmodel import load_declaration
from meridian.domain.authoring import block_hashes

RULES = load_declaration().normalization


def dd(n: int, state: str = "decided", choice: str = "SQS"):  # type: ignore[no-untyped-def]
    return {"id": f"DD-PRI-0{n}", "question": f"q{n}", "state": state, "alternatives": "a",
            "choice": choice, "rationale": "r"}  # fmt: skip


def tdd(*decisions, risk: str = "slow"):  # type: ignore[no-untyped-def]
    return _stored(
        "tdd",
        "PRI",
        {
            "design-decisions": list(decisions),
            "risks": [{"name": "risk", "risk": risk, "mitigation": "m"}],
        },
        {"rollout": [("blk-rollout", "Ship it.")]},
    )


def history(*contents):  # type: ignore[no-untyped-def]
    return [(seq, block_hashes(c, RULES)) for seq, c in enumerate(contents, 1)]


def test_block_hashes_cover_narrative_blocks_and_items_with_no_id():
    hashes = block_hashes(tdd(dd(1)), RULES)
    assert set(hashes) == {"blk-DD-PRI-01", "blk-risk", "blk-rollout"}
    assert block_hashes(tdd(dd(1), risk="fast"), RULES)["blk-risk"] != hashes["blk-risk"]
    assert block_hashes(tdd(dd(1), risk="fast"), RULES)["blk-DD-PRI-01"] == hashes["blk-DD-PRI-01"]


def test_two_dds_changed_in_one_revision_are_a_pair():
    revisions = history(tdd(dd(1)), tdd(dd(1), dd(2), dd(3)), tdd(dd(1), dd(2), dd(3), risk="x"))
    latest = tdd(dd(1), dd(2), dd(3), risk="x")
    assert decided_together(revisions, latest) == [("DD-PRI-02", "DD-PRI-03")]


def test_a_dd_changed_alone_is_in_no_pair():
    revisions = history(tdd(dd(1)), tdd(dd(1), dd(2)), tdd(dd(1, choice="SNS"), dd(2)))
    assert decided_together(revisions, tdd(dd(1, choice="SNS"), dd(2))) == []


def test_a_pending_dd_is_not_in_a_pair():
    latest = tdd(dd(1), dd(2, state="pending"), dd(3))
    assert decided_together(history(latest), latest) == [("DD-PRI-01", "DD-PRI-03")]


def test_a_dd_edited_after_its_pair_revision_still_pairs_from_that_revision():
    first, last = tdd(dd(1), dd(2)), tdd(dd(1), dd(2, choice="SNS"))
    assert decided_together(history(first, last), last) == [("DD-PRI-01", "DD-PRI-02")]
