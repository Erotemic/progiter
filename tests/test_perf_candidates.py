"""Compare the research candidates to production; not a performance gate.

Native tests run when the developer-built _progiter_probe is on PYTHONPATH.
No compiler or native module is required by normal package tests.
"""
import gc
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from io import StringIO
import weakref

import pytest
from progiter import ProgIter


DEV = Path(__file__).resolve().parents[1] / 'dev' / 'benchmarks'


def load_dev(name):
    path = DEV / (name + '.py')
    if not path.is_file():
        pytest.skip('developer sources not present')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(params=['private_slots', 'slots', 'native_attrs', 'native_slots', 'native_ints'])
def candidate(request):
    native = None
    if request.param.startswith('native_'):
        native = pytest.importorskip('_progiter_probe')
    return load_dev('iteration_candidates').candidates(ProgIter, native)[request.param]


class Clock:
    def __init__(self):
        self.now = 0.0
        self.calls = []

    def __call__(self):
        self.calls.append(self.now)
        return self.now


def capture(cls, options):
    clock = Clock()
    events = []
    prog = cls(range(200), timer=clock, mode='silent', event_sink=events.append,
               task_id='task', time_thresh=2, initial=10, **options)
    trace = []
    for i in prog:
        trace.append((i, prog.n, prog.freq, prog._next_measure_idx, prog.status))
        clock.now += 0.00001 if i < 60 or i >= 100 else 1.0
        if i == 30:
            prog.update(4)
        if i == 40:
            prog.n -= 3
        if i == 70:
            prog.total += 10
            prog.refresh()
        if i == 110:
            prog.update(0)
        assert prog.snapshot(fresh=False).completed == prog.n
    trace.append((prog.n, prog.status, prog.finished, prog._source_exhausted))
    def normalize(e):
        s = e.snapshot
        return (e.event, s.status, s.completed, s.total, s.elapsed, s.rate,
                s.eta, s.sampled_count, s.sample_elapsed)
    return trace, clock.calls, list(map(normalize, events))


@pytest.mark.parametrize('options', [{}, {'homogeneous': True},
                                    {'adjust': False, 'freq': 8},
                                    {'homogeneous': False}])
def test_exact_trace_parity(candidate, options):
    assert capture(candidate, options) == capture(ProgIter, options)


def test_retained_iterator_close_reset_and_send(candidate):
    prog = candidate(range(10), mode='silent')
    it = iter(prog)
    assert next(it) == 0
    assert prog.n == 1
    assert it.send('ignored') == 1
    assert prog.n == 2
    with pytest.raises(RuntimeError, match='active iterator'):
        next(iter(prog))
    prog.close()
    assert list(it) == []
    assert prog.status == 'closed' and prog.n == 2
    prog.reset()
    assert list(prog) == list(range(10))
    assert prog.n == 10 and prog.status == 'completed'


def test_throw_and_source_error(candidate):
    prog = candidate(range(10), mode='silent')
    it = iter(prog)
    next(it)
    with pytest.raises(LookupError, match='body'):
        it.throw(LookupError('body'))
    assert prog.n == 1 and prog.status == 'failed'
    def source():
        yield 'item'
        raise ValueError('source')
    prog = candidate(source(), mode='silent')
    with pytest.raises(ValueError, match='source'):
        list(prog)
    assert prog.n == 1 and prog.status == 'failed'


def test_probe_error_not_exhaustion(candidate):
    class Broken(candidate):
        def _frequency_probe(self):
            raise StopIteration('hook')
    prog = Broken(range(5), mode='silent', adjust=False, freq=1)
    with pytest.raises(RuntimeError, match='generator raised StopIteration') as info:
        list(prog)
    assert isinstance(info.value.__cause__, StopIteration)
    assert prog.n == 1 and prog.status == 'failed'


def test_early_close_and_cycle_collection(candidate):
    prog = candidate(range(5), mode='silent')
    it = iter(prog)
    next(it)
    it.close()
    assert prog.status == 'closed' and prog.n == 1
    # A caller can hold an iterator on its task. A native bridge must expose
    # its references to GC; this cycle must not keep the task alive.
    prog.reset()
    prog.retained = iter(prog)
    next(prog.retained)
    ref = weakref.ref(prog)
    del prog, it
    gc.collect()
    assert ref() is None


def test_disabled_is_direct(candidate):
    source = iter(range(4))
    prog = candidate(source, enabled=False)
    assert iter(prog) is source
    assert list(prog) == [0, 1, 2, 3]
    assert prog.n == 0 and not prog.started


def test_source_iter_protocol_parity(candidate):
    def collect(cls):
        class Source:
            def __init__(self):
                self.calls = 0
                self.source = iter(range(3))
            def __iter__(self):
                self.calls += 1
                return self
            def __next__(self):
                return next(self.source)
        source = Source()
        p = cls(source, mode='silent')
        assert list(p) == [0, 1, 2]
        return source.calls
    assert collect(candidate) == collect(ProgIter)


def test_benchmark_summary_paired():
    module = load_dev('bench_perf')
    result = module.summarize({'bare': [2, 100, 3], 'test': [10, 104, 4]})
    # median paired differences: median(8,4,1) == 4, not 10 - 3 == 7.
    assert result['test']['paired_overhead_ns_per_item']['median'] == 4
    assert result['test']['ns_per_item']['median'] == 10



@pytest.mark.parametrize('implementation, supports_adaptive, expected', [
    ('CPython', True, True),
    ('CPython', False, False),
    ('PyPy', True, False),
    ('PyPy', False, False),
])
def test_benchmark_bytecode_portability(monkeypatch, implementation,
                                        supports_adaptive, expected):
    from types import SimpleNamespace
    module = load_dev('bench_perf')
    calls = []
    op = SimpleNamespace(offset=0, opname='RETURN_VALUE', argrepr='')

    def get_instructions_with_adaptive(func, *, adaptive=False):
        assert func is ProgIter._iterate
        if implementation == 'PyPy' and adaptive:
            raise AttributeError("'code' object has no attribute '_co_code_adaptive'")
        calls.append(adaptive)
        return iter([op])

    def get_instructions_without_adaptive(func):
        assert func is ProgIter._iterate
        calls.append(False)
        return iter([op])

    get_instructions = (get_instructions_with_adaptive if supports_adaptive
                        else get_instructions_without_adaptive)
    monkeypatch.setattr(module, 'platform', SimpleNamespace(
        python_implementation=lambda: implementation))
    monkeypatch.setattr(module, 'dis', SimpleNamespace(
        get_instructions=get_instructions))
    assert module.bytecode(ProgIter) == [
        {'offset': 0, 'op': 'RETURN_VALUE', 'arg': ''}]
    assert calls == [expected]


def test_benchmark_cli_smoke(tmp_path):
    import json
    path = tmp_path / 'perf.json'
    env = {k: v for k, v in os.environ.items() if not k.startswith('PROGITER_')}
    script = DEV / 'bench_perf.py'
    if not script.is_file():
        pytest.skip('developer sources not present')
    result = subprocess.run([sys.executable, str(script), 'run', '--items', '100', '--repeat', '2',
                             '--warmup', '1', '--body', 'empty', '--case', 'progiter.default',
                             '--case', 'candidate.private_slots.default', '--no-competitors',
                             '--no-startup', '--output', str(path)], env=env, timeout=30,
                            capture_output=True, text=True, errors='replace')
    assert result.returncode == 0, (result.stdout, result.stderr)
    result = json.loads(path.read_text())
    assert result['schema_version'] == 1
    assert result['bytecode']
    assert len(result['environment']['package_source_sha256']) == 64
    raw = result['matrix']['range/empty']['samples_ns_per_item']
    assert set(raw) == {'bare', 'progiter.default', 'candidate.private_slots.default'}
    assert all(len(samples) == 2 for samples in raw.values())


@pytest.mark.parametrize('start', [2**63 - 2, 2**80, -(2**80)])
def test_arbitrary_precision_counts(candidate, start):
    p = candidate(range(5), initial=start, total=None, mode='silent',
                  adjust=False, freq=2)
    expected = start
    for i in p:
        expected += 1
        assert p.n == expected
        if i == 2:
            p.n = -2**80
            expected = -2**80
        elif i == 3:
            p.n = 5
            expected = 5
    assert p.n == expected and p.status == 'completed'


@pytest.mark.parametrize('error_name', ['KeyboardInterrupt', 'CancelledError'])
def test_cancelled_generator(candidate, error_name):
    import asyncio
    error = KeyboardInterrupt if error_name == 'KeyboardInterrupt' else asyncio.CancelledError
    p = candidate(range(5), mode='silent')
    it = iter(p)
    next(it)
    with pytest.raises(error):
        it.throw(error())
    assert p.n == 1 and p.status == 'cancelled'


def test_success_end_hook(candidate):
    class Custom(candidate):
        calls = 0
        def end(self):
            self.calls += 1
            super().end()
    p = Custom(range(5), mode='silent')
    assert list(p) == list(range(5))
    assert p.calls == 1 and p.status == 'completed'
