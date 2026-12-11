"""The check of a coding agent's report, and the cleaning of the texts that the page shows."""

import pytest

from meridian.application.development.report import SCHEMA, clean, in_clone, report_problems
from meridian.application.development.workspace import CloneState

BRANCH = "meridian/wo-1"
CLONE = ("/work/runs/r1/repo", "/private/work/runs/r1/repo")
GOOD = CloneState(BRANCH, "c2", (("c1", "add test"), ("c2", "build it")), ())
DONE: dict[str, object] = {
    "status": "done",
    "summary": "Built.",
    "calls": [],
    "tests": [{"scenario": "IS-1", "path": "tests/test_a.py", "name": "test_a"}],
    "gap": None,
}
GAP: dict[str, object] = {
    **DONE,
    "status": "design_gap",
    "tests": [],
    "gap": {"missing": "The timeout.", "touches": "The call to Billing.", "question": "How long?"},
}


def problems(
    report: dict[str, object],
    state: CloneState = GOOD,
    proof: tuple[str, ...] = ("IS-1",),
    found: frozenset[str] = frozenset({"tests/test_a.py"}),
) -> list[str]:
    return report_problems(report, state, BRANCH, proof, found, CLONE)


def test_a_good_report_has_no_problem() -> None:
    assert problems(DONE) == []
    assert problems(GAP) == []
    assert problems({**DONE, "tests": []}, proof=()) == []  # `no_proof`: no test is needed


def test_each_problem_of_a_done_report() -> None:
    other = CloneState("main", "c2", GOOD.commits, ())
    assert problems(DONE, other) == [
        f"The clone is on the branch main. Go back to the branch {BRANCH} with your commits."
    ]
    none = CloneState(BRANCH, "c0", (), ())
    assert problems(DONE, none) == ["The branch has no commit since the base. Commit your work."]
    dirty = CloneState(BRANCH, "c2", GOOD.commits, ("a.py", "b.py", "c.py", "d.py"))
    assert problems(DONE, dirty) == [
        "These files are not committed: a.py, b.py, c.py and 1 more. Commit the finished work"
        + " or undo it."
    ]
    assert problems(DONE, proof=("IS-1", "IS-2")) == ["`tests` has no entry for the scenario IS-2."]
    assert problems(DONE, found=frozenset()) == [
        "The test file tests/test_a.py of the scenario IS-1 is not in the last commit."
    ]


def test_a_test_path_is_relative_to_the_root_of_the_clone() -> None:
    assert in_clone("tests/a.py", CLONE) == "tests/a.py"
    assert in_clone("./tests/a.py", CLONE) == "tests/a.py"
    assert in_clone("/work/runs/r1/repo/tests/a.py", CLONE) == "tests/a.py"
    assert in_clone("/private/work/runs/r1/repo/./tests/a.py", CLONE) == "tests/a.py"
    for outside in ("/work/runs/r1/repo2/a.py", "/etc/a.py", "~/a.py", "../a.py", "a/../../b"):
        assert in_clone(outside, CLONE) is None, outside


def test_a_test_path_outside_the_clone_is_its_own_problem() -> None:
    report = {**DONE, "tests": [{"scenario": "IS-1", "path": "/etc/a.py", "name": "test_a"}]}
    assert problems(report, found=frozenset()) == [
        (
            "The test file /etc/a.py of the scenario IS-1 is outside the clone. Give its path"
            " relative to the root of the clone."
        )
    ]
    test = SCHEMA["properties"]["tests"]["items"]["properties"]["path"]  # type: ignore[index]
    assert "relative to the root of the clone" in test["description"]


def test_a_design_gap_needs_its_three_fields_and_a_clean_clone() -> None:
    no_question = {**GAP, "gap": {"missing": "x", "touches": "y", "question": " "}}
    assert problems(no_question) == [
        "A design gap needs `gap` with `missing`, `touches` and `question`."
    ]
    assert problems({**GAP, "gap": None}) == [
        "A design gap needs `gap` with `missing`, `touches` and `question`."
    ]
    # no commit is needed, but an uncommitted file is a problem
    dirty = CloneState(BRANCH, "c0", (), ("a.py",))
    assert problems(GAP, dirty) == [
        "These files are not committed: a.py. Commit the finished work or undo it."
    ]


ROOT = "/work/runs/r1"


@pytest.mark.parametrize(
    ("text", "out"),
    [
        ("cat /Users/bob/.ssh/id_rsa", "cat <path>"),
        ("cat ~/.ssh/id_rsa && ls", "cat <path> && ls"),
        (f"cat {ROOT}/repo/a.py", "cat ./repo/a.py"),
        (f"cd {ROOT} && ls /etc", "cd . && ls <path>"),
        ('cat "/Users/bob/Library/Application Support/x" | wc', "cat \"<path>\" | wc"),
        ("git push https://bob:secret@github.com/acme/api.git", "git push https://github.com/acme/api.git"),
        ("curl bob:secret@host/x", "curl host/x"),
        ("pip install --index-url=/srv/pypi x", "pip install --index-url=<path> x"),
        ("PATH=/opt/x:/usr/bin make", "PATH=<path>:<path> make"),
        ("open file:///Users/bob/x", "open file:<path>"),
        ("curl https://pypi.org/simple/x/", "curl https://pypi.org/simple/x/"),
        ("sed -i s/a/b/ x.py", "sed -i s/a/b/ x.py"),
        ("echo one\n  two", "echo one two"),
    ],
)  # fmt: skip
def test_clean_a_refusal(text: str, out: str) -> None:
    assert clean(text, [ROOT]) == out


def test_clean_cuts_and_hides_the_longer_root_first() -> None:
    assert clean("x" * 400, [ROOT]) == "x" * 300
    assert clean("/private/tmp/w/a", ["/tmp/w", "/private/tmp/w"]) == "./a"


def test_clean_prose_keeps_an_api_path() -> None:
    text = "What does GET /orders/{id} return when /Users/bob/x is gone?"
    assert clean(text, [ROOT], prose=True) == (
        "What does GET /orders/{id} return when <path> is gone?"
    )
    assert clean("feat: add /orders route", [ROOT], prose=True) == "feat: add /orders route"


def test_each_problem_of_a_fix_answer() -> None:
    from meridian.application.development.report import fix_problems

    def ask(*entries: dict[str, str], state: CloneState = GOOD) -> list[str]:
        return fix_problems(
            {"answers": list(entries), "tests": []}, {"a", "b"}, {"c2", "c2full"}, state
        )

    ok_a = {"id": "a", "action": "fixed", "commit": "c2", "evidence": ""}
    ok_b = {"id": "b", "action": "disputed", "commit": "", "evidence": "x.py:1 `y`"}
    assert ask(ok_a, ok_b) == []
    assert ask(ok_a) == ["`answers` has no entry for the finding b."]
    assert ask(ok_a, ok_a, ok_b) == ["`answers` has two entries for the finding a."]
    assert ask(ok_a, ok_b, {**ok_b, "id": "z"}) == [
        "`answers` has an entry for z, which is not a finding of this round."
    ]
    assert ask({**ok_a, "commit": "c1"}, ok_b) == [
        "The finding a is `fixed` with c1, which is not a commit of this round."
    ]
    assert ask(ok_a, {**ok_b, "evidence": " "}) == ["The finding b is `disputed` without evidence."]
    dirty = CloneState(BRANCH, "c2", GOOD.commits, ("a.py",))
    assert ask(ok_a, ok_b, state=dirty) == [
        "These files are not committed: a.py. Commit the finished work or undo it."
    ]
