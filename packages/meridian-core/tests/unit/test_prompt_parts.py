import asyncio
import contextvars
import hashlib

from meridian.application.assistants import prompts
from meridian.application.assistants.prompts import (
    REVIEW_PARTS,
    part_texts,
    review_system,
    texts_under_test,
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
