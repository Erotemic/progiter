"""The backend changes presentation, not the progress contract."""
from io import StringIO
import builtins
import pytest

from progiter import ProgIter, ProgressManager


class Clock:
    def __init__(self):
        self.now = 0.0
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.now


@pytest.fixture(params=['standalone', 'progiter', 'rich', 'silent', 'log'])
def factory(request):
    backend = request.param
    if backend == 'rich':
        pytest.importorskip('rich')
    stream = StringIO()
    if backend == 'standalone':
        def make(**kwargs):
            return ProgIter(stream=stream, **kwargs)
        yield make, stream, None
    else:
        kwargs = {'measure': True} if backend == 'silent' else {}
        if backend == 'log':
            kwargs['mode'] = 'log'
        pm = ProgressManager(backend={'silent': 'none', 'log': 'progiter'}.get(backend, backend),
                             stream=stream, **kwargs)
        try:
            yield pm.progiter, stream, pm
        finally:
            pm.stop()


def test_manual_contract(factory):
    make, stream, pm = factory
    clock = Clock()
    prog = make(total=10, initial=2, timer=clock, adjust=False, time_thresh=0)
    assert isinstance(prog, ProgIter)
    assert prog.status == 'created' and prog.n == 2
    with prog as active:
        assert active is prog
        clock.now = 2
        prog.update(4)
        assert prog.begin() is prog
        assert prog.n == 6
        snap = prog._snapshot()
        assert (snap.status, snap.completed, snap.rate, snap.elapsed, snap.eta) == ('running', 6, 2, 2, 2)
        clock.now = 4
        prog.step(4)
        assert snap.completed == 6  # Immutable old sample.
        assert prog.status == 'running'
    assert prog.status == 'completed' and prog.n == 10
    assert prog._snapshot().eta == 0
    if pm is not None:
        assert prog not in pm.backend.prog_iters
    with pytest.raises(RuntimeError, match='reset'):
        prog.update()
    prog.reset(total=3)
    assert prog.status == 'created' and prog.n == 2
    prog.update()
    prog.close()
    assert prog.status == 'completed'
    if pm is not None:
        assert prog not in pm.backend.prog_iters
        if pm.backend_key == 'none':
            assert stream.getvalue() == ''


@pytest.mark.parametrize('outcome', ['closed', 'failed', 'cancelled', 'completed'])
def test_iterable_contract(factory, outcome):
    make, _, _ = factory
    prog = make(iterable=(i for i in range(3)), total=6, initial=1)
    iterator = iter(prog)
    assert next(iterator) == 0 and prog.n == 2
    if outcome == 'completed':
        prog.update(2)
        assert list(iterator) == [1, 2]
        assert prog.n == 6
    elif outcome == 'closed':
        iterator.close()
        assert prog.n == 2
    else:
        error = KeyboardInterrupt if outcome == 'cancelled' else ValueError
        with pytest.raises(error):
            with prog:
                raise error('application')
        assert list(iterator) == []
        assert prog.n == 2
    assert prog.status == outcome
    assert prog.finished
    if outcome != 'completed':
        assert prog._snapshot().eta is None


def test_source_failure(factory):
    make, _, _ = factory
    def source():
        yield 'one'
        raise LookupError('source')
    p = make(iterable=source())
    with pytest.raises(LookupError, match='source'):
        list(p)
    assert (p.status, p.n) == ('failed', 1)


def test_dynamic_total_aliases_and_postfix(factory):
    make, _, _ = factory
    clock = Clock()
    p = make(length=5, label='original', start=1, timer=clock, miniters=1,
             mininterval=0)
    p.begin()
    clock.now = 2
    p.update(2)
    p.total = 10
    p.set_description('new', refresh=False)
    p.set_postfix(errors=2, cached=3)
    snap = p._snapshot()
    assert (snap.desc, snap.total, snap.completed, snap.rate, snap.eta) == ('new', 10, 3, 1, 7)
    assert p.extra == 'cached=3, errors=2'
    p.total = None
    p.refresh()
    assert p._snapshot().total is None and p._snapshot().eta is None
    p.total = 2
    p.refresh()
    assert p._snapshot().eta == 0
    p.close()


def test_disabled_contract(factory):
    make, stream, pm = factory
    clock = Clock()
    p = make(iterable=range(4), enabled=False, verbose=1, timer=clock)
    assert p.disable and type(iter(p)) is type(iter(range(4)))
    assert list(p) == list(range(4))
    p.update(2)
    p.begin()
    p.refresh()
    p.close()
    assert p.status == 'created' and p.n == 0
    assert clock.calls == 0 and stream.getvalue() == ''
    if pm is not None:
        assert p not in pm.backend.prog_iters


def test_manager_cleanup(factory):
    make, _, pm = factory
    if pm is None:
        pytest.skip('standalone has no manager')
    with pytest.raises(ValueError, match='application'):
        with pm:
            first = make(total=10)
            second = make(total=20)
            first.update(1)
            second.update(2)
            raise ValueError('application')
    assert first.status == second.status == 'failed'
    assert first.n == 1 and second.n == 2
    assert not pm.backend.prog_iters


def test_disabled_manager_never_imports_rich(monkeypatch):
    real_import = builtins.__import__
    def guarded_import(name, *args, **kwargs):
        if name == 'rich' or name.startswith('rich.'):
            raise AssertionError('disabled manager must not import Rich')
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', guarded_import)
    for backend in ['auto', 'rich', 'progiter', 'none']:
        pm = ProgressManager(backend=backend, enabled=False, measure=True)
        p = pm(range(3), enabled=True)
        assert pm.backend_key == 'none' and p.disable
        assert list(p) == [0, 1, 2] and p.n == 0
        assert not pm.backend.prog_iters


@pytest.mark.parametrize('backend', ['progiter', 'rich', 'none'])
@pytest.mark.parametrize('policy', ['manual', 'eager', 'throttle'])
def test_managed_refresh_policy(backend, policy, monkeypatch):
    if backend == 'rich':
        pytest.importorskip('rich')
    pm = ProgressManager(backend=backend, stream=StringIO(),
                         **({'measure': True} if backend == 'none' else {}))
    p = pm(range(3), refresh_policy=policy, time_thresh=100, freq=100, adjust=False)
    samples = []
    orig = p._render_message
    def render():
        samples.append(p._snapshot())
        orig()
    monkeypatch.setattr(p, '_render_message', render)
    try:
        p.begin()
        iterator = iter(p)
        next(iterator)
        next(iterator)
        if policy == 'eager':
            assert [s.completed for s in samples] == [0, 1]
        else:
            assert [s.completed for s in samples] == [0]
        p.refresh()
        assert samples[-1].completed == 2
        list(iterator)
        assert p.n == 3 and p.finished
        # The final sample may be elided for the plain renderer if the line
        # already conveys the final count. Rich always publishes terminal state.
        assert samples[-1].completed == 3
        if backend == 'rich':
            assert samples[-1].status == 'completed'
    finally:
        pm.stop()


def test_rich_row_is_snapshot_projection():
    pytest.importorskip('rich')
    stream = StringIO()
    clock = Clock()
    pm = ProgressManager(backend='rich', stream=stream)
    with pm:
        p = pm(total=10, timer=clock, refresh_policy='manual')
        assert p.task_id is None
        p.begin()
        clock.now = 3
        p.update(3)
        row = pm.backend.rich_progress.tasks[0]
        assert row.completed == 0 and p.n == 3
        p.refresh()
        assert row.completed == 3
        assert row.fields['progiter_snapshot'] == p._snapshot()
        p.total = None
        p.refresh()
        row, = pm.backend.rich_progress.tasks
        assert row.total is None and row.completed == 3
        p.total = 10
        p.close()
        assert row.fields['progiter_snapshot'].status == 'closed'
        assert row.fields['progiter_snapshot'].eta is None
    assert 'closed' in stream.getvalue()


@pytest.mark.parametrize('policy', ['complete', 'keep'])
@pytest.mark.parametrize('outcome', ['completed', 'closed'])
def test_rich_unknown_total_projection(policy, outcome):
    pytest.importorskip('rich')
    pm = ProgressManager(backend='rich', stream=StringIO())
    p = pm((i for i in range(3)), unknown_total_policy=policy)
    it = iter(p)
    next(it)
    if outcome == 'completed':
        list(it)
    else:
        it.close()
    row, = pm.backend.rich_progress.tasks
    assert p.total is None and p.status == outcome
    assert row.fields['progiter_snapshot'] == p._snapshot()
    assert row.total == (3 if policy == 'complete' and outcome == 'completed' else None)
    assert not pm.backend._active


def test_rich_multiple_implicit_tasks_and_transient_reset():
    pytest.importorskip('rich')
    pm = ProgressManager(backend='rich', stream=StringIO())
    first = pm(total=1, transient=True)
    second = pm(total=2)
    assert not pm.backend._active
    first.update()
    second.update()
    first.close()
    assert pm.backend._active
    assert first.task_id is None
    second.update()
    second.close()
    assert not pm.backend._active
    first.reset()
    first.update()
    first.close()
    assert first.status == 'completed' and not pm.backend._active


def test_manager_normal_stop_and_reset(factory):
    make, _, pm = factory
    if pm is None:
        pytest.skip('standalone has no manager')
    with pm:
        p = make(total=5)
        p.update(2)
        unstarted = make(total=10)
    assert (p.status, p.n) == ('closed', 2)
    assert unstarted.status == 'closed' and not unstarted.started
    assert not pm.backend.prog_iters
    p.reset(total=1)
    with pm:
        p.update()
    assert p.status == 'completed'


def test_render_cleanup_preserves_application_exception(factory, monkeypatch):
    make, _, pm = factory
    p = make(total=3)
    def broken_render():
        raise OSError('renderer')
    with pytest.raises(ValueError, match='application'):
        with p:
            p.update()
            monkeypatch.setattr(p, '_render_message', broken_render)
            raise ValueError('application')
    assert p.status == 'failed' and p.n == 1
    if pm is not None:
        assert not pm.backend.prog_iters
        assert not pm.backend._active


def test_direct_rich_constructor_positional_compatibility():
    pytest.importorskip('rich')
    from progiter.manager import RichProgIter
    stream = StringIO()
    p = RichProgIter(range(2), 'direct', 4, 1, 2, 64, False, False,
                     0, True, False, True, None, stream)
    assert list(p) == [0, 1]
    assert p.n == 4 and p.status == 'completed'
    assert 'completed' in stream.getvalue()
