from datetime import UTC, datetime
from uuid import UUID, uuid4

from meridian.application.development.ports import DevEventRow, FindingRow
from meridian.application.development.prbrief import (
    WalkStep,
    brief_findings_text,
    calls_text,
    check_walk,
    gate_text,
    history,
    history_text,
)
from meridian.application.development.prbrief import (
    tests_text as report_tests_text,
)

_STAT = {"a.py": (3, 1), "b.py": (10, 0)}


def _w(path: str) -> dict[str, object]:
    return {"path": path, "group": "g", "sentence": "s"}


def _row(**kw: object) -> FindingRow:
    base: dict[str, object] = {
        "id": uuid4(), "run_id": uuid4(), "stage": "pr", "round": 1, "source": "reviewer",
        "severity": "important", "path": "a.py", "line": 3, "quote": "x", "scenario": "it breaks",
        "why": "", "detail": {}, "state": "open", "raised_sha": None, "closed_sha": None,
        "dispute": None, "answer": None,
    }  # fmt: skip
    return FindingRow(**{**base, **kw})  # type: ignore[arg-type]


def _ev(
    id: int, kind: str, detail: dict[str, object], sha: str | None = "abc1234def"
) -> DevEventRow:
    return DevEventRow(id, UUID(int=0), datetime.now(UTC), "meridian", kind, sha, detail)  # type: ignore[arg-type]


def test_check_walk_keeps_the_model_order_and_the_stat_counts() -> None:
    assert check_walk([_w("b.py"), _w("a.py")], _STAT) == [
        WalkStep("b.py", "g", "s", 10, 0),
        WalkStep("a.py", "g", "s", 3, 1),
    ]


def test_check_walk_drops_unknown_and_repeated_paths() -> None:
    out = check_walk([_w("a.py"), _w("gone.py"), _w("a.py")], {"a.py": (3, 1)})
    assert [s.path for s in out] == ["a.py"]


def test_check_walk_adds_left_out_files_at_the_end() -> None:
    assert check_walk([_w("a.py")], _STAT)[-1] == WalkStep("b.py", "Other files", "", 10, 0)


def test_check_walk_gives_empty_text_for_a_missing_group_or_sentence() -> None:
    [step] = check_walk([{"path": "a.py", "group": 3}], {"a.py": (3, 1)})
    assert (step.group, step.sentence) == ("", "")


def test_history_is_the_events_of_the_finding_in_order() -> None:
    f = _row()
    mine = {"finding": str(f.id)}
    events = [
        _ev(1, "finding", mine),
        _ev(2, "finding", {"finding": "other"}),
        _ev(3, "fix", mine | {"commit": "c"}),
    ]
    assert [e.id for e in history(f, events)] == [1, 3]


def test_the_history_of_an_overruled_finding_ends_with_the_merge() -> None:
    f, other = _row(state="overruled"), _row(state="fixed")
    events = [
        _ev(1, "finding", {"finding": str(f.id)}),
        _ev(2, "finding", {"finding": str(other.id)}),
        _ev(3, "merge", {"overruled": [str(f.id)], "reasons": ["1 Important finding is not closed"]}),
    ]  # fmt: skip
    assert [e.id for e in history(f, events)] == [1, 3]
    assert history_text(events[-1]) == "overruled at the merge"
    assert [e.id for e in history(other, events)] == [2]


def test_brief_findings_text_leaves_out_dropped_findings_and_gives_the_history() -> None:
    f, gone = _row(state="dispute_rejected"), _row(state="dropped", scenario="GONE")
    mine = {"finding": str(f.id)}
    events = [
        _ev(1, "fix", mine | {"commit": "fixed it"}),
        _ev(2, "dispute", mine | {"evidence": "it is fine"}),
        _ev(3, "dispute_answer", mine | {"accepted": False, "reason": "no"}),
    ]
    text = brief_findings_text([f, gone], events)
    assert "GONE" not in text and "a.py:3" in text and "it breaks" in text
    assert "fix: fixed it" in text and "dispute: it is fine" in text and "answer: kept — no" in text


def test_gate_text_of_the_head_and_of_none() -> None:
    events = [_ev(1, "gate", {"ok": 1}, "h1"), _ev(2, "gate", {"ok": 2}, "h2")]
    assert '"ok": 1' in gate_text(events, "h1") and "on" not in gate_text(events, "h1")
    assert '"ok": 2' in gate_text(events, "h3") and "on h2" in gate_text(events, "h3")
    assert gate_text([], "h1") == "No gate ran."


def test_calls_and_tests_text_with_and_without_a_report() -> None:
    report = {"calls": ["GET /x"], "tests": [{"scenario": "s", "path": "t.py", "name": "test_x"}]}
    assert calls_text(report) == "- GET /x" and report_tests_text(report) == "- s: t.py::test_x"
    assert calls_text(None) == report_tests_text({}) == calls_text({"calls": []}) == "None."


def test_brief_findings_text_leaves_out_the_problems_outside_the_task() -> None:
    nit = _row(severity="nit", scenario="NIT")
    text = brief_findings_text([nit, _row(severity="pre_existing", scenario="OUTSIDE")], [])
    assert "NIT" in text and "OUTSIDE" not in text and "pre_existing" not in text
