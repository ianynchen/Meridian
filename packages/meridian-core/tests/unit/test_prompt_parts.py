import asyncio
import contextvars
import hashlib

from meridian.application.assistants import prompts
from meridian.application.assistants.prompts import (
    REVIEW_PARTS,
    active_prompts,
    named_prompts,
    part_texts,
    review_files,
    review_prompt_version,
    review_system,
    texts_in_use,
    texts_under_test,
    use_version,
)


def test_the_text_of_the_review_prompt_did_not_change() -> None:
    assert hashlib.sha256(review_system().encode()).hexdigest()[:12] == "bdcc564c6564"


async def test_two_tasks_at_the_same_time_each_have_their_own_text() -> None:
    async def one(text: str) -> bool:
        with texts_under_test({"review-find.md": text}):
            await asyncio.sleep(0)
            return text in review_system()

    assert await asyncio.gather(one("Alpha."), one("Beta.")) == [True, True]
    assert "Alpha." not in review_system()


def test_a_text_under_test_is_recorded_with_its_own_hash() -> None:
    def read() -> None:
        record = prompts.open_prompt_record()
        with prompts.session_prompts() as files, texts_under_test({"review-find.md": "Alpha."}):
            review_system()
        digest = hashlib.sha256(b"Alpha.").hexdigest()[:12]
        assert record["review-find.md"] == files["review-find.md"] == digest
        assert set(record) == {"review-system.md", *REVIEW_PARTS}

    contextvars.copy_context().run(read)


def test_a_text_with_a_dollar_sign_is_kept() -> None:
    with texts_under_test({"review-write.md": "Costs $5 or ${x}."}):
        assert "Costs $5 or ${x}." in review_system()


def test_part_texts_gives_the_text_of_the_files_also_under_test() -> None:
    before = part_texts(REVIEW_PARTS)
    assert before["review-find.md"].startswith("In a full review, read the whole document")
    assert all(body in review_system() for body in before.values())
    with texts_under_test({"review-find.md": "Alpha."}):
        assert part_texts(REVIEW_PARTS) == before


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def active() -> dict[str, tuple[int, str]]:
    return {p.name: (p.version, p.digest) for p in active_prompts()}


def listed(name: str, text: str) -> object:
    (one,) = named_prompts({name: digest(text)})
    return one["version"]


def test_a_version_in_use_takes_the_place_of_the_file_and_has_its_number() -> None:
    files = active()
    use_version({"review-find.md": "Alpha."}, 12)
    assert "Alpha." in review_system()
    assert active() == files | {"review-find": (12, digest("Alpha."))}
    assert listed("review-find.md", "Alpha.") == 12
    assert review_prompt_version() == 12
    use_version(None)
    assert "Alpha." not in review_system()
    assert active() == files
    assert review_prompt_version() == files["review-system"][0]
    assert listed("review-find.md", "Alpha.") == 12  # a run that started before keeps its number


def test_the_version_in_use_wins_over_an_older_one_with_the_same_text() -> None:
    use_version({"review-find.md": "Back again."}, 12)
    use_version({"review-find.md": "Other."}, 13)
    use_version({"review-find.md": "Back again."}, 14)
    assert listed("review-find.md", "Back again.") == 14
    assert listed("review-find.md", "Other.") == 13


def test_a_stored_text_equal_to_its_file_keeps_the_version_of_the_file() -> None:
    files = active()
    worth = part_texts(["review-worth.md"])["review-worth.md"]
    use_version({"review-find.md": "Alpha.", "review-worth.md": worth}, 12)
    assert active()["review-worth"] == files["review-worth"]
    assert listed("review-worth.md", worth) == files["review-worth"][0]
    assert review_prompt_version() == 12


def test_a_text_under_test_wins_and_has_version_0() -> None:
    use_version({"review-find.md": "Alpha."}, 12)
    with texts_under_test({"review-find.md": "Never stored."}):
        assert "Never stored." in review_system() and "Alpha." not in review_system()
        assert texts_in_use(["review-find.md"]) == {"review-find.md": "Alpha."}
        assert active()["review-find"] == (12, digest("Alpha."))
    assert listed("review-find.md", "Never stored.") == 0


def test_a_file_that_the_version_does_not_have_is_read_from_disk() -> None:
    disk = part_texts(REVIEW_PARTS)
    use_version({"review-find.md": "Alpha."}, 12)
    assert disk["review-write.md"] in review_system()
    assert texts_in_use(REVIEW_PARTS) == disk | {"review-find.md": "Alpha."}
    assert part_texts(REVIEW_PARTS) == disk
    assert review_files() == part_texts(["review-system.md", *REVIEW_PARTS])
