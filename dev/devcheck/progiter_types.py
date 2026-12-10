"""Static consumer fixture (Python 3.11+ checker; runtime supports 3.10).

Run: python -m mypy dev/devcheck/progiter_types.py
"""
from typing import assert_type, Iterator
from progiter import ProgIter, ProgressManager, ProgressSnapshot, ProgressEvent
from progiter.manager import ManagedProgIter


def consumer() -> None:
    task = ProgIter(['a', 'b'])
    assert_type(task, ProgIter[str])
    assert_type(iter(task), Iterator[str])
    assert_type(task.snapshot(), ProgressSnapshot)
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
            assert_type(iter(managed), Iterator[bool])
    # A manual task has no item type to infer.
    with ProgIter[object](total=3) as manual:
        manual.update(3)

    events: list[ProgressEvent] = []
    with ProgressManager(backend='none', measure=True, event_sink=events.append) as pm:
        with pm(total=1) as prog:
            prog.update()
    assert_type(events[0].snapshot, ProgressSnapshot)
