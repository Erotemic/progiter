"""Owner-driven async and executor composition contracts (M7)."""
import asyncio
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
from contextlib import aclosing, closing
from io import StringIO
import json
import multiprocessing
import operator
import os
import threading
from typing import get_type_hints

import pytest

from progiter import ProgIter, ProgressManager


async def async_source(n):
    for i in range(n):
        await asyncio.sleep(0)
        yield i


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in list(os.environ):
        if name.startswith('PROGITER_'):
            monkeypatch.delenv(name)


@pytest.mark.parametrize('backend', ['standalone', 'progiter', 'none', 'rich'])
def test_async_iteration_backend_parity(backend):
    async def main():
        events = []
        kw = dict(event_sink=events.append, stream=StringIO())
        if backend == 'standalone':
            prog = ProgIter(async_source(4), **kw)
            async with prog:
                assert [i async for i in prog] == list(range(4))
        else:
            if backend == 'rich':
                pytest.importorskip('rich')
            manager_kw = dict(measure=True) if backend == 'none' else {}
            async with ProgressManager(backend=backend, **manager_kw, **kw) as pm:
                prog = pm(async_source(4))
                assert [i async for i in prog] == list(range(4))
        assert prog.status == 'completed'
        assert prog.n == 4 and prog.total is None
        assert events[0].event == 'start'
        assert events[-1].snapshot.counting == 'yield'
        assert events[-1].snapshot.status == 'completed'
    asyncio.run(main())


def test_async_disabled_passthrough():
    async def main():
        source = async_source(3)
        p = ProgIter(source, enabled=False)
        assert aiter(p) is source
        assert [i async for i in p] == [0, 1, 2]
        assert p.n == 0 and p.status == 'created'
    asyncio.run(main())


def test_async_early_close_and_source_ownership():
    async def main():
        source = async_source(4)
        p = ProgIter(source, mode='log', stream=StringIO())
        async with aclosing(aiter(p)) as iterator:
            assert await anext(iterator) == 0
            assert p.n == 1
            with pytest.raises(RuntimeError, match='active iterator'):
                await anext(aiter(p))
            with pytest.raises(RuntimeError, match='active iterator'):
                p.reset()
        assert p.status == 'closed'
        # The wrapper does not own or close arbitrary user resources.
        assert await anext(source) == 1
        await source.aclose()
        p.reset()
        assert p.status == 'created'
    asyncio.run(main())


def test_async_source_failure():
    async def source():
        yield 0
        raise LookupError('source failed')

    async def main():
        p = ProgIter(source(), stream=StringIO())
        with pytest.raises(LookupError, match='source failed'):
            async for _ in p:
                pass
        assert p.status == 'failed' and p.n == 1
    asyncio.run(main())


@pytest.mark.parametrize('body_error', [ValueError, asyncio.CancelledError])
def test_async_body_exception(body_error):
    async def main():
        source = async_source(4)
        p = ProgIter(source, stream=StringIO())
        iterator = aiter(p)
        try:
            with pytest.raises(body_error):
                async with p:
                    assert await anext(iterator) == 0
                    raise body_error('body')
            assert p.status == ('cancelled' if body_error is asyncio.CancelledError else 'failed')
            assert p.n == 1
        finally:
            await iterator.aclose()
            await source.aclose()
    asyncio.run(main())


def test_async_actual_task_cancellation_while_waiting():
    async def main():
        entered = asyncio.Event()
        blocker = asyncio.Event()

        async def source():
            entered.set()
            await blocker.wait()
            yield 1

        p = ProgIter(source(), stream=StringIO())

        async def consume():
            async for _ in p:
                pass

        task = asyncio.create_task(consume())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert p.status == 'cancelled' and p.n == 0
    asyncio.run(main())


def test_never_entered_source_not_completed():
    async def main():
        source = async_source(1)
        p = ProgIter(source, stream=StringIO())
        async with p:
            pass
        assert p.status == 'closed'
        await source.aclose()
    asyncio.run(main())
    p = ProgIter(iter([1]), stream=StringIO())
    with p:
        pass
    assert p.status == 'closed'


def silent(**kw):
    return ProgressManager(backend='none', measure=True, **kw)


def test_executor_signature():
    assert get_type_hints(ProgressManager.map)['return'] is not None


def test_executor_threads_owner_only():
    owner = threading.get_ident()
    events = []
    ids = []

    def work(i):
        return i * i, threading.get_ident()

    def sink(event):
        ids.append(threading.get_ident())
        events.append(event)

    with silent(event_sink=sink) as pm:
        values = list(pm.map(work, range(20), max_workers=3, max_pending=4))
    assert [v for v, _ in values] == [i * i for i in range(20)]
    assert all(worker != owner for _, worker in values)
    assert set(ids) == {owner}
    snap = events[-1].snapshot
    assert snap.completed == snap.total == 20 and snap.status == 'completed'
    assert snap.counting == 'manual'


def test_executor_laziness_and_bounded_consumption():
    consumed = []
    events = []

    def source():
        for i in range(100):
            consumed.append(i)
            yield i

    with silent(event_sink=events.append) as pm:
        with closing(pm.map(abs, source(), max_workers=2, max_pending=3)) as results:
            assert consumed == [] and events == []
            assert next(results) == 0
            assert len(consumed) <= 3
            for n in range(1, 10):
                assert next(results) == n
                assert len(consumed) <= n + 3
    snap = events[-1].snapshot
    assert snap.status == 'closed' and snap.total is None
    assert 10 <= snap.completed <= 12


def test_executor_ordered_buffer_is_bounded():
    release = threading.Event()
    completed = threading.Event()
    seen = []
    events = []

    def source():
        for i in range(10):
            seen.append(i)
            yield i

    def work(i):
        if i == 0:
            assert release.wait(5)
        return i

    def sink(event):
        events.append(event)
        if event.snapshot.completed >= 2:
            completed.set()

    with ThreadPoolExecutor(1) as consumer:
        def consume():
            with silent(event_sink=sink, time_thresh=0) as pm:
                return list(pm.map(work, source(), max_workers=3, max_pending=3))
        future = consumer.submit(consume)
        try:
            assert completed.wait(5)
            assert seen == [0, 1, 2]
        finally:
            release.set()
        assert future.result(timeout=5) == list(range(10))
    assert events[-1].snapshot.completed == 10


def test_executor_unordered_yields_available_result():
    release = threading.Event()

    def work(i):
        if i == 0:
            assert release.wait(5)
        return i

    with silent() as pm:
        with closing(pm.map(work, [0, 1], ordered=False, max_workers=2,
                            max_pending=2)) as results:
            try:
                assert next(results) == 1
            finally:
                release.set()
            assert list(results) == [0]


def test_executor_worker_failure_and_borrowed_pool():
    events = []

    def work(i):
        if i == 2:
            raise ValueError('worker failed')
        return i

    with ThreadPoolExecutor(1) as pool:
        with silent(event_sink=events.append) as pm:
            with pytest.raises(ValueError, match='worker failed'):
                list(pm.map(work, range(5), executor=pool, max_pending=1))
        assert pool.submit(abs, -10).result(timeout=5) == 10
    assert events[-1].snapshot.status == 'failed'
    assert events[-1].snapshot.completed == 2


def test_executor_source_failure():
    events = []

    def source():
        yield 1
        raise RuntimeError('source failed')

    with silent(event_sink=events.append) as pm:
        with pytest.raises(RuntimeError, match='source failed'):
            list(pm.map(abs, source(), max_pending=1))
    assert events[-1].snapshot.status == 'failed'
    assert events[-1].snapshot.completed == 1


@pytest.mark.parametrize('borrowed', [False, True])
def test_executor_real_process_pool(borrowed):
    events = []
    # Both paths exercise spawn and picklability.
    if borrowed:
        pool = ProcessPoolExecutor(2, mp_context=multiprocessing.get_context('spawn'))
        kw = dict(executor=pool)
    else:
        pool = None
        kw = dict(executor='process', max_workers=2)
    try:
        with silent(event_sink=events.append) as pm:
            assert list(pm.map(operator.neg, range(5), max_pending=2, **kw)) == [0, -1, -2, -3, -4]
        if pool is not None:
            assert pool.submit(abs, -2).result(timeout=10) == 2
    finally:
        if pool is not None:
            pool.shutdown()
    assert events[-1].snapshot.completed == 5
    assert events[-1].snapshot.status == 'completed'


def test_executor_empty_and_disabled():
    events = []
    with silent(event_sink=events.append) as pm:
        assert list(pm.map(abs, [], max_pending=2)) == []
    assert events[-1].snapshot.status == 'completed'
    assert events[-1].snapshot.completed == 0
    with ProgressManager(enabled=False, event_sink=events.append) as pm:
        assert list(pm.map(abs, [-1, -2])) == [1, 2]
    assert len(events) == 2


@pytest.mark.parametrize('kw', [{'max_pending': 0}, {'max_pending': True}, {'executor': 'magic'}, {'poll_interval': 0}, {'poll_interval': float('nan')}])
def test_executor_invalid_configuration(kw):
    with silent() as pm:
        with pytest.raises(ValueError):
            list(pm.map(abs, [1], **kw))


@pytest.mark.parametrize('backend', ['progiter', 'none', 'rich'])
def test_same_manager_nested_scope(backend):
    if backend == 'rich':
        pytest.importorskip('rich')
    kw = dict(measure=True) if backend == 'none' else {}
    pm = ProgressManager(backend=backend, stream=StringIO(), **kw)
    with pm:
        with pm(total=2) as p:
            p.update()
            with pm:
                assert list(pm(range(2))) == [0, 1]
            assert p.status == 'running'
            p.update()
        assert p.status == 'completed'
        if backend == 'rich':
            assert pm.backend._active
    if backend == 'rich':
        assert not pm.backend._active


@pytest.mark.parametrize('mode', ['legacy', 'log', 'jsonl'])
def test_manager_write(mode):
    stream = StringIO()
    with ProgressManager(mode=mode, stream=stream) as pm:
        with pm(total=2) as p:
            p.update()
            pm.write('hello world')
            p.update()
    if mode == 'jsonl':
        records = [json.loads(line) for line in stream.getvalue().splitlines()]
        assert records[0]['event'] == 'start'
        assert any(r['event'] == 'info' and r['message'] == 'hello world' for r in records)
        assert records[-1]['status'] == 'completed'
    else:
        assert any(line.endswith('hello world') for line in stream.getvalue().splitlines())


def test_manager_write_task_jsonl_override():
    stream = StringIO()
    with ProgressManager(backend='progiter', stream=stream) as pm:
        with pm(total=1, mode='jsonl') as p:
            pm.write('hello\nworld')
            p.update()
    records = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert records[1]['message'] == 'hello\nworld'


def test_manager_write_rich_and_silent():
    pytest.importorskip('rich')
    stream = StringIO()
    with ProgressManager(backend='rich', stream=stream) as pm:
        with pm(total=1) as p:
            pm.write('literal [blue] text')
            p.update()
    assert 'literal [blue] text' in stream.getvalue()
    stream = StringIO()
    with silent(stream=stream) as pm:
        pm.write('not shown')
    assert stream.getvalue() == ''


def test_executor_idle_polling_on_owner():
    release = threading.Event()
    owner = threading.get_ident()
    observed = []

    def work(i):
        assert release.wait(5)
        return i

    def sink(event):
        assert threading.get_ident() == owner
        if event.event == 'progress' and event.snapshot.completed == 0:
            observed.append(event.snapshot)
            release.set()

    with silent(event_sink=sink, time_thresh=0) as pm:
        assert list(pm.map(work, [1], max_workers=1, poll_interval=0.01)) == [1]
    assert observed and observed[0].elapsed > 0


def test_map_scope_termination_stops_retained_iterator():
    events = []
    with silent(event_sink=events.append) as pm:
        results = pm.map(abs, range(10), max_pending=2)
        assert next(results) == 0
    assert events[-1].snapshot.status == 'closed'
    assert list(results) == []


def test_borrowed_pool_early_close_cancels_queued_work():
    started = threading.Event()
    release = threading.Event()
    calls = []

    def work(i):
        calls.append(i)
        if i == 1:
            started.set()
            assert release.wait(5)
        return i

    with ThreadPoolExecutor(1) as pool:
        try:
            with silent() as pm:
                with closing(pm.map(work, range(5), executor=pool, max_pending=4)) as results:
                    assert next(results) == 0
                    assert started.wait(5)
        finally:
            release.set()
        assert pool.submit(abs, -3).result(timeout=5) == 3
    assert calls == [0, 1]


def test_ordered_map_observes_failure_before_blocked_first_result():
    release = threading.Event()
    events = []

    def work(i):
        if i == 0:
            assert release.wait(5)
            return i
        raise LookupError('later worker failed')

    with ThreadPoolExecutor(2) as pool:
        try:
            with silent(event_sink=events.append) as pm:
                with pytest.raises(LookupError, match='later worker failed'):
                    next(pm.map(work, range(2), executor=pool, max_pending=2))
            assert events[-1].snapshot.status == 'failed'
            assert events[-1].snapshot.completed == 0
        finally:
            release.set()
