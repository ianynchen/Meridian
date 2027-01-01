"""The check of a coding agent's report, and the cleaning of the texts that the page shows."""

from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from meridian.application.development.earlierlinks import Link, changed_problems, touched
from meridian.application.development.report import (
    FIX_SCHEMA,
    INTEGRATION_FIX_SCHEMA,
    SCHEMA,
    TESTER_SCHEMA,
    FixOutcome,
    clean,
    fix_problems,
    harmless,
    in_clone,
    merge_proof,
    merge_round,
    report_problems,
)
from meridian.application.development.workspace import NO_ACCESS, Access, CloneState

BRANCH = "meridian/wo-1"
CLONE = ("/work/runs/r1/repo", "/private/work/runs/r1/repo")
GOOD = CloneState(BRANCH, "c2", (("c1", "add test"), ("c2", "build it")), ())
DONE: dict[str, object] = {
    "status": "done",
    "summary": "Built.",
    "calls": [],
    "changed_tests": [],
    "outside_problems": [],
    "tests": [
        {
            "scenario": "IS-1",
            "path": "tests/test_a.py",
            "name": "test_a",
            "command": "uv run pytest tests/test_a.py::test_a",
        }
    ],
    "gap": None,
    "needs": None,
}
GAP: dict[str, object] = {
    **DONE,
    "status": "design_gap",
    "tests": [],
    "gap": {"missing": "The timeout.", "touches": "The call to Billing.", "question": "How long?"},
}


NEEDS: dict[str, object] = {
    **DONE,
    "status": "needs_services",
    "tests": [],
    "needs": {"scenario": "IS-1", "service": "PostgreSQL"},
}


def problems(
    report: dict[str, object],
    state: CloneState = GOOD,
    proof: tuple[str, ...] = ("IS-1",),
    found: frozenset[str] = frozenset({"tests/test_a.py"}),
    access: Access = NO_ACCESS,
) -> list[str]:
    return report_problems(report, state, BRANCH, proof, found, CLONE, access=access)


def test_the_test_agent_also_gives_the_services_and_the_breaks() -> None:
    of_tester: Any = TESTER_SCHEMA
    fields = dict(of_tester["properties"])
    breaks, tests = fields.pop("breaks")["items"], fields.pop("tests")["items"]
    of_coder = dict(SCHEMA["properties"])  # type: ignore[call-overload]
    test = of_coder.pop("tests")["items"]
    assert fields == of_coder
    services = tests["properties"]["services"]
    assert services["enum"] == ["none", "local", "docker"]
    assert tests["properties"] == test["properties"] | {"services": services}
    assert tests["required"] == [*test["required"], "services"]
    assert breaks["required"] == ["scenario", "path", "old", "new", "why"]
    assert of_tester["required"] == [*SCHEMA["required"], "breaks"]  # type: ignore[misc]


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
    report = {
        **DONE,
        "tests": [{"scenario": "IS-1", "path": "/etc/a.py", "name": "test_a", "command": "x"}],
    }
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


@pytest.mark.parametrize("access", [NO_ACCESS, Access(local_ports=True)])
def test_a_missing_service_needs_no_test_and_no_commit_but_a_clean_clone(access: Access) -> None:
    assert problems(NEEDS, CloneState(BRANCH, "c0", (), ()), access=access) == []
    dirty = CloneState(BRANCH, "c0", (), ("a.py",))
    assert problems(NEEDS, dirty, access=access) == [
        "These files are not committed: a.py. Commit the finished work or undo it."
    ]


@pytest.mark.parametrize(
    "needs", [None, {"scenario": "IS-1", "service": " "}, {"scenario": "", "service": "Redis"}]
)
def test_the_status_needs_services_names_a_scenario_and_a_service(needs: object) -> None:
    assert problems({**NEEDS, "needs": needs}) == [
        "The status `needs_services` needs `needs` with `scenario` and `service`."
    ]


def test_a_missing_service_is_for_a_scenario_of_the_proof() -> None:
    assert problems(NEEDS, proof=("IS-2",)) == [
        "`needs` names IS-1, which is not a `proof` scenario of the work order."
    ]


def test_no_service_is_missing_when_the_run_has_docker_and_local_services() -> None:
    [problem] = problems(NEEDS, access=Access(True, Path("/run/docker.sock")))
    assert "the run has Docker and local services" in problem and "stand-in" in problem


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


@pytest.mark.parametrize(
    ("text", "out"),
    [
        ("open file:///Users/bob/x", "open file:<path>"),
        ("cat //Users/bob/x", "cat <path>"),
        ("GET //orders/7", "GET //orders/7"),
        ("GET http://data/orders", "GET http://data/orders"),
    ],
)
def test_clean_prose_hides_a_local_path_after_more_slashes(text: str, out: str) -> None:
    assert clean(text, [ROOT], prose=True) == out


@pytest.mark.parametrize("prose", [False, True])
@pytest.mark.parametrize(
    ("text", "out"),
    [
        # a C compiler's line: the path comes directly after a short option
        ("cc -I/Users/bob/include -L/home/bob/lib x.c", "cc -I<path> -L<path> x.c"),
        ("-I/Users/bob/include", "-I<path>"),
        # the color code ends in a letter; vitest dims the folder of a path
        ("\x1b[31m/Users/bob/app/x.js\x1b[0m failed", "<path> failed"),
        ("at \x1b[2m/Users/bob/app/\x1b[22mx.js:3", "at <path>:3"),
        ("\x1b[1;38;5;9mFAIL\x1b[39m a.py", "FAIL a.py"),
        # a terminal link holds the path in its code
        ("\x1b]8;;file:///Users/bob/x.py\x1b\\x.py\x1b]8;;\x1b\\ red", "x.py red"),
        ("\x1b]8;;file:///Users/bob/x.py\x07x.py\x1b]8;;\x07 red", "x.py red"),
        # no local path: these stay
        ("sed s/home/x/ src/home/page.tsx", "sed s/home/x/ src/home/page.tsx"),
        ("sed -es/home/x/ my-a/home/x", "sed -es/home/x/ my-a/home/x"),
    ],
)
def test_clean_hides_a_path_after_an_option_or_a_color(text: str, out: str, prose: bool) -> None:
    assert clean(text, [ROOT], prose=prose) == out


def test_clean_finds_the_run_folder_in_colored_output() -> None:
    assert clean(f"\x1b[2m{ROOT}/\x1b[22mrepo/x.js", [ROOT]) == "./repo/x.js"


def test_each_problem_of_a_fix_answer() -> None:
    def ask(
        *entries: dict[str, str], state: CloneState = GOOD, refused: tuple[str, ...] = ()
    ) -> list[str]:
        return fix_problems(
            {"answers": list(entries), "tests": [], "proof": [], "changed_tests": []},
            {"a": None, "b": None},
            {"c2", "c2full"},
            state,
            ("IS-1",),
            set(),
            CLONE,
            refused=refused,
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
    assert ask(ok_a, ok_b, refused=("a",)) == []
    assert ask(ok_a, ok_b, refused=("b",)) == [
        "The finding b is `disputed`, but the owner refused the exception: fix the code."
    ]
    dirty = CloneState(BRANCH, "c2", GOOD.commits, ("a.py",))
    assert ask(ok_a, ok_b, state=dirty) == [
        "These files are not committed: a.py. Commit the finished work or undo it."
    ]


def test_a_test_with_no_command_is_a_problem() -> None:
    [entry] = DONE["tests"]  # type: ignore[misc]
    blank = {**DONE, "tests": [{**entry, "command": " "}]}
    assert problems(blank) == ["The test test_a of the scenario IS-1 has no command."]
    gap = {**GAP, "tests": [{**entry, "command": " "}]}
    assert problems(gap) == []


def test_merge_proof_replaces_each_test_of_the_scenario() -> None:
    def t(scenario: str, name: str) -> dict[str, str]:
        return {"scenario": scenario, "path": f"{name}.py", "name": name, "command": f"run {name}"}

    report = {"summary": "S", "tests": [t("S1", "a"), t("S1", "b"), t("S2", "c")]}
    new = t("S1", "z")
    merged = merge_proof(report, [new])
    assert merged == {"summary": "S", "tests": [t("S2", "c"), new]}
    assert report["tests"] == [t("S1", "a"), t("S1", "b"), t("S2", "c")]


def _fix(answer: dict[str, object], findings: dict[str, str | None]) -> list[str]:
    found = {"tests/test_new.py"}
    return fix_problems(
        {"tests": [], **answer}, findings, {"c2"}, GOOD, ("S1",), found, CLONE, refused=()
    )


def _entry(**changes: str) -> dict[str, str]:
    return {
        "scenario": "S1", "path": "tests/test_new.py", "name": "test_a", "command": "run it",
        **changes,
    }  # fmt: skip


def test_a_proof_entry_of_a_fix_round_is_checked() -> None:
    fixed = {"id": "a", "action": "fixed", "commit": "c2", "evidence": ""}

    def ask(*proof: dict[str, str]) -> list[str]:
        return _fix({"answers": [fixed], "proof": list(proof)}, {"a": None})

    assert ask(_entry()) == []
    assert ask(_entry(scenario="S9")) == [
        "`proof` has an entry for S9, which is not a scenario of the work order."
    ]
    assert ask(_entry(path="tests/gone.py")) == [
        "The test file tests/gone.py of the scenario S1 is not in the last commit."
    ]
    assert ask(_entry(command=" ")) == ["The test test_a of the scenario S1 has no command."]


def test_a_proof_finding_is_fixed_without_a_commit_when_its_command_changed() -> None:
    fixed = {"id": "a", "action": "fixed", "commit": "", "evidence": ""}
    answer = {"answers": [fixed], "proof": [_entry()]}
    assert _fix(answer, {"a": "S1"}) == []
    assert _fix({**answer, "proof": [], "changed_tests": []}, {"a": "S1"}) == [
        "The finding a is `fixed` with no commit, which is not a commit of this round."
    ]
    assert _fix(answer, {"a": None}) == [
        "The finding a is `fixed` with no commit, which is not a commit of this round."
    ]


def test_a_round_of_an_integration_run_can_also_give_a_finding_away_and_a_break() -> None:
    mine: Any = INTEGRATION_FIX_SCHEMA
    of_tester: Any = TESTER_SCHEMA
    fields = dict(mine["properties"])
    assert fields.pop("breaks") == of_tester["properties"]["breaks"]
    assert fields.pop("proof") == of_tester["properties"]["tests"]
    action = fields["answers"]["items"]["properties"]["action"]
    assert action == {"enum": ["fixed", "disputed", "other_agent"]}
    usual: Any = FIX_SCHEMA
    assert usual["properties"]["answers"]["items"]["properties"]["action"] == {
        "enum": ["fixed", "disputed"]
    }
    assert mine["required"] == [*usual["required"], "breaks"]


def test_a_finding_goes_to_the_other_agent_once_and_with_a_reason() -> None:
    def ask(action: str, evidence: str, **over: tuple[str, ...]) -> list[str]:
        entry = {"id": "a", "action": action, "commit": "", "evidence": evidence}
        answer = {"answers": [entry], "tests": [], "proof": [], "changed_tests": []}
        return fix_problems(
            answer, {"a": None}, set(), GOOD, ("S1",), set(), CLONE, refused=(), **over
        )

    assert ask("other_agent", "a wrong import") == []
    assert ask("other_agent", " ") == ["The finding a is `other_agent` without evidence."]
    [twice] = ask("other_agent", "a wrong import", handed=("a",))
    assert "was given already" in twice
    [settled] = ask("other_agent", "a wrong import", answered=("a",))
    assert "the owner answered" in settled and "is right" not in settled
    [again] = ask("disputed", "the test is wrong", answered=("a",))
    assert "the owner answered" in again and "exception" not in again


def test_a_new_break_alone_fixes_its_finding() -> None:
    fixed = {"id": "a", "action": "fixed", "commit": "", "evidence": ""}
    answer: dict[str, object] = {"answers": [fixed], "proof": [], "changed_tests": []}
    assert _fix({**answer, "breaks": [{"scenario": "S1"}]}, {"a": "S1"}) == []
    assert _fix({**answer, "breaks": []}, {"a": "S1"}) != []


def test_a_new_break_takes_the_place_of_the_old_one() -> None:
    old = [{"scenario": "S1", "old": "a"}, {"scenario": "S2", "old": "b"}]
    new = {"scenario": "S1", "old": "c"}
    assert merge_proof({"breaks": old}, [new], "breaks") == {"breaks": [old[1], new]}


def _link(scenario: str, path: str = "tests/test_refund.py") -> Link:
    return Link(uuid4(), "Refunds", scenario, {}, path, "test_refund", "")


def _changed(path: str) -> dict[str, str]:
    return {"path": path, "name": "test_refund", "why": "I only added tests."}


def test_a_changed_test_file_without_an_entry_is_a_problem() -> None:
    assert changed_problems({"changed_tests": []}, [_link("IS-PAY-03")]) == [
        (
            "You changed tests/test_refund.py, which has the test of IS-PAY-03. Add an entry to"
            " `changed_tests` for each test that you changed, moved or removed there, with the"
            " reason. When you only added tests, say so."
        )
    ]


def test_a_file_with_the_tests_of_many_scenarios_is_one_problem() -> None:
    links = [_link(f"IS-PAY-{n:02}") for n in range(1, 31)]
    [line] = changed_problems({}, links)  # a report from before this version has no list
    assert "has the test of IS-PAY-01, IS-PAY-02, IS-PAY-03 and 27 more. Add" in line
    assert changed_problems({"changed_tests": [_changed("tests/test_refund.py")]}, links) == []


@pytest.mark.parametrize("path", ["./tests/test_refund.py", f"{CLONE[1]}/tests/test_refund.py"])
def test_the_path_of_an_entry_is_read_as_one_in_the_clone(path: str) -> None:
    report = {"changed_tests": [_changed(path)]}
    assert changed_problems(report, [_link("IS-PAY-03")], CLONE) == []


def test_no_touched_link_is_no_problem() -> None:
    links = [_link("IS-PAY-03")]
    assert changed_problems({}, touched(links, ["src/refund.py"])) == []
    # a deleted file is among the changed files of the caller (`deleted=True`)
    assert len(changed_problems({}, touched(links, ["tests/test_refund.py"]))) == 1


def test_two_rounds_keep_the_changed_tests_of_both() -> None:
    first, second = _changed("tests/test_a.py"), _changed("tests/test_b.py")
    report = merge_round({"status": "done"}, FixOutcome({}, None, changed_tests=(first,)))
    assert report is not None  # also when only these changed
    report = merge_round(report, FixOutcome({}, None, changed_tests=(second,)))
    assert report is not None and report["changed_tests"] == [first, second]
    assert merge_round(report, FixOutcome({}, None)) is None


def test_each_answer_of_a_coding_agent_gives_the_changed_tests() -> None:
    schemas: tuple[Any, ...] = (SCHEMA, TESTER_SCHEMA, FIX_SCHEMA, INTEGRATION_FIX_SCHEMA)
    for schema in schemas:
        assert "changed_tests" in schema["required"]
        item = schema["properties"]["changed_tests"]["items"]
        assert item["required"] == ["path", "name", "why"]


def test_a_blank_reason_is_no_entry() -> None:
    blank = {**_changed("tests/test_refund.py"), "why": "  "}
    assert len(changed_problems({"changed_tests": [blank]}, [_link("IS-PAY-03")])) == 1


def test_harmless_text_names_nobody_and_holds_no_tag() -> None:
    text = "ask @octocat <!-- x --> <b>"
    out = harmless(text)
    assert not any(bad in out for bad in ("@o", "<!", "<b"))
    assert out.replace("\u200b", "") == text


def test_only_the_first_report_gives_the_problems_outside_the_task() -> None:
    first: tuple[Any, ...] = (SCHEMA, TESTER_SCHEMA)
    for schema in first:
        assert "outside_problems" in schema["required"]
        field = schema["properties"]["outside_problems"]
        assert "maxItems" not in field and "minItems" not in field  # the code applies the limit
        assert field["items"]["required"] == ["path", "line", "quote", "problem", "effect"]
        assert field["items"]["properties"]["line"] == {"type": "integer"}
    rounds: tuple[Any, ...] = (FIX_SCHEMA, INTEGRATION_FIX_SCHEMA)
    for schema in rounds:
        assert "outside_problems" not in schema["properties"]
