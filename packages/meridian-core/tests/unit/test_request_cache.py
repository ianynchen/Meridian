"""The cache of one request: what it gives again, what it reads again, and when it ends
(MERIDIAN-128)."""

import asyncio

import pytest

from meridian.application.request_cache import cached_read, forget_reads, request_cache


class Shelf:
    """A store with reads that count their calls."""

    def __init__(self) -> None:
        self.calls = 0

    @cached_read
    async def title(self, number: int, suffix: str = "") -> str:
        self.calls += 1
        return f"title {number}{suffix}"

    @cached_read
    async def author(self, number: int) -> str:
        self.calls += 1
        return f"author {number}"

    @cached_read
    async def last(self, numbers: list[int]) -> dict[int, str]:
        self.calls += 1
        return {n: f"last {n}" for n in numbers}

    @cached_read
    async def titles(self) -> list[str]:
        self.calls += 1
        return ["a", "b"]

    @cached_read
    async def nothing(self) -> None:
        self.calls += 1

    @cached_read
    async def broken(self) -> str:
        self.calls += 1
        raise LookupError("no such title")


async def test_without_a_cache_each_call_reads() -> None:
    shelf = Shelf()
    assert await shelf.title(1) == await shelf.title(1) == "title 1"
    assert shelf.calls == 2


async def test_an_equal_call_reads_once() -> None:
    shelf = Shelf()
    with request_cache():
        assert await shelf.title(1) == await shelf.title(1) == "title 1"
    assert shelf.calls == 1


async def test_another_argument_method_or_object_reads_again() -> None:
    shelf, other = Shelf(), Shelf()
    with request_cache():
        assert await shelf.title(1) == "title 1"
        assert await shelf.title(2) == "title 2"
        assert await shelf.title(1, suffix="!") == "title 1!"
        assert await shelf.author(1) == "author 1"
        assert await other.title(1) == "title 1"
    assert (shelf.calls, other.calls) == (4, 1)


async def test_a_set_or_the_keys_of_a_dict_can_be_an_argument() -> None:
    shelf = Shelf()
    with request_cache():
        assert await shelf.last({1, 2}) == await shelf.last({2: "b", 1: "a"}.keys())  # type: ignore[arg-type]
    assert shelf.calls == 1


async def test_a_keyword_call_gives_the_same_result() -> None:
    shelf = Shelf()
    with request_cache():
        assert await shelf.title(1, "!") == await shelf.title(number=1, suffix="!") == "title 1!"


async def test_an_equal_list_argument_reads_once() -> None:
    shelf = Shelf()
    with request_cache():
        assert await shelf.last([1, 2]) == await shelf.last([1, 2]) == {1: "last 1", 2: "last 2"}
        assert await shelf.last(numbers=[1]) == await shelf.last(numbers=[1]) == {1: "last 1"}
    assert shelf.calls == 2


async def test_none_is_a_result() -> None:
    shelf = Shelf()
    with request_cache():
        await shelf.nothing()
        await shelf.nothing()
    assert shelf.calls == 1


async def test_an_exception_is_not_kept() -> None:
    shelf = Shelf()
    with request_cache():
        for _ in range(2):
            with pytest.raises(LookupError):
                await shelf.broken()
    assert shelf.calls == 2


async def test_each_call_gives_a_new_list_and_a_new_dict() -> None:
    shelf = Shelf()
    with request_cache():
        first = await shelf.titles()
        first.append("c")
        second = await shelf.titles()
        second.append("d")
        assert await shelf.titles() == ["a", "b"]

        found = await shelf.last([1])
        found[2] = "changed"
        again = await shelf.last([1])
        again[3] = "changed"
        assert await shelf.last([1]) == {1: "last 1"}
    assert shelf.calls == 2


async def test_forget_reads_empties_the_open_cache() -> None:
    shelf = Shelf()
    forget_reads()  # no open cache: nothing to do
    with request_cache():
        await shelf.title(1)
        forget_reads()
        await shelf.title(1)
        await shelf.title(1)
    assert shelf.calls == 2


async def test_two_requests_do_not_share() -> None:
    shelf = Shelf()
    both_open = asyncio.Barrier(2)

    async def request() -> None:
        with request_cache():
            await both_open.wait()
            await shelf.title(1)
            await both_open.wait()
            await shelf.title(1)

    await asyncio.gather(request(), request())
    assert shelf.calls == 2


async def test_a_task_that_outlives_the_request_reads() -> None:
    shelf = Shelf()
    ended = asyncio.Event()

    async def late() -> None:
        await ended.wait()
        await shelf.title(1)
        await shelf.title(1)

    with request_cache():
        await shelf.title(1)
        task = asyncio.create_task(late())
        await asyncio.sleep(0)  # the task starts in the block
    ended.set()
    await task
    assert shelf.calls == 3
