"""The check of the research-skip run's output (docs/components/research.md §4.5): exactly one
verdict, `research` or `skip`, with a reason, for each subject to judge."""

from meridian.application.assistants.research_check import check_verdicts

SUBJECTS = ("libraries", "architecture", "pitfalls")


def _verdict(subject: str, verdict: str = "research", reason: str = "The brief asks.") -> dict:
    return {"subject": subject, "verdict": verdict, "reason": reason}


def test_one_verdict_for_each_subject_passes() -> None:
    output = {"verdicts": [_verdict("libraries"), _verdict("architecture", "skip"),
                           _verdict("pitfalls")]}  # fmt: skip
    assert check_verdicts(output, SUBJECTS) == []


def test_each_problem_of_the_verdicts_is_named() -> None:
    output = {
        "verdicts": [
            _verdict("libraries", "maybe"),
            _verdict("weather"),
            _verdict("libraries"),
            _verdict("architecture", reason="  "),
        ]
    }
    assert check_verdicts(output, SUBJECTS) == [
        "verdict 1: the verdict is `maybe`; give `research` or `skip`",
        (
            "verdict 2: `weather` is not a subject to judge; the subjects are libraries,"
            " architecture, pitfalls"
        ),
        "verdict 3: a second verdict for `libraries`; give one verdict for each subject",
        "verdict 4: the reason is empty; give one sentence",
        "subject `pitfalls` has no verdict; give one",
    ]


def test_no_verdicts_names_each_subject() -> None:
    assert check_verdicts({}, ("features",)) == ["subject `features` has no verdict; give one"]
