"""The counts of the review quality on the real store (MERIDIAN-256), from saved results."""

from collections.abc import Sequence
from dataclasses import astuple, dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from test_store_agent_sessions import session
from test_store_ratify import revision_one

from meridian.adapters.store import MeridianStore
from meridian.application.assistants.prompts import review_files
from meridian.application.authoring import AuthoringService
from meridian.application.docmodel import load_declaration
from meridian.application.identity import agent, operator
from meridian.application.ports import AppraisalRow, AppraisalView
from meridian.application.review_quality import (
    REVIEW_PROMPT,
    BadCorrection,
    Correction,
    FormCount,
    QualityReport,
    ReviewQuality,
)
from meridian.domain.docmodel import ReviewItem

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)

USEFUL = {"need": "decision", "document": "prd", "form": "good"}
WRONG_DOCUMENT = {"need": "decision", "document": "frd", "form": "wrong-document"}
CORRECTION = {"need": "correction", "document": "prd", "form": "question-for-a-correction"}
WRONG_PERSON = {"need": "decision", "document": "prd", "form": "wrong-person"}
NO_OPTIONS = {"need": "decision", "document": "prd", "form": "no-options"}
NOTHING = {"need": "nothing", "document": "prd", "form": "no-options"}
NOT_DECIDED = {"need": "not-decided", "document": "prd", "form": "good"}
MISSED = {"missed": "missed"}


@dataclass
class Saved:
    """Writes documents, reviews and results as Meridian saves them; each result is one second
    after the one before it."""

    service: AuthoringService
    store: MeridianStore
    written: int = 0

    async def document(self) -> UUID:
        return await revision_one(self.service)

    async def review(self, doc_id: UUID, *, state: str = "succeeded") -> UUID:
        run = await self.store.start_run(doc_id, "review", None)
        if state == "succeeded":
            await self.store.succeed_run(run.id, doc_id, 1, None)
        else:
            await self.store.fail_run(run.id, "down", 1, None)
        return run.id

    async def add(
        self, doc_id: UUID, view: AppraisalView, answers: dict[str, str], run_id: UUID | None,
        **over: Any,
    ) -> AppraisalRow:  # fmt: skip
        self.written += 1
        row = AppraisalRow(
            id=uuid4(), document_id=doc_id, view=view, run_id=run_id, thread_id=None,
            session_id="appraiser-1", topic="", reason="Because.", quote="Orders get lost.",
            need=None, document=None, form=None, missed=None, threads=(), sure=True,
            created_at=T0 + timedelta(seconds=self.written),
        )  # fmt: skip
        row = replace(row, **answers, **over)
        await self.store.add_appraisals([row])
        return row

    async def items(
        self, doc_id: UUID, view: AppraisalView, run_id: UUID | None,
        answers: Sequence[dict[str, str]], *, by: str = "s-1", on: UUID | None = None,
    ) -> list[AppraisalRow]:  # fmt: skip
        """A result for a new item of each of `answers`; `on` is the document that holds them."""
        raised = [
            ReviewItem.model_validate({
                "kind": "question", "rating": "advisory", "section": "goals",
                "note": f"Note {self.written + n}", "session": by,
            })
            for n in range(1, len(answers) + 1)
        ]  # fmt: skip
        threads = await self.service.raise_items(on or doc_id, raised, agent())
        return [
            await self.add(doc_id, view, a, run_id, thread_id=t.id)
            for a, t in zip(answers, threads, strict=True)
        ]

    async def session(self, session_id: str = "s-1", **over: Any) -> None:
        prompts = [{"title": "review-system", "version": 10, "hash": "ab12"}]
        await self.store.add_agent_session(
            session(**{"session_id": session_id, "verb": "review", "prompts": prompts,
                       "declaration": 31, **over})
        )  # fmt: skip


@pytest.fixture
def saved(meridian_store: MeridianStore) -> Saved:
    return Saved(AuthoringService(meridian_store, load_declaration()), meridian_store)


@pytest.fixture
def quality(meridian_store: MeridianStore) -> ReviewQuality:
    return ReviewQuality(meridian_store, meridian_store)


def table(report: QualityReport) -> list[tuple[Any, ...]]:
    """(name, items, useful, wrong document, bad question, nothing, not decided, missed)."""
    return [(r.name, *astuple(r.counts), r.missed) for r in report.rows]


async def test_the_counts_of_the_page_in_the_design(saved: Saved, quality: ReviewQuality) -> None:
    doc = await saved.document()
    await saved.session()
    first, second = await saved.review(doc), await saved.review(doc)
    await saved.items(doc, "raised", None, [USEFUL] * 4 + [NOTHING])
    bad = [CORRECTION, WRONG_PERSON, NO_OPTIONS]
    await saved.items(
        doc, "raised", first, [USEFUL] * 6 + [WRONG_DOCUMENT] * 2 + bad + [NOTHING, NOT_DECIDED]
    )
    await saved.items(doc, "raised", second, [USEFUL] * 4)
    others = [{"missed": "came-later"}, {"missed": "nothing"}]
    await saved.items(doc, "missed", first, [MISSED, MISSED, *others])
    await saved.add(doc, "round", {}, first)

    report = await quality.report("prd")

    assert table(report) == [
        ("Drafting", 5, 4, 0, 0, 1, 0, None),
        ("Review 1", 12, 6, 2, 3, 1, 1, 2),
        ("Review 2", 4, 4, 0, 0, 0, 0, 0),
    ]
    # 21 items and one not decided; the item with nothing needed has no part in the forms
    assert [(astuple(p.counts), p.useful_percent) for p in report.prompts] == [
        ((21, 14, 2, 3, 2, 1), 67)
    ]
    assert report.most_frequent == FormCount("wrong-document", 2)
    assert len(report.results) == 26  # the round row is no result of an item
    assert report.verified is False


async def test_two_documents_add_up_in_review_1(saved: Saved, quality: ReviewQuality) -> None:
    for _ in range(2):
        doc = await saved.document()
        await saved.items(doc, "raised", await saved.review(doc), [USEFUL, NOTHING])
    assert table(await quality.report("prd")) == [("Review 1", 4, 2, 0, 0, 2, 0, 0)]


async def test_a_review_has_its_number_among_all_the_succeeded_ones(
    saved: Saved, quality: ReviewQuality
) -> None:
    doc = await saved.document()
    failed = await saved.review(doc, state="failed")
    await saved.review(doc)  # succeeded, but never judged: it has its number and no row
    judged = await saved.review(doc)
    await saved.add(doc, "round", {}, judged)  # a review that raised nothing
    lost = await saved.items(doc, "raised", failed, [USEFUL])
    report = await quality.report("prd")
    assert table(report) == [("Review 2", 0, 0, 0, 0, 0, 0, 0)]
    assert [r.row.id for r in report.results] == [lost[0].id]


async def test_a_correction_moves_an_item_from_one_count_to_another(
    saved: Saved, quality: ReviewQuality
) -> None:
    doc = await saved.document()
    run = await saved.review(doc)
    await saved.session()
    [item, _] = await saved.items(doc, "raised", run, [CORRECTION, USEFUL])
    [miss] = await saved.items(doc, "missed", run, [MISSED])
    before = await quality.report("prd")
    assert table(before) == [("Review 1", 2, 1, 0, 1, 0, 0, 1)]
    assert before.most_frequent == FormCount("question-for-a-correction", 1)

    await quality.correct(item.id, Correction(**USEFUL), operator())
    await quality.correct(miss.id, Correction(missed="came-later"), operator())

    after = await quality.report("prd")
    assert table(after) == [("Review 1", 2, 2, 0, 0, 0, 0, 0)]
    assert after.prompts[0].counts == after.rows[0].counts
    assert after.most_frequent is None
    shown = next(r.row for r in after.results if r.row.id == item.id)
    assert (shown.form, shown.corrected) == ("question-for-a-correction", USEFUL)
    assert shown.corrected_by == operator().as_str()
    assert (after.agreement.corrections, after.agreement.same) == (2, 0)


async def test_right_counts_as_agreement(saved: Saved, quality: ReviewQuality) -> None:
    doc = await saved.document()
    run = await saved.review(doc)
    [one, two] = await saved.items(doc, "raised", run, [CORRECTION, USEFUL])
    [miss] = await saved.items(doc, "missed", run, [MISSED])
    asked = await saved.add(doc, "not-asked", {}, run, topic="Must the mark stay?")
    for row in (one, miss, asked):  # the correction of a not-asked result is not counted
        await quality.correct(row.id, Correction(right=True), operator())
    await quality.correct(two.id, Correction(**NOTHING), operator())
    report = await quality.report("prd")
    assert (report.agreement.corrections, report.agreement.same) == (3, 2)
    assert {r.row.id: r.row.corrected for r in report.results} == {
        one.id: CORRECTION, two.id: NOTHING, miss.id: MISSED,
    }  # fmt: skip
    assert table(report) == [("Review 1", 2, 0, 0, 1, 1, 0, 1)]


async def test_the_form_has_no_part_in_the_agreement_when_nothing_is_needed(
    saved: Saved, quality: ReviewQuality
) -> None:
    doc = await saved.document()
    [same, other, needed] = await saved.items(doc, "raised", None, [NOTHING, NOTHING, NO_OPTIONS])
    await quality.correct(same.id, Correction(**{**NOTHING, "form": "good"}), operator())
    await quality.correct(other.id, Correction(**{**NOTHING, "document": "frd"}), operator())
    await quality.correct(needed.id, Correction(**{**NO_OPTIONS, "form": "good"}), operator())
    agreement = (await quality.report("prd")).agreement
    assert (agreement.corrections, agreement.same) == (3, 1)


async def test_fewer_than_20_items_give_no_percentage(saved: Saved, quality: ReviewQuality) -> None:
    doc = await saved.document()
    await saved.session()
    await saved.items(doc, "raised", None, [USEFUL] * 15 + [NOTHING] * 4 + [NOT_DECIDED])
    [prompt] = (await quality.report("prd")).prompts
    assert (prompt.counts.items, prompt.useful_percent) == (19, None)
    await saved.items(doc, "raised", None, [NOTHING])
    [prompt] = (await quality.report("prd")).prompts
    assert (prompt.counts.items, prompt.useful_percent) == (20, 75)


async def test_two_prompt_versions_are_two_rows(saved: Saved, quality: ReviewQuality) -> None:
    doc = await saved.document()
    await saved.session("s-old")
    new = {"title": "review-system", "version": 11, "hash": "cd34"}
    await saved.session("s-new", prompts=[new])
    await saved.session("s-new-too", prompts=[new])
    for by, answers in (("s-old", [USEFUL]), ("s-new", [NOTHING]), ("s-new-too", [USEFUL])):
        await saved.items(doc, "raised", None, answers, by=by)
    await saved.items(doc, "raised", None, [USEFUL], by="s-gone")  # it has no session row
    prompts = (await quality.report("prd")).prompts
    assert [(p.verb, p.prompt, p.version, p.hash, p.declaration, p.model) for p in prompts] == [
        ("review", "review-system", 11, "cd34", 31, "opus"),
        ("review", "review-system", 10, "ab12", 31, "opus"),
    ]
    assert [p.counts.items for p in prompts] == [2, 1]


async def test_a_version_that_changes_one_part_is_a_row_of_its_own(
    saved: Saved, quality: ReviewQuality
) -> None:
    """The file `review-system.md` is the same in both."""
    doc = await saved.document()
    files = [
        {"title": "review-find", "version": 1, "hash": "f1"},
        {"title": "review-system", "version": 11, "hash": "s11"},
        {"title": "review-worth", "version": 1, "hash": "w1"},
        {"title": "review-write", "version": 1, "hash": "t1"},
        {"title": "ste", "version": 30, "hash": "ste"},
    ]
    stored = [{"title": "review-find", "version": 12, "hash": "f12"}, *files[1:]]
    # an update of Meridian changed a part, and its number is below that of `review-system.md`
    updated = [{"title": "review-find", "version": 2, "hash": "f2"}, *files[1:]]
    for by, prompts in (("s-file", files), ("s-new", stored), ("s-updated", updated)):
        await saved.session(by, prompts=prompts)
        await saved.items(doc, "raised", None, [USEFUL], by=by)
    await saved.session("s-too", prompts=[*files[:-1], {**files[-1], "hash": "other"}])
    await saved.items(doc, "raised", None, [NOTHING], by="s-too")  # `ste` is no part of it
    prompts_of = (await quality.report("prd")).prompts
    assert [(p.prompt, p.version, p.counts.items) for p in prompts_of] == [
        ("review-system", 11, 2), ("review-system", 11, 1), ("review-system", 12, 1),
    ]  # fmt: skip
    assert len({p.hash for p in prompts_of}) == 3  # the page tells the rows by it


def test_the_review_prompt_has_these_files() -> None:
    assert {f"{title}.md" for title in REVIEW_PROMPT} == review_files().keys()


@pytest.mark.parametrize(
    ("verb", "titles", "shown"),
    [
        ("review", ["builder-system", "review-system"], "review-system"),
        ("draft", ["draft", "prd-draft-system", "ste"], "prd-draft-system"),
        ("lookup", ["lookup", "ste"], "lookup"),
        (None, [], None),
    ],
)
async def test_the_system_prompt_of_a_session(
    saved: Saved, quality: ReviewQuality, verb: str | None, titles: list[str], shown: str | None
) -> None:
    doc = await saved.document()
    prompts = [{"title": t, "version": 1, "hash": t} for t in titles]
    await saved.session(verb=verb, prompts=prompts)
    await saved.items(doc, "raised", None, [USEFUL])
    [prompt] = (await quality.report("prd")).prompts
    assert (prompt.prompt, prompt.hash) == (shown, shown)


async def test_not_asked_and_later_text_are_listed_until_the_owner_says_nothing(
    saved: Saved, quality: ReviewQuality
) -> None:
    doc = await saved.document()
    run = await saved.review(doc)
    old, new = [
        await saved.add(doc, "not-asked", {}, run, topic=topic) for topic in ("Old?", "New?")
    ]
    later = await saved.add(doc, "later-text", {"document": "tdd"}, run)
    report = await quality.report("prd")
    assert [r.row.topic for r in report.not_asked] == ["New?", "Old?"]
    assert [(r.row.id, r.row.document, r.title) for r in report.later_text] == [
        (later.id, "tdd", "Acme")
    ]
    assert report.results == ()
    await quality.correct(old.id, Correction(need="nothing"), operator())
    await quality.correct(later.id, Correction(right=True), operator())
    report = await quality.report("prd")
    assert [r.row.id for r in report.not_asked] == [new.id]
    assert [r.row.corrected for r in report.later_text] == [{"document": "tdd"}]


async def test_a_result_has_the_document_judged_and_the_document_of_its_thread(
    saved: Saved, quality: ReviewQuality
) -> None:
    prd = await saved.document()
    frd = await saved.document()  # the types do not matter here, only the two ids
    first, second = await saved.items(frd, "raised", None, [USEFUL, NOTHING], on=prd)
    results = (await quality.report("prd")).results
    assert [(r.row.id, r.note) for r in results] == [(second.id, "Note 2"), (first.id, "Note 1")]
    assert {(r.row.document_id, r.thread_document_id, r.title) for r in results} == {
        (frd, prd, "Acme")
    }


async def test_a_type_with_no_result_gives_empty_lists(
    saved: Saved, quality: ReviewQuality
) -> None:
    await saved.items(await saved.document(), "raised", None, [USEFUL])
    report = await quality.report("frd")
    assert (report.rows, report.prompts, report.results) == ((), (), ())
    assert (report.not_asked, report.later_text, report.most_frequent) == ((), (), None)
    assert (report.agreement.corrections, report.agreement.same) == (0, 0)


@pytest.mark.parametrize(
    ("view", "answer"),
    [
        ("raised", Correction()),
        ("raised", Correction(need="nothing")),
        ("raised", Correction(missed="missed")),
        ("raised", Correction(right=True, need="nothing")),
        ("raised", Correction(**{**USEFUL, "need": "maybe"})),
        ("raised", Correction(**{**USEFUL, "document": "memo"})),
        ("raised", Correction(**{**USEFUL, "form": "bad"})),
        ("missed", Correction(**USEFUL)),
        ("missed", Correction(missed="maybe")),
        ("not-asked", Correction(need="decision")),
        ("not-asked", Correction(**NOTHING)),
        ("later-text", Correction(missed="nothing")),
        ("round", Correction(right=True)),
    ],
)
async def test_a_bad_correction_is_refused_and_changes_nothing(
    saved: Saved, quality: ReviewQuality, view: AppraisalView, answer: Correction
) -> None:
    doc = await saved.document()
    run = await saved.review(doc)
    if view in ("raised", "missed"):
        own = USEFUL if view == "raised" else MISSED
        [row] = await saved.items(doc, view, run, [own])
    else:
        row = await saved.add(doc, view, {}, run)
    with pytest.raises(BadCorrection):
        await quality.correct(row.id, answer, operator())
    assert await saved.store.appraisals([doc]) == [row]


async def test_an_unknown_result_cannot_be_corrected(quality: ReviewQuality) -> None:
    with pytest.raises(LookupError):
        await quality.correct(uuid4(), Correction(right=True), operator())
