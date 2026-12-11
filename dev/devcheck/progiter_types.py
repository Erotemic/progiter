"""Static consumer fixture (Python 3.11+ checker; runtime supports 3.10).

Run: python -m mypy dev/devcheck/progiter_types.py
"""
from io import BytesIO
from typing import assert_type, AsyncIterator, Generator, Iterator
from progiter import ProgIter, ProgressManager, ProgressSnapshot, ProgressEvent, ProgressUpdates, ProgressStream
from progiter.manager import ManagedProgIter
from progiter.concurrent import ProgressMapper


def consumer() -> None:
    task = ProgIter(['a', 'b'])
    assert_type(task, ProgIter[str])
    assert_type(iter(task), Iterator[str])
    assert_type(task.snapshot(), ProgressSnapshot)
    assert_type(task.total, int | None)
    with task as running:
        assert_type(running, ProgIter[str])
        for item in running:
            assert_type(item, str)
    with ProgressManager(backend='none', measure=True) as pm:
        assert_type(pm, ProgressManager)
        assert_type(pm.progiter([1]), ManagedProgIter[int])
        assert_type(pm.new(['a']), ManagedProgIter[str])
        assert_type(pm([1.0]), ManagedProgIter[float])
        with pm.progiter([True]) as managed:
            assert_type(managed, ManagedProgIter[bool])
            assert_type(managed.begin(), ManagedProgIter[bool])
            assert_type(iter(managed), Iterator[bool])
    # A manual task has no item type to infer.
    with ProgIter[object](total=3) as manual:
        manual.update(3)

    events: list[ProgressEvent] = []
    with ProgressManager(backend='none', measure=True, event_sink=events.append) as pm:
        with pm(total=1) as prog:
            prog.update()
    assert_type(events[0].snapshot, ProgressSnapshot)


async def async_consumer() -> None:
    async def source() -> AsyncIterator[int]:
        yield 1
    task = ProgIter(source())
    assert_type(task, ProgIter[int])
    assert_type(aiter(task), AsyncIterator[int])
    async with ProgressManager(backend='none', measure=True) as pm:
        async with pm(source()) as managed:
            assert_type(managed, ManagedProgIter[int])
            async for item in managed:
                assert_type(item, int)
    with ProgressManager(backend='none', measure=True) as pm:
        assert_type(pm.map(str, [1, 2]), Iterator[str])


def manual_adapters() -> None:
    with ProgIter[object](total=3) as task:
        with task.collect_updates() as updates:
            assert_type(updates, ProgressUpdates)
            updates.update(1)
            assert_type(updates.drain(), int)
        with BytesIO(b'ab') as raw:
            stream = task.wrap_stream(raw)
            assert_type(stream, ProgressStream[bytes])
            assert_type(stream.read(), bytes | None)


def mapper_consumer() -> None:
    mapper = ProgressMapper(mode='silent')
    assert_type(mapper.map(str, [1, 2]), Generator[str, None, None])
    def combine(a: int, b: int) -> int:
        return a + b
    assert_type(mapper.map(combine, [1], [2]), Generator[int, None, None])
    assert_type(mapper.map_unordered(combine, [1], [2]), Generator[int, None, None])
