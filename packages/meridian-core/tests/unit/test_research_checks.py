"""The checks on the claims of a research session (docs/components/research.md §4.5):
each claim has a cite that code can check, and each subject has an answer."""

from meridian.application.assistants.research import check_claims, join

PAGE = "https://docs.example.com/queue"
PAGES = {PAGE: "The method push_all is deprecated since 4.0. Use push_many."}


def _cited(**over: object) -> dict[str, object]:
    claim: dict[str, object] = {
        "subject": "libraries",
        "claim": "push_all is deprecated since version 4.0.",
        "status": "cited",
        "url": PAGE,
        "quote": "push_all is deprecated since 4.0",
        "use": "Use push_many.",
    }
    return claim | over


def _verified(**over: object) -> dict[str, object]:
    claim: dict[str, object] = {
        "subject": "existing",
        "claim": "The client retries two times.",
        "status": "verified",
        "evidence": ["github.com/example/shop@4c1e9aa:client.py#L1-L9"],
        "use": "Add no retry.",
    }
    return claim | over


def _check(claims: list[dict[str, object]], subjects: tuple[str, ...] = ()) -> list[str]:
    return check_claims(claims, subjects or tuple(str(c["subject"]) for c in claims), PAGES)


def test_a_cited_claim_from_a_page_the_run_opened_passes() -> None:
    assert _check([_cited(), _verified()]) == []


def test_a_cited_claim_from_a_page_the_run_did_not_open_is_refused() -> None:
    (problem,) = _check([_cited(url="https://blog.example.org/post")])
    assert "claim 1" in problem and "did not open https://blog.example.org/post" in problem


def test_a_quote_that_the_page_does_not_hold_is_refused() -> None:
    (problem,) = _check([_cited(quote="push_all was removed in 5.0")])
    assert "claim 1" in problem and "does not hold the quote" in problem


def test_a_quote_matches_when_only_the_white_space_and_the_case_differ() -> None:
    assert _check([_cited(quote="  Push_all is deprecated\n since 4.0 ")]) == []


def test_a_cited_claim_needs_its_url_and_its_quote() -> None:
    (problem,) = _check([_cited(quote="")])
    assert "claim 1" in problem and "url and a quote" in problem


def test_a_claim_with_no_cite_is_refused() -> None:
    """Owner ruling 8: each research item has a cite; a fact with no source is a question."""
    (problem,) = _check([_verified(evidence=[])])
    assert "claim 1" in problem and "no evidence cite" in problem


def test_a_run_cannot_write_the_statuses_that_only_meridian_sets() -> None:
    for status in ("owner", "skipped", "assumed"):
        (problem,) = _check([_verified(status=status)])
        assert f"status '{status}'" in problem


def test_each_subject_needs_a_claim_or_a_nothing_found() -> None:
    (problem,) = _check([_cited()], subjects=("libraries", "pitfalls"))
    assert "subject 'pitfalls' has no claim" in problem and "nothing-found" in problem


def test_nothing_found_states_no_source_and_answers_its_subject() -> None:
    nothing = {
        "subject": "pitfalls",
        "claim": "Searched the issue tracker.",
        "status": "nothing-found",
    }
    assert _check([_cited(), nothing], subjects=("libraries", "pitfalls")) == []
    (problem,) = _check([nothing | {"url": PAGE, "quote": "x"}])
    assert "claim 1" in problem and "states no fact" in problem


def test_a_subject_has_one_nothing_found_at_most_and_not_next_to_a_fact() -> None:
    nothing = {"subject": "libraries", "claim": "Searched.", "status": "nothing-found"}
    (problem,) = _check([_cited(), nothing])
    assert "subject 'libraries'" in problem and "nothing-found" in problem


def test_a_claim_of_a_subject_that_was_not_asked_is_refused() -> None:
    (problem,) = _check([_cited(), _verified()], subjects=("libraries",))
    assert "claim 2" in problem and "subject 'existing'" in problem


def test_the_cite_of_a_page_can_name_an_anchor_or_end_with_a_slash() -> None:
    """A model cites `…/queue#push-all`; the run opened `…/queue`."""
    assert _check([_cited(url=PAGE + "#push-all")]) == []
    assert _check([_cited(url=PAGE + "/")]) == []


def test_a_quote_matches_across_typographic_quotes() -> None:
    pages = {PAGE: "Use “push_many”, it’s the new method."}
    claim = _cited(quote='Use "push_many", it\'s the new method')
    assert check_claims([claim], ("libraries",), pages) == []


def test_a_quote_with_an_ellipsis_is_refused_with_the_reason() -> None:
    (problem,) = _check([_cited(quote="push_all is ... since 4.0")])
    assert "no ellipsis" in problem


def test_a_claim_has_the_cite_of_its_status_only() -> None:
    (problem,) = _check([_verified(url=PAGE, quote="push_all is deprecated since 4.0")])
    assert "claim 1" in problem and "verified" in problem and "url" in problem
    (problem,) = _check([_cited(evidence=["github.com/example/shop@4c1e9aa:a.py"])])
    assert "claim 1" in problem and "cited" in problem and "evidence" in problem


def test_an_empty_evidence_cite_is_no_cite() -> None:
    for empty in ([""], ["  "], ""):
        (problem,) = _check([_verified(evidence=empty)])
        assert "no evidence cite" in problem


def test_two_nothing_found_claims_of_one_subject_are_refused() -> None:
    nothing = {"subject": "pitfalls", "claim": "Searched.", "status": "nothing-found"}
    (problem,) = _check([nothing, dict(nothing)])
    assert "subject 'pitfalls'" in problem and "one nothing-found" in problem


def test_an_output_entry_that_is_not_a_claim_is_a_problem_not_a_crash() -> None:
    (problem, _) = check_claims(["push_all is deprecated"], ("libraries",), PAGES)  # type: ignore[list-item]
    assert "claim 1" in problem and "not a claim" in problem


def test_a_quote_of_page_text_that_has_three_dots_passes() -> None:
    """The page says `Call f(...) to start`; an exact quote of it is not a cut quote."""
    pages = {PAGE: "Call f(...) to start the queue."}
    assert check_claims([_cited(quote="Call f(...) to start")], ("libraries",), pages) == []


def test_the_join_puts_the_claims_in_subject_order_and_drops_an_exact_duplicate() -> None:
    same = {k: v for k, v in _cited().items() if k != "subject"}
    found = join(
        {
            "pitfalls": [{**same, "inference": "Old code breaks."}, same, same],
            "libraries": [same],
        },
        ["libraries", "pitfalls"],
    )
    # a copy inside one subject is dropped; each subject keeps its own claims
    assert [(c["subject"], c.get("inference")) for c in found] == [
        ("libraries", None),
        ("pitfalls", "Old code breaks."),
        ("pitfalls", None),
    ]


def test_the_join_keeps_the_one_claim_of_each_failed_subject() -> None:
    # two sessions that stopped at the time cap write the same text: each subject keeps it
    failed = {"claim": "The research of this subject failed: time cap", "status": "nothing-found"}
    found = join({"libraries": [failed], "pitfalls": [failed]}, ["libraries", "pitfalls"])
    assert [c["subject"] for c in found] == ["libraries", "pitfalls"]


def test_an_evidence_marker_in_a_claim_is_refused() -> None:
    # a marker is a cite that code attached; a session never writes one
    marked = _verified(use="Add no retry [evidence: github.com/example/shop@4c1e9aa:a.py].")
    inside = _verified(
        evidence=["x@dead:fake.py [evidence: github.com/example/shop@4c1e9aa:client.py]"]
    )
    refused = (
        "holds an [evidence: ...] marker; give each cite in `evidence`, one bare cite for each"
        " entry"
    )
    assert _check([marked, inside]) == [f"claim 1: {refused}", f"claim 2: {refused}"]


def test_the_join_leaves_out_an_empty_field_and_a_subject_that_was_not_asked() -> None:
    found = join({"libraries": [_verified(url="", quote=None, evidence=["a", " "])]}, ["libraries"])
    assert found == [
        {"subject": "libraries", "claim": "The client retries two times.", "status": "verified",
         "evidence": ["a"], "use": "Add no retry."}
    ]  # fmt: skip
    assert join({"other": [_cited()]}, ["libraries"]) == []


def test_a_decision_is_judged_by_the_claims_that_its_field_points_to() -> None:
    # a low-level TDD decision rests on its TDD's claim (`to: tdd.research`); the PRD holds a
    # claim with the same id that must not decide it
    from meridian.application.authoring.service import _rests_on_no_fact
    from meridian.application.docmodel import load_declaration
    from meridian.domain.authoring import StoredContent

    def content(doc_type: str, **structured: list[dict[str, object]]) -> StoredContent:
        return StoredContent(
            document_type=doc_type, prefix="ACME", document_header="h", section_headers={},
            narrative={}, structured=structured,
        )  # fmt: skip

    def claim(status: str) -> dict[str, object]:
        return {"id": "RS-ACME-01", "subject": "pitfalls", "claim": "c", "status": status,
                "block_id": "b", "authored_by": "x"}  # fmt: skip

    decision = {"id": "DD-ACME3-01", "question": "q", "state": "decided", "alternatives": "a",
                "research": ["RS-ACME-01"], "block_id": "d", "authored_by": "x"}  # fmt: skip
    low = content("low-level-tdd", **{"design-decisions": [decision]})
    decl = load_declaration()
    fact = {"tdd": content("tdd", research=[claim("cited")]),
            "prd": content("prd", research=[claim("skipped")])}  # fmt: skip
    assert _rests_on_no_fact(decl, low, fact) == []
    no_fact = {"tdd": content("tdd", research=[claim("nothing-found")])}
    [reason] = _rests_on_no_fact(decl, low, no_fact)
    assert reason.endswith("DD-ACME3-01 rests on RS-ACME-01, which states no fact (nothing-found)")
