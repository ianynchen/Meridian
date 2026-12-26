"""The final check of a new prompt (MERIDIAN-259): the current text and the new one each reviewed
the same documents several times, and five rules say whether the new one is offered."""

import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

from meridian.application.improvement.cases import ReviewCase
from meridian.application.improvement.score import ReviewScore

Runs = Mapping[str, Sequence[ReviewScore]]  # by the name of the case

_P_LIMIT = 0.05
_ROUNDING = 1e-9  # for sums of floating point numbers that are equal


@dataclass(frozen=True)
class Verdict:
    """`reasons`: why it is not clearly better. `fewer_bad`: the share of the bad
    findings that the new text does not have, 0.0 when the current one had none."""

    outcome: Literal["clearly-better", "smaller-gain", "no-gain-shown"]
    reasons: tuple[str, ...]
    fewer_bad: float
    p_value: float


def verdict(old: Runs, new: Runs, cases: Sequence[ReviewCase]) -> Verdict:
    """Known defects are counted on all cases, all else only on the cases to check."""
    check = [case.name for case in cases if case.use == "check"]
    known = [case for case in cases if case.defects]
    with_defects = [case.name for case in known]
    reasons: list[str] = []

    old_bad, new_bad = (_per_run(runs, check, lambda s: s.bad) for runs in (old, new))
    if new_bad >= old_bad:
        reasons.append(
            f"It had {float(new_bad):.1f} bad findings in one run over the check documents, "
            f"the current text {float(old_bad):.1f}."
        )
    old_found, new_found = (
        _per_run(runs, with_defects, lambda s: len(s.defects_found)) for runs in (old, new)
    )
    if old_found - new_found >= 1:
        total = sum(len(case.defects) for case in known)
        reasons.append(
            f"It found {float(new_found):.1f} of the {total} known defects, "
            f"the current text {float(old_found):.1f}."
        )
    old_score, new_score = (
        sum(sum(s.value for s in runs[name]) / len(runs[name]) for name in check)
        / max(len(check), 1)
        for runs in (old, new)
    )
    if new_score < old_score - _ROUNDING:
        reasons.append(
            f"Its score on the check documents was {new_score:.3f}, "
            f"that of the current text {old_score:.3f}."
        )
    old_items, new_items = (_per_run(runs, check, lambda s: s.items) for runs in (old, new))
    if new_items > old_items * Fraction(5, 4):
        reasons.append(
            f"It made {float(new_items):.1f} findings in one run over the check documents, "
            f"the current text {float(old_items):.1f}: more than 25% more."
        )
    p_value = permutation_p(
        {name: old[name] for name in check}, {name: new[name] for name in check}
    )
    if p_value > _P_LIMIT:
        reasons.append(
            "The difference in bad findings is not larger than between two runs of the same "
            f"text (p = {p_value:.3f}, the limit is {_P_LIMIT:.3f})."
        )
    # a refused answer has no finding, so it must not pass as a review with no bad one
    old_refused, new_refused = (_refused(runs, check) for runs in (old, new))
    if new_refused > old_refused:
        reasons.append(
            f"On the check documents the answer failed the checks {new_refused} times, "
            f"before {old_refused}."
        )

    fewer_bad = (old_bad - new_bad) / old_bad if old_bad else Fraction(0)
    if reasons:
        outcome: Literal["clearly-better", "smaller-gain", "no-gain-shown"] = "no-gain-shown"
    elif fewer_bad >= Fraction(1, 3):
        outcome = "clearly-better"
    else:
        outcome = "smaller-gain"
        reasons.append(
            f"It had {float(fewer_bad):.0%} fewer bad findings; "
            "clearly better needs one third fewer."
        )
    return Verdict(outcome, tuple(reasons), float(fewer_bad), p_value)


def permutation_p(old: Runs, new: Runs, draws: int = 10_000, seed: int = 0) -> float:
    """The one-sided p of "`new` has fewer bad findings than `old`": the bad findings of both are
    mixed inside each case, so the difference between documents is no noise."""
    pools = [([s.bad for s in old[n]], [s.bad for s in new[n]]) for n in sorted(old)]
    observed = sum(sum(a) / len(a) - sum(b) / len(b) for a, b in pools)
    mixed = [(a + b, len(a), len(b), sum(a + b)) for a, b in pools]
    rng = random.Random(seed)
    at_least = 0
    for _ in range(draws):
        difference = 0.0
        for pool, old_runs, new_runs, total in mixed:
            rng.shuffle(pool)
            first = sum(pool[:old_runs])
            difference += first / old_runs - (total - first) / new_runs
        at_least += difference >= observed - _ROUNDING
    return (1 + at_least) / (1 + draws)


def _per_run(runs: Runs, names: Sequence[str], count: Callable[[ReviewScore], int]) -> Fraction:
    """The sum over the cases of the average of their runs, so each document counts once."""
    return sum(
        (Fraction(sum(map(count, runs[name])), len(runs[name])) for name in names), Fraction(0)
    )


def _refused(runs: Runs, names: Sequence[str]) -> int:
    return sum(any(f.fault == "refused" for f in s.faults) for name in names for s in runs[name])
