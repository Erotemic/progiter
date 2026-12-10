"""Integrated-kernel contracts; native cases are optional on pure installs."""
import copy
import gc
import io
import os
from pathlib import Path
import subprocess
import sys
import weakref

import pytest

from progiter import ProgIter, ProgressManager
from progiter import _kernel


@pytest.fixture(params=['python', 'native'])
def implementation(request, monkeypatch):
    if request.param == 'native':
        pytest.importorskip('progiter._native')
        monkeypatch.delenv('PROGITER_DISABLE_NATIVE', raising=False)
        monkeypatch.setattr(_kernel, '_NATIVE_MIN_ITEMS', 0)
        monkeypatch.setattr(_kernel, '_NATIVE_COLD_MIN_ITEMS', 0)
        monkeypatch.setattr(_kernel, '_native', _kernel._UNTRIED)
    else:
        monkeypatch.setenv('PROGITER_DISABLE_NATIVE', '1')
    return request.param


def check_hot(prog, implementation):
    assert type(prog._hot).__module__ == (
        'progiter._native' if implementation == 'native' else 'progiter._kernel')


class Clock:
    def __init__(self):
        self.now = 0.0
        self.calls = []

    def __call__(self):
        self.calls.append(self.now)
        return self.now


def trace(make, options, implementation):
    clock = Clock()
    events = []
    p = make(range(150), timer=clock, event_sink=events.append, task_id='trace',
             initial=5, **options)
    out = []
    for i in p:
        if i == 0:
            check_hot(p, implementation)
        out.append((i, p.n, p.freq, p._next_measure_idx, p.status))
        clock.now += 0.0001 if i < 70 or i > 110 else 1.0
        if i == 20:
            p.update(3)
        if i == 40:
            p.n -= 2
        if i == 60:
            p.total += 5
            p.refresh()
        if i == 100:
            p.update(0)
        assert p.snapshot(fresh=False).completed == p.n
    assert p.status == 'completed'
    assert type(p._hot) is _kernel.PythonState
    event_trace = [(e.event, e.snapshot.status, e.snapshot.completed,
                    e.snapshot.sample_elapsed, e.snapshot.elapsed, e.snapshot.rate,
                    e.snapshot.eta) for e in events]
    return out, clock.calls, event_trace


@pytest.mark.parametrize('backend', ['standalone', 'plain', 'silent', 'rich'])
@pytest.mark.parametrize('options', [{}, {'homogeneous': True}, {'adjust': False, 'freq': 8}])
def test_exact_integration_trace(backend, options, implementation, monkeypatch):
    def make(*args, **kw):
        stream = io.StringIO()
        if backend == 'standalone':
            return ProgIter(*args, stream=stream, mode='silent', **kw)
        if backend == 'rich':
            pytest.importorskip('rich')
        pm = ProgressManager(stream=stream, **{
            'plain': {'mode': 'log'}, 'silent': {'mode': 'silent'}, 'rich': {'mode': 'rich'},
        }[backend])
        return pm(*args, **kw)
    actual = trace(make, options, implementation)
    monkeypatch.setenv('PROGITER_DISABLE_NATIVE', '1')
    assert actual == trace(make, options, 'python')


def test_live_counts_and_retained_iterator(implementation):
    p = ProgIter(range(20), mode='silent')
    it = iter(p)
    assert next(it) == 0
    check_hot(p, implementation)
    assert p.n == 1
    p.update(5)
    assert it.send('ignored') == 1 and p.n == 7
    p.n = 2
    assert next(it) == 2 and p.n == 3
    with pytest.raises(RuntimeError, match='active iterator'):
        next(iter(p))
    p.close()
    assert list(it) == [] and p.status == 'closed' and p.n == 3
    assert type(p._hot) is _kernel.PythonState
    p.reset()
    assert list(p) == list(range(20)) and p.n == 20


@pytest.mark.parametrize('initial', [2**63 - 2, 2**80, -2**80])
def test_large_and_corrected_counts(implementation, initial):
    p = ProgIter(range(5), initial=initial, total=initial+5, mode='silent', adjust=False, freq=2)
    expected = initial
    for i in p:
        check_hot(p, implementation)
        expected += 1
        assert p.n == expected
        if i == 2:
            p.n = -(2**80)
            expected = p.n
        if i == 3:
            p.n = 5
            expected = 5
    assert p.n == expected


@pytest.mark.parametrize('exception,status', [(ValueError, 'failed'), (KeyboardInterrupt, 'cancelled'),
                                               (GeneratorExit, 'closed')])
def test_throw_and_cleanup(implementation, exception, status):
    p = ProgIter(range(5), mode='silent')
    it = iter(p)
    next(it)
    check_hot(p, implementation)
    with pytest.raises(exception):
        it.throw(exception('sentinel'))
    assert p.n == 1 and p.status == status
    assert type(p._hot) is _kernel.PythonState


def test_hook_stop_iteration(implementation):
    p = ProgIter(range(5), mode='silent', adjust=False, freq=1)
    def broken():
        raise StopIteration('hook')
    p._frequency_probe = broken
    with pytest.raises(RuntimeError, match='generator raised StopIteration') as info:
        list(p)
    assert isinstance(info.value.__cause__, StopIteration)
    assert p.n == 1 and p.status == 'failed'


def test_source_exception_and_iter_calls(implementation):
    class Source:
        calls = 0
        def __iter__(self):
            self.calls += 1
            return self
        def __next__(self):
            if self.calls == 2:
                self.calls += 1
                return 7
            raise ValueError('source')
    src = Source()
    p = ProgIter(src, mode='silent')
    it = iter(p)
    assert next(it) == 7
    check_hot(p, implementation)
    with pytest.raises(ValueError, match='source'):
        next(it)
    assert src.calls == 3 and p.status == 'failed' and p.n == 1


def test_gc_cycle_and_early_close(implementation):
    p = ProgIter(range(5), mode='silent')
    p.saved = iter(p)
    next(p.saved)
    check_hot(p, implementation)
    ref = weakref.ref(p)
    del p
    gc.collect()
    assert ref() is None


def test_copy_and_state_without_native_object(implementation):
    p = ProgIter(range(5), mode='silent', stream=io.StringIO())
    it = iter(p)
    next(it)
    check_hot(p, implementation)
    copied = copy.copy(p)
    state = p.__getstate__()
    restored = ProgIter.__new__(ProgIter)
    restored.__setstate__(state)
    for q in (copied, restored):
        assert type(q) is ProgIter
        assert type(q._hot) is _kernel.PythonState
        assert q.n == p.n
        q.n = 2
        assert p.n == 1
    it.close()
    p.reset()
    assert list(p) == list(range(5))
    state = p.__getstate__()
    assert '_hot' not in state and state['_iter_idx'] == 5
    q = ProgIter.__new__(ProgIter)
    q.__setstate__(state)
    assert q.n == 5 and q.finished
    q.reset()
    assert list(q) == list(range(5))


def test_custom_subclass_uses_attribute_protocol(implementation):
    class Custom(ProgIter):
        reads = 0
        @property
        def _iter_idx(self):
            self.reads += 1
            return super()._iter_idx
        @_iter_idx.setter
        def _iter_idx(self, value):
            ProgIter._iter_idx.fset(self, value)
    p = Custom(range(5), mode='silent')
    it = iter(p)
    next(it)
    assert type(p._hot) is _kernel.PythonState
    assert p.reads > 0
    assert list(it) == [1, 2, 3, 4] and p.n == 5


def test_native_load_is_lazy(tmp_path):
    root = Path(__file__).resolve().parents[1]
    code = '''
import sys, asyncio
from progiter import ProgIter
assert 'progiter._native' not in sys.modules
source = iter(range(5000))
assert iter(ProgIter(source, enabled=False)) is source
p = ProgIter(total=10000, mode='silent'); p.update(10000); p.close()
assert list(ProgIter(range(3), mode='silent')) == [0,1,2]
async def source():
    yield 1
async def main():
    async for _ in ProgIter(source(), mode='silent', total=10000): pass
asyncio.run(main())
assert 'progiter._native' not in sys.modules
assert list(ProgIter(iter([1]), mode='silent')) == [1]
assert list(ProgIter(range(10000), mode='silent')) == list(range(10000))
assert 'progiter._native' not in sys.modules
p = ProgIter(range(20000), mode='silent')
it = iter(p)
assert 'progiter._native' not in sys.modules
next(it)
assert (type(p._hot).__module__ == 'progiter._native') == ('progiter._native' in sys.modules)
it.close()
'''
    env = {k: v for k, v in os.environ.items() if not k.startswith('PROGITER_')}
    subprocess.run([sys.executable, '-I', '-c', 'import sys; sys.path.insert(0, sys.argv[1]);\n'
                    + code, str(root)], check=True, env=env, timeout=30, cwd=tmp_path)


def test_native_disabled_never_imports(monkeypatch):
    monkeypatch.setenv('PROGITER_DISABLE_NATIVE', 'yes')
    monkeypatch.setattr(_kernel, '_native', _kernel._UNTRIED)
    assert _kernel.native_kernel(100000, 0) is None
    assert _kernel._native is _kernel._UNTRIED


def test_private_kernel_invalid_initialization_and_reentry():
    native = pytest.importorskip('progiter._native')
    with pytest.raises(TypeError):
        native.Kernel(object(), iter([]), lambda: None)
    state = native.State(0, 1, False)
    k = native.Kernel(state, iter(range(3)), lambda: next(k))
    assert next(k) == 0
    with pytest.raises(ValueError, match='already executing'):
        next(k)
    assert list(k) == [] and state.count == 1


def test_cold_and_warm_kernel_selection(monkeypatch):
    monkeypatch.delenv('PROGITER_DISABLE_NATIVE', raising=False)
    monkeypatch.setattr(_kernel, '_native', _kernel._UNTRIED)
    assert _kernel.native_kernel(None, 0) is None
    assert _kernel.native_kernel(16383, 0) is None
    assert _kernel._native is _kernel._UNTRIED
    native = pytest.importorskip('progiter._native')
    monkeypatch.setattr(_kernel, '_native', native)
    assert _kernel.native_kernel(4095, 0) is None
    assert _kernel.native_kernel(4096, 0) is native
    assert _kernel.native_kernel(None, 0) is native
