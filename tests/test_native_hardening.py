"""Import boundaries, optional native ABI, and reference ownership contracts."""
import gc
import os
from pathlib import Path
import subprocess
import sys
from types import ModuleType
import weakref

import pytest

import progiter
from progiter import _kernel


def run_isolated(code, root=None):
    root = root or Path(__file__).resolve().parents[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith('PROGITER_')}
    subprocess.run([sys.executable, '-I', '-S', '-B', '-c',
                    'import sys; sys.path.insert(0, sys.argv[1]);\n' + code,
                    str(root)], check=True, env=env, timeout=30)


def test_lazy_public_manager():
    run_isolated('''
import progiter
assert 'progiter.manager' not in sys.modules
assert 'concurrent.futures' not in sys.modules
assert 'progiter._native' not in sys.modules
assert 'ProgressManager' in dir(progiter) and 'manager' in dir(progiter)
from progiter import ProgIter
assert list(ProgIter(range(3), mode='silent')) == [0, 1, 2]
assert 'progiter.manager' not in sys.modules
assert 'concurrent.futures' not in sys.modules
from progiter import ProgressManager, manager
from progiter.manager import ProgressManager as Direct
assert ProgressManager is Direct is manager.ProgressManager
assert progiter.ProgressManager is Direct
assert progiter.manager is manager
from progiter import *
assert ProgressManager is Direct
assert 'progiter._native' not in sys.modules
try:
    progiter.does_not_exist
except AttributeError:
    pass
else:
    raise AssertionError('unknown attributes must raise AttributeError')
''')


@pytest.mark.parametrize('version', [None, 0, 2, 1])
def test_incompatible_binary_falls_back_once(monkeypatch, version):
    if (sys.implementation.name != 'cpython' or 't' in getattr(sys, 'abiflags', '')
            or not getattr(sys, '_is_gil_enabled', lambda: True)()):
        pytest.skip('native loading is unsupported on this interpreter')
    module = ModuleType('progiter._native')
    if version is not None:
        module.KERNEL_ABI = version
    # Even the right ABI number is insufficient without the kernel types.
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(progiter, '_native', module, raising=False)
    monkeypatch.setattr(_kernel, '_native', _kernel._UNTRIED)
    monkeypatch.delenv('PROGITER_DISABLE_NATIVE', raising=False)
    with pytest.warns(RuntimeWarning, match='incompatible kernel ABI'):
        assert _kernel.native_kernel(20000, 0) is None
    assert _kernel._native is None
    assert _kernel.native_kernel(20000, 0) is None
    p = progiter.ProgIter(range(20), total=20000, mode='silent')
    assert list(p) == list(range(20)) and p.n == 20


def test_native_identity_and_refcount_stress():
    native = pytest.importorskip('progiter._native')
    assert native.KERNEL_ABI == _kernel._KERNEL_ABI, 'rebuild the native extension with --force'
    assert native.IMPLEMENTATION in {'c', 'rust-pyo3', 'rust-ffi', 'rust-ffi-modern', 'rust-nostd'}
    assert native.PYTHON_ABI == 'cp310-abi3'
    binary = Path(native.__file__).name
    assert binary in {'_native.abi3.so', '_native.pyd'} or (binary.startswith('_native.abi3-') and binary.endswith('.so'))

    class Payload:
        pass

    for _ in range(250):
        item = Payload()
        probe = Payload()
        state = native.State(0, 10, False)
        # A callable probe with a Python reference, and a one-shot source.
        def callback(probe=probe):
            return probe
        kernel = native.Kernel(state, iter([item]), callback)
        assert next(kernel) is item
        assert list(kernel) == []
        assert state.count == 1
        item_ref, probe_ref = weakref.ref(item), weakref.ref(probe)
        del kernel, item, probe, callback, state
        assert item_ref() is None and probe_ref() is None


def test_native_gc_tracks_number_objects_and_kernel_cycles():
    native = pytest.importorskip('progiter._native')
    class Payload:
        pass
    refs = []
    for _ in range(100):
        payload = Payload()
        state = native.State(payload, payload, payload)
        payload.state = state
        payload.kernel = native.Kernel(state, iter([]), lambda payload=payload: payload)
        refs.append(weakref.ref(payload))
    del payload, state
    gc.collect()
    assert all(ref() is None for ref in refs)


def test_native_source_failure_releases_objects():
    native = pytest.importorskip('progiter._native')
    class Source:
        def __iter__(self):
            return self
        def __next__(self):
            raise LookupError('source')
    source = Source()
    ref = weakref.ref(source)
    k = native.Kernel(native.State(0, 1, False), source, lambda: None)
    with pytest.raises(LookupError, match='source'):
        next(k)
    assert list(k) == []
    del k, source
    gc.collect()
    assert ref() is None


def test_native_integer_boundary_stress():
    native = pytest.importorskip('progiter._native')
    for start in (-(2**63) - 2, -(2**63), -1, 2**63 - 2, 2**63, 2**128):
        s = native.State(start, start + 1, False)
        calls = []
        def probe():
            calls.append(s.count)
            s.deadline += 1
        k = native.Kernel(s, iter(range(10)), probe)
        assert list(k) == list(range(10))
        assert calls == list(range(start + 1, start + 11))
        assert s.count == start + 10


def test_native_object_fallback_uses_inplace_add():
    native = pytest.importorskip('progiter._native')
    class Count:
        def __init__(self):
            self.value = 0
        def __iadd__(self, inc):
            self.value += inc
            return self
        def __ge__(self, other):
            return self.value >= other
    count = Count()
    state = native.State(count, 1, False)
    calls = []
    def probe():
        # Accessing state from a probe must work; no held exclusive borrow.
        assert state.count is count
        calls.append(state.count.value)
        state.deadline += 1
    k = native.Kernel(state, iter(range(4)), probe)
    assert list(k) == list(range(4))
    assert state.count is count and count.value == 4
    assert calls == [1, 2, 3, 4]


def test_import_benchmark_report(tmp_path):
    import json
    root = Path(__file__).resolve().parents[1]
    script = root / 'dev/benchmarks/bench_import.py'
    if not script.is_file():
        pytest.skip('developer benchmark source not installed')
    out = tmp_path / 'import.json'
    subprocess.run([sys.executable, '-I', '-S', str(script), '--checkout', str(root),
                    '--repeat', '2', '--output', str(out)], check=True, timeout=30)
    result = json.loads(out.read_text())
    samples = result['results']['current']['samples']
    assert len(samples) == 2
    assert all('progiter.manager' not in row['modules'] for row in samples)
    assert all('progiter._native' not in row['modules'] for row in samples)


def test_native_source_mutates_live_state_before_yield():
    native = pytest.importorskip('progiter._native')
    s = native.State(0, 5, False)
    calls = []
    def source():
        s.count = 2**63 - 1
        yield 'overflow'
        s.count = 2
        yield 'corrected'
    def probe():
        calls.append(s.count)
        s.deadline = s.count + 1
    k = native.Kernel(s, source(), probe)
    assert next(k) == 'overflow' and s.count == 2**63
    assert next(k) == 'corrected' and s.count == 3
    assert list(k) == [] and calls == [2**63]


def test_native_reentrant_source_call_does_not_poison_outer_iterator():
    native = pytest.importorskip('progiter._native')
    s = native.State(0, 100, False)
    def source():
        with pytest.raises(ValueError, match='already executing'):
            next(k)
        yield 7
        yield 8
    k = native.Kernel(s, source(), lambda: None)
    assert list(k) == [7, 8] and s.count == 2


def test_native_keyword_constructor():
    native = pytest.importorskip('progiter._native')
    s = native.State(count=0, deadline=100, finished=False)
    k = native.Kernel(probe=lambda: None, state=s, source=iter([1, 2]))
    assert list(k) == [1, 2] and s.count == 2


def test_benchmark_preflight_missing_binary(tmp_path):
    import shutil
    root = Path(__file__).resolve().parents[1]
    script = root / 'dev/benchmarks/bench_kernel.py'
    if not script.is_file():
        pytest.skip('developer benchmark source not installed')
    checkout = tmp_path / 'checkout'
    shutil.copytree(root / 'progiter', checkout / 'progiter',
                    ignore=shutil.ignore_patterns('*.so', '*.pyd', '__pycache__'))
    result = subprocess.run([sys.executable, str(script), '--checkout', str(checkout),
                             '--require-native', '--items', '20000'], capture_output=True,
                            text=True, timeout=30)
    assert result.returncode == 2
    assert 'native preflight failed' in result.stderr
    assert 'native/build_inplace.py --implementation c' in result.stderr
    assert 'ModuleNotFoundError' in result.stderr


def test_benchmark_preflight_wrong_identity():
    native = pytest.importorskip('progiter._native')
    root = Path(__file__).resolve().parents[1]
    script = root / 'dev/benchmarks/bench_kernel.py'
    if not script.is_file():
        pytest.skip('developer benchmark source not installed')
    result = subprocess.run([sys.executable, str(script), '--checkout', str(root),
                             '--expect', 'current=not-' + native.IMPLEMENTATION,
                             '--items', '20000'], capture_output=True, text=True, timeout=30)
    assert result.returncode == 2
    assert 'native preflight failed' in result.stderr
    assert native.IMPLEMENTATION in result.stderr


def test_native_replacement_published_before_python_finalizer():
    """The old object's decref can execute user code; see the new value."""
    native = pytest.importorskip('progiter._native')
    if native.IMPLEMENTATION == 'rust-pyo3':
        pytest.skip('historical PyO3 borrow-guard control, not the raw FFI contract')
    s = native.State(0, 100, False)
    seen = []
    class Old:
        def __del__(self):
            seen.append(s.count)
            s.deadline = 12
    s.count = Old()
    s.count = 10
    assert seen == [10]
    assert s.deadline == 12
    assert list(native.Kernel(s, iter([1]), lambda: None)) == [1]
    assert s.count == 11
