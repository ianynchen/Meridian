"""The final check of a new prompt (MERIDIAN-259): which text wins the runs of both."""

from collections.abc import Sequence

from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.final_check import Runs, permutation_p, verdict
from meridian.application.improvement.score import Fault, ReviewScore

CHECK = ReviewCase("check", (), {}, "check")
LEARN = ReviewCase("learn", (), {"d1": "one", "d2": "two", "d3": "three"}, "learn")


def runs(
    bad: Sequence[int],
    *,
    useful: int = 10,
    value: float = 0.5,
    found: Sequence[int] = (0,) * 10,
    refused: int = 0,
) -> list[ReviewScore]:
    """One score for each number in `bad`; the last `refused` of them are refused answers."""
    scores = [
        ReviewScore(value, useful + b, useful, b, 0, 0, frozenset(map(str, range(n))), (), None)
        for b, n in zip(bad, found, strict=True)
    ]
    for at in range(len(scores) - refused, len(scores)):
        fault = Fault("checks", "refused", "")
        scores[at] = ReviewScore(0.0, 0, 0, 0, 0, 0, frozenset(), (fault,), None)
    return scores


def test_half_the_bad_findings_is_clearly_better() -> None:
    result = verdict({"check": runs([4] * 10)}, {"check": runs([2] * 10)}, [CHECK])

    assert (result.outcome, result.reasons, result.fewer_bad) == ("clearly-better", (), 0.5)
    assert result.p_value < 0.001


def test_a_quarter_fewer_is_a_smaller_gain() -> None:
    result = verdict({"check": runs([4] * 10)}, {"check": runs([3] * 10)}, [CHECK])

    assert (result.outcome, result.fewer_bad) == ("smaller-gain", 0.25)
    assert result.reasons == (
        "It had 25% fewer bad findings; clearly better needs one third fewer.",
    )


def test_exactly_one_third_fewer_is_clearly_better() -> None:
    result = verdict({"check": runs([3] * 10)}, {"check": runs([2] * 10)}, [CHECK])

    assert result.outcome == "clearly-better"


def test_exactly_a_quarter_more_findings_passes() -> None:
    old = {"check": runs([4] * 10, useful=4)}
    new = {"check": runs([2] * 10, useful=8)}

    assert verdict(old, new, [CHECK]).outcome == "clearly-better"


def test_equal_runs_show_no_gain() -> None:
    same = {"check": runs([2, 3, 4, 5, 6] * 2)}

    result = verdict(same, same, [CHECK])

    assert result.outcome == "no-gain-shown"
    assert result.p_value > 0.05
    assert result.reasons[0] == (
        "It had 4.0 bad findings in one run over the check documents, the current text 4.0."
    )
    assert result.reasons[1].endswith(f"(p = {result.p_value:.3f}, the limit is 0.050).")


def test_a_lost_defect_refuses() -> None:
    old = {"check": runs([4] * 10), "learn": runs([1] * 10, found=[3] * 10)}
    new = {"check": runs([2] * 10), "learn": runs([1] * 10, found=[2] * 10)}

    result = verdict(old, new, [CHECK, LEARN])

    assert result.outcome == "no-gain-shown"
    assert result.reasons == ("It found 2.0 of the 3 known defects, the current text 3.0.",)


def test_a_loss_of_exactly_one_defect_over_several_documents_refuses() -> None:
    cases = [ReviewCase(name, (), {"0": "d"}, "learn") for name in ("a", "b", "c")]
    old = {name: runs([0] * 10, found=[1] * 10) for name in ("a", "b", "c")}
    # 0.1, 0.2 and 0.7 of a defect fewer: as floating point numbers the sum is under 1.0
    new = {
        name: runs([0] * 10, found=[0] * lost + [1] * (10 - lost))
        for name, lost in (("a", 1), ("b", 2), ("c", 7))
    }

    result = verdict(
        old | {"check": runs([4] * 10)}, new | {"check": runs([2] * 10)}, [CHECK, *cases]
    )

    assert result.outcome == "no-gain-shown"


def test_half_a_defect_fewer_on_average_passes() -> None:
    old = {"check": runs([4] * 10), "learn": runs([1] * 10, found=[3] * 10)}
    new = {"check": runs([2] * 10), "learn": runs([1] * 10, found=[2, 3] * 5)}

    assert verdict(old, new, [CHECK, LEARN]).outcome == "clearly-better"


def test_a_text_that_says_less_is_refused() -> None:
    old = {"check": runs([4] * 10)}
    new = {"check": runs([2] * 10, useful=1, value=0.4)}

    result = verdict(old, new, [CHECK])

    assert result.outcome == "no-gain-shown"
    assert result.reasons == (
        "Its score on the check documents was 0.400, that of the current text 0.500.",
    )


def test_a_text_that_splits_findings_is_refused() -> None:
    result = verdict({"check": runs([4] * 10)}, {"check": runs([2] * 10, useful=17)}, [CHECK])

    assert result.outcome == "no-gain-shown"
    assert result.reasons == (
        (
            "It made 19.0 findings in one run over the check documents, the current text 14.0: "
            "more than 25% more."
        ),
    )


def test_refused_answers_do_not_count_as_fewer_bad_findings() -> None:
    old = {"check": runs([4] * 10, value=0.0)}
    new = {"check": runs([4] * 10, value=0.0, refused=5)}

    result = verdict(old, new, [CHECK])

    assert result.outcome == "no-gain-shown"
    assert result.reasons == (
        "On the check documents the answer failed the checks 5 times, before 0.",
    )


def test_a_gain_on_a_learning_document_does_not_count() -> None:
    old = {"check": runs([4] * 10), "learn": runs([8] * 10, found=[3] * 10)}
    new = {"check": runs([4] * 10), "learn": runs([0] * 10, found=[3] * 10)}

    result = verdict(old, new, [CHECK, LEARN])

    assert (result.outcome, result.fewer_bad) == ("no-gain-shown", 0.0)


def test_no_bad_finding_before_shows_no_gain() -> None:
    same = {"check": runs([0] * 10, useful=0)}

    result = verdict(same, same, [CHECK])

    assert (result.outcome, result.fewer_bad, result.p_value) == ("no-gain-shown", 0.0, 1.0)


def test_one_document_with_many_findings_does_not_decide_alone() -> None:
    # mixed over both documents, the difference between them would hide the gain on the second
    old: Runs = {"many": runs([30] * 10), "few": runs([2] * 10)}
    new: Runs = {"many": runs([30] * 10), "few": runs([1] * 10)}

    assert permutation_p(old, new) < 0.001
    assert permutation_p(old, old) == 1.0


def test_the_same_seed_gives_the_same_p() -> None:
    old = {"check": runs([2, 5, 3, 6, 4] * 2)}
    new = {"check": runs([1, 4, 3, 5, 2] * 2)}

    assert permutation_p(old, new, seed=7) == permutation_p(old, new, seed=7)
