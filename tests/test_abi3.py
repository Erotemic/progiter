"""Stable ABI is a distribution contract, not just a wheel-name convention."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType
import zipfile

import pytest

import progiter
from progiter import _kernel


@pytest.mark.parametrize('marker', [None, 'cp313', 'cp311-abi3', 'cp310-abi3'])
def test_python_abi_policy(monkeypatch, marker):
    if (sys.implementation.name != 'cpython' or 't' in getattr(sys, 'abiflags', '')
            or not getattr(sys, '_is_gil_enabled', lambda: True)()):
        pytest.skip('native loading is unsupported on this interpreter')
    module = ModuleType('progiter._native')
    module.KERNEL_ABI = _kernel._KERNEL_ABI
    module.State = _kernel.PythonState
    module.Kernel = lambda *args: None
    if marker is not None:
        module.PYTHON_ABI = marker
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(progiter, '_native', module, raising=False)
    monkeypatch.setattr(_kernel, '_native', _kernel._UNTRIED)
    monkeypatch.delenv('PROGITER_DISABLE_NATIVE', raising=False)
    if marker == 'cp310-abi3':
        assert _kernel.native_kernel(20000, 0) is module
    else:
        with pytest.warns(RuntimeWarning, match='incompatible kernel ABI or Python ABI'):
            assert _kernel.native_kernel(20000, 0) is None
        assert _kernel.native_kernel(20000, 0) is None


@pytest.mark.parametrize('filename_tag,metadata_tag,binary,native,valid', [
    ('cp310-abi3-linux_x86_64', 'cp310-abi3-linux_x86_64', '_native.abi3.so', True, True),
    ('cp310-abi3-win_amd64', 'cp310-abi3-win_amd64', '_native.pyd', True, True),
    ('cp310-abi3-linux_x86_64', 'cp310-abi3-linux_x86_64', '_native.abi3-linux_x86_64.so', True, True),
    ('cp310-abi3-linux_x86_64', 'cp310-abi3-linux_x86_64', '_native.cpython-313-x86_64-linux-gnu.so', True, False),
    ('cp313-cp313-linux_x86_64', 'cp313-cp313-linux_x86_64', '_native.abi3.so', True, False),
    ('cp310-abi3-linux_x86_64', 'cp311-abi3-linux_x86_64', '_native.abi3.so', True, False),
    ('cp311-abi3-linux_x86_64', 'cp311-abi3-linux_x86_64', '_native.abi3.so', True, False),
    ('cp310-abi3-any', 'cp310-abi3-any', '_native.abi3.so', True, False),
    ('cp310-abi3-linux_x86_64', 'cp310-abi3-linux_x86_64', None, True, False),
    ('py3-none-any', 'py3-none-any', None, False, True),
    ('py3-none-any', 'py3-none-any', '_native.abi3.so', False, False),
])
def test_wheel_contract(tmp_path, filename_tag, metadata_tag, binary, native, valid):
    script = Path(__file__).resolve().parents[1] / 'dev/benchmarks/check_wheel.py'
    if not script.is_file():
        pytest.skip('developer sources not installed')
    spec = importlib.util.spec_from_file_location('check_wheel', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path = tmp_path / f'progiter-2.1.0-{filename_tag}.whl'
    with zipfile.ZipFile(path, 'w') as wheel:
        wheel.writestr('progiter-2.1.0.dist-info/WHEEL',
                       f'Wheel-Version: 1.0\nRoot-Is-Purelib: {str(not native).lower()}\nTag: {metadata_tag}\n')
        if binary:
            wheel.writestr('progiter/' + binary, b'not executable; metadata-only fixture')
    if valid:
        module.check(path, native)
    else:
        with pytest.raises(ValueError):
            module.check(path, native)
