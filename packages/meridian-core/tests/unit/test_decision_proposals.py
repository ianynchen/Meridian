"""The three labels of a decision record (MERIDIAN-231): APPLIES TO, RELATION and PART."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from meridian.application.assistants.decision_proposals import RawProposal, resolve
from meridian.application.assistants.verbs import _decision_records
from meridian.application.decisions.scopes import DocumentScope
from meridian.application.ports import ModuleRow, ScopeProposal, SystemRow

NOW = datetime(2026, 12, 21, tzinfo=UTC)
SYSTEM = SystemRow(uuid4(), "Shop", None, NOW)


def module(name: str) -> ModuleRow:
    return ModuleRow(uuid4(), None, name, None, "", None, None, None, None, "confirmed", None, NOW)


API, WORKER = module("api"), module("worker")
SCOPE = DocumentScope(SYSTEM, (API, WORKER))
TARGET = uuid4()
OFFER = "`system` or one or more of: api, worker"


def raw(applies: str | None = "system", relation: str | None = "new", part: str | None = None):
    return RawProposal(applies, relation, part)


def problems(got: object, *codes: str) -> list[str]:
    assert isinstance(got, list) and [c for c, _ in got] == list(codes)
    return [m for _, m in got]


def test_system_gives_the_system_id() -> None:
    assert resolve(raw(), SCOPE, [TARGET]) == ScopeProposal((SYSTEM.id,), ())


def test_modules_keep_the_order_written_and_backticks_go() -> None:
    got = resolve(raw("`worker`, `api`"), SCOPE, [])
    assert got == ScopeProposal((), (WORKER.id, API.id))


def test_system_and_modules_together() -> None:
    assert resolve(raw("system, api"), SCOPE, []) == ScopeProposal((SYSTEM.id,), (API.id,))


def test_a_missing_applies_to() -> None:
    assert problems(resolve(raw(None), SCOPE, []), "decisions-applies") == [
        f"APPLIES TO is missing; write {OFFER}"
    ]


def test_a_module_that_is_not_offered() -> None:
    assert problems(resolve(raw("api, billing"), SCOPE, []), "decisions-applies") == [
        f"APPLIES TO `billing` is not offered; write {OFFER}"
    ]


def test_a_scope_with_no_system_does_not_offer_system() -> None:
    scope = DocumentScope(None, (API, WORKER))
    assert problems(resolve(raw("system"), scope, []), "decisions-applies") == [
        "APPLIES TO `system` is not offered; write one or more of: api, worker"
    ]


def test_relation_is_case_blind_and_ids_lose_backticks() -> None:
    assert resolve(raw(relation="New"), SCOPE, []) == ScopeProposal((SYSTEM.id,), ())
    got = resolve(raw(relation=f"Replaces `{TARGET}`"), SCOPE, [TARGET])
    assert got == ScopeProposal((SYSTEM.id,), (), "replaces", TARGET)
    got = resolve(raw(relation=f"supplements {TARGET}"), SCOPE, [TARGET])
    assert got == ScopeProposal((SYSTEM.id,), (), "supplements", TARGET)


def test_a_partial_replacement_has_its_part() -> None:
    got = resolve(
        raw(relation=f"partially replaces {TARGET}", part="the retry rule"), SCOPE, [TARGET]
    )
    assert got == ScopeProposal((SYSTEM.id,), (), "partially_replaces", TARGET, "the retry rule")


def test_a_missing_or_bad_relation() -> None:
    want = (
        "RELATION is missing; write `new`, `replaces <id>`, `partially replaces <id>`"
        " or `supplements <id>`"
    )
    for bad in (None, "", "replaces", f"new {TARGET}", "maybe"):
        assert problems(resolve(raw(relation=bad), SCOPE, [TARGET]), "decisions-relation") == [want]


def test_a_target_that_was_not_given() -> None:
    other: UUID = uuid4()
    assert problems(
        resolve(raw(relation=f"replaces {other}"), SCOPE, [TARGET]), "decisions-relation"
    ) == [f"RELATION names `{other}`, which is not one of the promoted decisions given"]


def test_part_is_needed_for_a_partial_replacement_and_refused_otherwise() -> None:
    partial = resolve(raw(relation=f"partially replaces {TARGET}"), SCOPE, [TARGET])
    assert problems(partial, "decisions-relation") == [
        "RELATION `partially replaces` needs PART: the part of the earlier decision that is replaced"
    ]
    for relation in ("new", f"replaces {TARGET}"):
        got = resolve(raw(relation=relation, part="x"), SCOPE, [TARGET])
        assert problems(got, "decisions-relation") == ["PART is only for `partially replaces`"]


def test_a_document_with_no_scope_takes_none_of_the_labels() -> None:
    assert resolve(raw(None, None, None), None, []) is None
    assert problems(resolve(raw("system", None, None), None, []), "decisions-applies") == [
        "this document has no scope; remove APPLIES TO, RELATION and PART"
    ]


def test_the_parse_collects_the_three_labels_of_each_record() -> None:
    text = (
        "RECORD: A\nSCENARIO: s\nDECISION: d\nRATIONALE: r\nCONSEQUENCES: c\nDOMAIN: x\n"
        f"APPLIES TO: api, worker\nRELATION: partially replaces {TARGET}\nPART: the retry rule\n\n"
        "RECORD: B\nSCENARIO: s\nDECISION: d\nRATIONALE: r\nCONSEQUENCES: c\nDOMAIN: x\n"
    )
    drafts, found, extra = _decision_records(text)
    assert [d.item for d in drafts] == ["A", "B"] and found == []
    assert extra == {
        "A": RawProposal("api, worker", f"partially replaces {TARGET}", "the retry rule"),
        "B": RawProposal(None, None, None),
    }


def test_a_kind_with_an_id_that_is_no_uuid_names_it() -> None:
    got = resolve(raw(relation="replaces DD-ACME-01"), SCOPE, [TARGET])
    assert problems(got, "decisions-relation") == [
        "RELATION names `DD-ACME-01`, which is not one of the promoted decisions given"
    ]


def test_two_spaces_in_partially_replaces_are_read() -> None:
    got = resolve(raw(relation=f"partially  replaces {TARGET}", part="p"), SCOPE, [TARGET])
    assert isinstance(got, ScopeProposal) and got.relation == "partially_replaces"


def test_a_doubled_scope_label_is_a_format_problem() -> None:
    text = (
        "RECORD: A\nSCENARIO: s\nDECISION: d\nRATIONALE: r\nCONSEQUENCES: c\nDOMAIN: x\n"
        "APPLIES TO: api\nAPPLIES TO: worker\nRELATION: new\nRELATION: new\nPART: p\nPART: q\n"
    )
    _, found, _ = _decision_records(text)
    assert found == [
        ("decisions-format", "A", f"A has {label} twice")
        for label in ("APPLIES TO", "RELATION", "PART")
    ]


# MERIDIAN-233: the WAITING records of a TDD's decisions run.
WAIT = uuid4()


def test_split_waiting_cuts_at_the_first_waiting_line() -> None:
    from meridian.application.assistants.decision_proposals import split_waiting

    assert split_waiting("RECORD: A\nDOMAIN: x\n\nWAITING: 1\nPART: p") == (
        "RECORD: A\nDOMAIN: x\n\n",
        "WAITING: 1\nPART: p",
    )
    assert split_waiting("RECORD: A\nDOMAIN: x") == ("RECORD: A\nDOMAIN: x", "")
    assert split_waiting("  **WAITING**: 1")[1] == "  **WAITING**: 1"


def test_a_waiting_record_gives_its_three_labels() -> None:
    from meridian.application.assistants.decision_proposals import waiting_records

    text = f"WAITING: `{WAIT}`\nAPPLIES TO: api,\nworker\nRELATION: new\n"
    got, problems_ = waiting_records(text)
    assert problems_ == []
    assert got == {WAIT: RawProposal("api,\nworker", "new", None)}


def test_a_waiting_record_with_no_id_a_bad_id_or_an_unknown_label_is_a_problem() -> None:
    from meridian.application.assistants.decision_proposals import waiting_records

    got, found = waiting_records(
        f"WAITING:\nAPPLIES TO: api\nWAITING: nope\nRELATION: new\n"
        f"WAITING: {WAIT}\nSCENARIO: x\nAPPLIES TO: api"
    )
    assert list(got) == [WAIT]
    assert [(c, i) for c, i, _ in found] == [
        ("decisions-waiting", None),
        ("decisions-waiting", "nope"),
        ("decisions-waiting", str(WAIT)),
    ]
    assert found[2][2] == f"{WAIT}: `SCENARIO` is not a label of a WAITING record"


def test_a_waiting_id_written_twice_is_decisions_waiting_twice() -> None:
    from meridian.application.assistants.decision_proposals import waiting_records

    got, found = waiting_records(
        f"WAITING: {WAIT}\nAPPLIES TO: api\nWAITING: {WAIT}\nRELATION: new"
    )
    assert got == {WAIT: RawProposal("api", None, None)}  # the first record's
    assert [(c, i) for c, i, _ in found] == [("decisions-waiting-twice", str(WAIT))]


def test_waiting_input_gives_id_document_scenario_and_decision() -> None:
    from types import SimpleNamespace
    from typing import cast

    from binnacle_core import Decision

    from meridian.application.assistants.decision_proposals import waiting_input

    d = cast(
        Decision,
        SimpleNamespace(
            decision_id=WAIT, metadata={"document": "Acme PRD"}, scenario="S.", outcome="O."
        ),
    )
    assert waiting_input([d]) == [
        {"id": str(WAIT), "document": "Acme PRD", "scenario": "S.", "decision": "O."}
    ]
    assert waiting_input([]) == []


def test_only_the_no_record_problem_is_the_no_record_text():
    from meridian.application.assistants.verbs import NO_RECORD, _decision_records

    assert [p[2] for p in _decision_records("")[1]] == [NO_RECORD]
    # a RECORD with no item id is a different problem, which a WAITING-only run must keep
    assert NO_RECORD not in [p[2] for p in _decision_records("RECORD:\nSCENARIO: s")[1]]
