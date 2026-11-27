"""Block hashes by block id (design-review-loop §3): which blocks changed in a revision."""

from docmodel_fixtures import _stored

from meridian.application.docmodel import load_declaration
from meridian.domain.authoring import block_hashes

RULES = load_declaration().normalization


def tdd(risk: str = "slow"):  # type: ignore[no-untyped-def]
    dd = {"id": "DD-PRI-01", "question": "q1", "state": "decided", "alternatives": "a",
          "choice": "SQS", "rationale": "r"}  # fmt: skip
    return _stored(
        "tdd",
        "PRI",
        {
            "design-decisions": [dd],
            "risks": [{"name": "risk", "risk": risk, "mitigation": "m"}],
        },
        {"rollout": [("blk-rollout", "Ship it.")]},
    )


def test_block_hashes_cover_narrative_blocks_and_items_with_no_id():
    hashes = block_hashes(tdd(), RULES)
    assert set(hashes) == {"blk-DD-PRI-01", "blk-risk", "blk-rollout"}
    assert block_hashes(tdd("fast"), RULES)["blk-risk"] != hashes["blk-risk"]
    assert block_hashes(tdd("fast"), RULES)["blk-DD-PRI-01"] == hashes["blk-DD-PRI-01"]
