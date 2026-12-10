"""M7c public API and context-free lifecycle contracts."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import inspect
from io import StringIO
import operator
import threading

import pytest

from progiter import ProgIter, ProgressManager
from progiter.concurrent import ProgressMapper


@pytest.fixture(autouse=True)
def clean_modes(monkeypatch):
    monkeypatch.delenv('PROGITER_MODE', raising=False)
    monkeypatch.delenv('PROGITER_DISABLE', raising=False)


def test_map_signatures():
    assert inspect.signature(ProgressManager).parameters['mode'].kind == inspect.Parameter.KEYWORD_ONLY
    for name in ['map', 'map_unordered']:
        sig = inspect.signature(getattr(ProgressMapper, name))
        assert list(sig.parameters) == ['self', 'function', 'iterable', 'iterables']
        assert sig.parameters['function'].kind == inspect.Parameter.POSITIONAL_ONLY
        assert sig.parameters['iterables'].kind == inspect.Parameter.VAR_POSITIONAL
    mapper = ProgressMapper(mode='silent')
    with pytest.raises(TypeError):
        mapper.map(abs, [1], max_workers=2)
    with pytest.raises(TypeError):
        mapper.map(abs)


@pytest.mark.parametrize('mode', ['silent', 'log', 'jsonl'])
def test_map_reuse_multi_source(mode):
    events = []
    stream = StringIO()
    mapper = ProgressMapper(max_workers=2, max_pending=2, mode=mode,
                            stream=stream, desc='Add', event_sink=events.append)
    assert list(mapper.map(operator.add, [1, 2, 3], [10, 20])) == [11, 22]
    assert events[-1].snapshot.total == 2
    assert events[-1].snapshot.completed == 2
    assert events[-1].snapshot.status == 'completed'
    assert list(mapper.map(operator.add, iter([4, 5]), (i for i in [10]))) == [14]
    assert events[-1].snapshot.total is None
    assert events[-1].snapshot.completed == 1
    assert events[-1].snapshot.status == 'completed'
    runs = [event.snapshot.run_id for event in events if event.event == 'start']
    assert len(runs) == 2 and runs[0] != runs[1]
    if mode == 'silent':
        assert stream.getvalue() == ''
    else:
        assert 'Add' in stream.getvalue()


def test_map_laziness_and_empty():
    events = []
    consumed = []
    def source():
        for i in range(10):
            consumed.append(i)
            yield i
    mapper = ProgressMapper(mode='silent', event_sink=events.append, max_pending=2)
    results = mapper.map(abs, source())
    assert consumed == events == []
    with closing(results):
        assert next(results) == 0
        assert 1 <= len(consumed) <= 2
    assert events[-1].snapshot.status == 'closed'
    assert list(mapper.map(operator.add, [], [1])) == []
    assert events[-1].snapshot.status == 'completed'
    assert events[-1].snapshot.completed == 0


def test_map_ordered_worker_failure():
    failed = threading.Event()
    events = []
    def worker(i):
        if i == 0:
            assert failed.wait(5)
            return 'first'
        failed.set()
        raise ValueError('later failure')
    mapper = ProgressMapper(mode='silent', max_workers=2, max_pending=2,
                            event_sink=events.append)
    with closing(mapper.map(worker, [0, 1])) as results:
        assert next(results) == 'first'
        with pytest.raises(ValueError, match='later failure'):
            next(results)
    assert events[-1].snapshot.completed == 1
    assert events[-1].snapshot.status == 'failed'


def test_map_ordered_source_failure():
    events = []
    def bad_source():
        yield 10
        yield 11
        raise LookupError('source error')
    mapper = ProgressMapper(mode='silent', max_workers=2, max_pending=8,
                            event_sink=events.append)
    with closing(mapper.map(operator.add, bad_source(), range(5))) as results:
        assert next(results) == 10
        assert next(results) == 12
        with pytest.raises(LookupError, match='source error'):
            next(results)
    assert events[-1].snapshot.status == 'failed'
    assert events[-1].snapshot.completed == 2


def test_map_unordered_and_borrowed_pool():
    release = threading.Event()
    def worker(i, j):
        if i == 0:
            assert release.wait(5)
        return i + j
    with ThreadPoolExecutor(2) as pool:
        mapper = ProgressMapper(executor=pool, mode='silent', max_pending=2)
        with closing(mapper.map_unordered(worker, [0, 1], [10, 20])) as results:
            try:
                assert next(results) == 21
            finally:
                release.set()
            assert list(results) == [10]
        assert pool.submit(abs, -9).result(timeout=5) == 9


def test_map_real_process_multiple_inputs():
    mapper = ProgressMapper(executor='process', max_workers=2, max_pending=2, mode='silent')
    assert list(mapper.map(operator.mul, [1, 2, 3], [4, 5])) == [4, 10]


def test_map_inaccurate_explicit_total():
    events = []
    mapper = ProgressMapper(total=999, mode='silent', event_sink=events.append)
    assert list(mapper.map(abs, [1, -2])) == [1, 2]
    assert events[-1].snapshot.total == 999
    assert events[-1].snapshot.completed == 2
    assert events[-1].snapshot.status == 'completed'


def test_map_supplied_manager():
    events = []
    pm = ProgressManager(mode='silent', event_sink=events.append, desc='Default')
    parent = pm(total=1, task_id='parent')
    parent.begin()
    mapper = ProgressMapper(manager=pm, parent=parent, desc='Child', max_workers=1)
    assert list(mapper.map(abs, [-3])) == [3]
    child = events[-1].snapshot
    assert child.desc == 'Child' and child.parent_id == 'parent'
    parent.update()
    parent.close()
    assert not pm.backend.prog_iters


class NoOutput(StringIO):
    def write(self, text):
        raise AssertionError('silent mode wrote output')
    def flush(self):
        raise AssertionError('silent mode flushed output')


def test_standalone_silent_mode():
    events = []
    p = ProgIter(range(3), mode='silent', stream=NoOutput(), event_sink=events.append)
    assert list(p) == [0, 1, 2]
    assert p.snapshot().completed == 3 and p.status == 'completed'
    assert [events[0].event, events[-1].event] == ['start', 'terminal']
    p = ProgIter(mode='silent', stream=NoOutput(), enabled=False)
    p.update()
    assert not p.started and p.n == 0


@pytest.mark.parametrize('kw', [dict(mode='silent'), dict(backend='none', measure=True),
                                 dict(backend='progiter', mode='silent'),
                                 dict(backend='none', mode='silent')])
def test_silent_manager_aliases(kw):
    events = []
    pm = ProgressManager(stream=NoOutput(), event_sink=events.append, **kw)
    pm.write('not shown')
    p = pm(range(3))
    assert list(p) == [0, 1, 2]
    assert p.mode == 'silent' and p.status == 'completed'
    assert not pm.backend.prog_iters
    assert events[-1].snapshot.completed == 3
    pm.update_info('not shown')


def test_mode_env_and_conflicts(monkeypatch):
    monkeypatch.setenv('PROGITER_MODE', 'silent')
    assert ProgIter().mode == 'silent'
    assert ProgressManager().progiter().mode == 'silent'
    assert ProgIter(mode='log').mode == 'log'
    with pytest.raises(ValueError, match='requires ProgressManager'):
        ProgIter(mode='rich')
    with pytest.raises(ValueError, match='conflicts'):
        ProgressManager(backend='progiter', mode='rich')
    with pytest.raises(ValueError, match='requires measurement'):
        ProgressManager(mode='silent', measure=False)
    monkeypatch.setenv('PROGITER_DISABLE', '1')
    assert not ProgressManager(mode='silent').progiter().enabled
    assert not ProgressManager(mode='rich').progiter().enabled


def test_silent_task_does_not_change_visible_task():
    stream = StringIO()
    pm = ProgressManager(mode='terminal', stream=stream)
    outer = pm(total=1)
    outer.begin()
    before = stream.getvalue()
    assert list(pm(range(3), mode='silent')) == [0, 1, 2]
    assert stream.getvalue() == before and outer.clearline
    outer.update()
    outer.close()


@pytest.mark.parametrize('mode', ['log', 'jsonl', 'silent', 'rich'])
def test_context_free_nested_and_repeated_manager(mode):
    if mode == 'rich':
        pytest.importorskip('rich')
    events = []
    stream = StringIO()
    pm = ProgressManager(mode=mode, stream=stream, event_sink=events.append)
    assert [x for group in pm([[1], [2, 3]]) for x in pm(group)] == [1, 2, 3]
    assert not pm.backend.prog_iters
    if mode == 'rich':
        assert not pm.backend._active
        old_display = pm.backend.rich_progress
    p = pm(range(2))
    assert list(p) == [0, 1] and p.status == 'completed'
    assert not pm.backend.prog_iters
    assert len([event for event in events if event.event == 'terminal']) == 4
    if mode == 'rich':
        assert not pm.backend._active and pm.backend.rich_progress is not old_display
        assert len(pm.backend.rich_progress.tasks) == 1
        pm.write('between runs')
        assert 'between runs' in stream.getvalue()
        assert not pm.backend._active


def test_context_free_manual_and_async():
    p = ProgIter(total=2, mode='silent')
    p.update(2)
    assert p.status == 'running'
    p.close()
    assert p.status == 'completed'
    async def run():
        async def source():
            yield 1
            yield 2
        pm = ProgressManager(mode='silent')
        p = pm(source())
        assert [x async for x in p] == [1, 2]
        assert p.status == 'completed' and not pm.backend.prog_iters
    asyncio.run(run())


def test_manager_common_defaults():
    pm = ProgressManager(mode='silent', desc='Default', total=10)
    p = pm()
    assert p.desc == 'Default' and p.total == 10
    p.close()
    p = pm(total=2, desc='Override')
    p.update(2)
    p.close()
    assert p.desc == 'Override' and p.total == 2
    assert p.status == 'completed'
