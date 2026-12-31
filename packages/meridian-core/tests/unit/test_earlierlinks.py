"""The links from the scenarios of earlier runs to their tests (MERIDIAN-294): the rules."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from meridian.application.development.earlierlinks import Link, links_of, touched
from meridian.application.development.ports import MergedTests
from meridian.application.docmodel import load_declaration
from meridian.application.ports import DocumentNotFound

AT = datetime(2026, 12, 1, tzinfo=UTC)
CAP_500 = {"id": "IS-PAY-03", "name": "Refund cap", "expected": "A refund above $500 is refused."}


def entry(scenario: str = "IS-PAY-03", path: str = "tests/test_pay.py", name: str = "test_cap") -> dict[str, object]:  # fmt: skip
    return {"scenario": scenario, "path": path, "name": name, "command": f"pytest {path}::{name}"}


@dataclass
class World:
    """The documents and the merged runs; `reads` counts the reads of a revision."""

    types: dict[UUID, str] = field(default_factory=dict)
    parents: dict[UUID, UUID | None] = field(default_factory=dict)
    ratified: dict[UUID, dict[str, Sequence[Mapping[str, object]]]] = field(default_factory=dict)
    merged: list[MergedTests] = field(default_factory=list)
    reads: list[UUID] = field(default_factory=list)
    started: datetime = AT + timedelta(days=9)

    def doc(self, doc_type: str, parent: UUID | None = None) -> UUID:
        doc_id = uuid4()
        self.types[doc_id], self.parents[doc_id] = doc_type, parent
        return doc_id

    def low(self, *items: Mapping[str, object]) -> tuple[UUID, UUID]:
        """A ratified low-level TDD with these scenarios, and its plan."""
        low = self.doc("low-level-tdd")
        self.ratified[low] = {"integration-scenarios": items or (CAP_500,)}
        return low, self.doc("plan", low)

    def run(self, plan: UUID, *tests: Mapping[str, object], day: int = 1, places: Sequence[Mapping[str, object]] = ()) -> None:  # fmt: skip
        self.merged.append(
            MergedTests(uuid4(), plan, "c", AT + timedelta(days=day), list(tests), list(places))
        )

    async def merged_tests(self, repo_id: UUID) -> list[MergedTests]:
        return sorted(self.merged, key=lambda m: m.merged_at)

    async def document(self, document_id: UUID) -> Any:
        if document_id not in self.types:
            raise DocumentNotFound(str(document_id))
        return SimpleNamespace(
            doc_type=self.types[document_id],
            parent_id=self.parents[document_id],
            title=f"Title of {self.types[document_id]}",
        )

    async def latest_ratification(self, document_id: UUID) -> Any:
        return SimpleNamespace(revision_id=document_id) if document_id in self.ratified else None

    async def stored_revision(self, revision_id: UUID) -> Any:
        self.reads.append(revision_id)
        return SimpleNamespace(
            document_type=self.types[revision_id], structured=self.ratified[revision_id]
        )

    async def links(self, plan: UUID | None = None, own: Sequence[str] = (), before: datetime | None = None) -> list[Link]:  # fmt: skip
        run: Any = SimpleNamespace(
            plan_id=plan or self.low()[1], repo_id=uuid4(), started_at=self.started
        )
        store: Any = self
        return await links_of(store, store, load_declaration(), run, own, before=before)


async def test_a_link_has_the_scenario_and_the_place_of_its_test() -> None:
    world = World()
    low, plan = world.low()
    world.run(plan, entry(path="./tests/test_pay.py"))
    [link] = await world.links()
    assert (link.document_id, link.title, link.scenario) == (low, "Title of low-level-tdd", "IS-PAY-03")  # fmt: skip
    assert (link.path, link.name, link.item) == ("tests/test_pay.py", "test_cap", CAP_500)
    assert link.command == "pytest ./tests/test_pay.py::test_cap"
    assert len(link.text_sha) == 12


async def test_the_text_leaves_out_the_fields_that_a_save_sets() -> None:
    texts = []
    for who in ("agent", "operator"):
        world = World()
        _, plan = world.low({**CAP_500, "block_id": "b-1", "authored_by": who})
        world.run(plan, entry())
        [link] = await world.links()
        texts.append((link.text, link.text_sha))
    assert texts[0] == texts[1]
    assert texts[0][0] == (
        "id: IS-PAY-03\nname: Refund cap\nexpected: A refund above $500 is refused."
    )


@pytest.mark.parametrize("root", ["/tmp/work", "/private/tmp/work"])
async def test_an_absolute_path_of_the_old_clone_matches_a_changed_file(root: str) -> None:
    world = World()
    low, plan = world.low(CAP_500, {"id": "IS-PAY-04"})
    world.run(plan, entry(), entry("IS-PAY-04"))
    first, run_id = world.merged[0], world.merged[0].run_id
    clone = f"{root}/runs/{run_id}/repo"
    moved = {**entry("IS-PAY-04", path=f"{clone}/tests/b.py"), "document_id": str(low), "result": "proves"}  # fmt: skip
    world.merged[0] = replace(first, tests=[entry(path=f"{clone}/./tests/a.py")], places=[moved])
    links = await world.links()
    assert [link.path for link in touched(links, {"tests/a.py", "tests/b.py"})] == [
        "tests/a.py",
        "tests/b.py",
    ]


async def test_the_newest_run_wins_and_a_report_without_a_command_gives_an_empty_one() -> None:
    world = World()
    _, plan = world.low()
    world.run(plan, {**entry(name="test_new"), "command": None}, day=2)
    world.run(plan, entry(name="test_old"), day=1)
    [link] = await world.links()
    assert (link.name, link.command) == ("test_new", "")


async def test_a_moved_place_wins_over_the_report_and_no_test_removes_the_link() -> None:
    world = World()
    low, plan = world.low(CAP_500, {"id": "IS-PAY-04"})
    world.run(plan, entry(), entry("IS-PAY-04"), day=1)
    _, other_plan = world.low({"id": "IS-X-01"})
    moved = {**entry(path="tests/test_moved.py"), "document_id": str(low), "result": "proves"}
    gone = {**entry("IS-PAY-04"), "document_id": str(low), "result": "no_test"}
    held = {**entry(path="tests/held.py"), "document_id": str(low), "result": "held"}
    world.run(other_plan, day=2, places=[moved, gone])
    world.run(other_plan, day=3, places=[held, {**held, "result": "fails"}])
    [link] = await world.links()
    assert (link.document_id, link.path) == (low, "tests/test_moved.py")


async def test_the_same_scenario_id_in_two_documents_gives_two_links() -> None:
    world = World()
    (one, first), (two, second) = world.low(), world.low()
    world.run(first, entry())
    world.run(second, entry(path="tests/test_b.py"), day=2)
    assert [link.document_id for link in await world.links()] == [one, two]


async def test_an_integration_run_scenario_is_on_its_plan() -> None:
    world = World()
    plan = world.doc("integration-plan", world.doc("tdd"))
    world.ratified[plan] = {"system-scenarios": [{"id": "SYS-1", "name": "Read orders"}]}
    world.run(plan, entry("SYS-1"))
    [link] = await world.links()
    assert (link.document_id, link.text) == (plan, "id: SYS-1\nname: Read orders")


async def test_a_gone_document_or_item_gives_no_link() -> None:
    world = World()
    _, plan = world.low()
    world.run(plan, entry("IS-PAY-99"))  # left the document
    world.run(uuid4(), entry())  # the plan is deleted
    unratified = world.doc("low-level-tdd")
    world.run(world.doc("plan", unratified), entry())
    assert await world.links() == []


async def test_own_scenarios_are_left_out_only_for_the_own_document() -> None:
    world = World()
    (_, mine), (other, theirs) = world.low(), world.low()
    world.run(mine, entry())
    world.run(theirs, entry())
    assert [link.document_id for link in await world.links(mine, own=["IS-PAY-03"])] == [other]


async def test_before_leaves_out_later_runs() -> None:
    world = World()
    _, plan = world.low()
    world.run(plan, entry(name="test_old"), day=1)
    world.run(plan, entry(name="test_new"), day=3)
    [link] = await world.links(before=AT + timedelta(days=2))
    assert link.name == "test_old"
    [link] = await world.links()
    assert link.name == "test_new"


async def test_a_link_knows_that_its_run_was_merged_after_the_start() -> None:
    for day, later in ((1, False), (2, True), (3, True)):
        world = World(started=AT + timedelta(days=2))
        world.run(world.low()[1], entry(), day=day)
        [link] = await world.links()
        assert link.later is later


@pytest.mark.parametrize(
    ("result", "judged", "path"),
    [
        ("other_rule", "other_rule", "tests/new.py"),
        ("fails", "proves", "tests/new.py"),
        ("fails", "other_rule", "tests/test_pay.py"),  # the owner kept the rule of the old test
    ],
)
async def test_the_test_that_the_judge_named_is_the_new_place(
    result: str, judged: str, path: str
) -> None:
    world = World()
    low, plan = world.low()
    world.run(plan, entry())
    moved = {**entry(path="tests/new.py"), "document_id": str(low), "result": result, "judged": judged}  # fmt: skip
    world.run(world.low()[1], day=2, places=[moved])
    [link] = await world.links()
    assert link.path == path


async def test_each_document_is_read_one_time() -> None:
    world = World()
    low, plan = world.low(CAP_500, {"id": "IS-PAY-04"})
    world.run(plan, entry(), entry("IS-PAY-04"))
    world.run(plan, entry(), day=2)
    assert len(await world.links()) == 2
    assert world.reads == [low]


async def test_touched_keeps_the_order_of_the_links() -> None:
    world = World()
    _, plan = world.low(CAP_500, {"id": "IS-PAY-04"}, {"id": "IS-PAY-05"})
    world.run(plan, entry(), entry("IS-PAY-04", path="tests/b.py"), entry("IS-PAY-05"))
    found = touched(await world.links(), {"tests/test_pay.py"})
    assert [link.scenario for link in found] == ["IS-PAY-03", "IS-PAY-05"]
