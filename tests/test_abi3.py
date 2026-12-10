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
    ('cp310-abi3-linux_x86_64', 'cp310-abi3-linux_x86_64', ('_native.abi3.so', '_native.cpython-313-x86_64-linux-gnu.so'), True, False),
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
            for name in (binary if isinstance(binary, tuple) else (binary,)):
                wheel.writestr('progiter/' + name, b'not executable; metadata-only fixture')
    if valid:
        module.check(path, native)
    else:
        with pytest.raises(ValueError):
            module.check(path, native)


@pytest.mark.parametrize('native', [False, True])
def test_dirty_wheel_builds(tmp_path, native):
    """Exercise the real build backend with deliberately contaminated trees.

    Opt in because this invokes packaging tools and, for the native case,
    a compiler. No artifacts are written to the developer's source checkout.
    """
    import os
    import shutil
    import subprocess
    import tarfile

    if os.environ.get('PROGITER_TEST_WHEEL_BUILD') != '1':
        pytest.skip('set PROGITER_TEST_WHEEL_BUILD=1 for packaging integration tests')
    if native and (sys.implementation.name != 'cpython' or
                   't' in getattr(sys, 'abiflags', '')):
        pytest.skip('native build requires conventional CPython')
    root = Path(__file__).resolve().parents[1]
    source = tmp_path / 'source'
    source.mkdir()
    for name in ('pyproject.toml', 'README.rst', 'LICENSE', 'MANIFEST.in'):
        shutil.copy2(root / name, source / name)
    for name in ('progiter', 'requirements', 'native'):
        shutil.copytree(root / name, source / name, ignore=shutil.ignore_patterns(
            '__pycache__', '*.so', '*.pyd', '*.pyc', 'vendor', 'target', '_native_licenses'))
    stale_names = ('_native.cpython-313-x86_64-linux-gnu.so',
                   '_native.cp313-win_amd64.pyd', '_native.abi3.so', '_native.pyd')
    stale_payload = b'stale extension; must not enter a distribution'
    for name in stale_names:
        (source / 'progiter' / name).write_bytes(stale_payload)
    notices = source / 'progiter' / '_native_licenses'
    notices.mkdir()
    (notices / 'build-provenance.json').write_bytes(stale_payload)
    # Include a stale egg-info manifest as well as stale source files.
    egg = source / 'progiter.egg-info'
    egg.mkdir()
    (egg / 'SOURCES.txt').write_text(''.join('progiter/' + name + '\n' for name in stale_names) + 'progiter/_native_licenses/build-provenance.json\n')
    shared_lib = source / 'build' / 'shared-lib'
    stage = source / 'build' / 'shared-stage'
    checker = root / 'dev' / 'benchmarks' / 'check_wheel.py'
    # Reuse the *same* build and staging paths even when changing wheel kind.
    # Run the pure case independently of the compiler-enabled case.
    variants = (True, False, True, False) if native else (False, False)
    for i, with_native in enumerate(variants):
        for directory in (shared_lib / 'progiter', stage / 'progiter'):
            directory.mkdir(parents=True, exist_ok=True)
            for name in stale_names:
                (directory / name).write_bytes(stale_payload)
            notices = directory / '_native_licenses'
            notices.mkdir(exist_ok=True)
            (notices / 'build-provenance.json').write_bytes(stale_payload)
        dist = tmp_path / ('wheel-' + str(i))
        env = dict(os.environ, PROGITER_BUILD_NATIVE=str(int(with_native)))
        command = [sys.executable, '-c',
                   'import sys; sys.path.insert(0, "native"); import _progiter_build_backend as b; '
                   'b.build_wheel(sys.argv[1], {"--global-option": ["build", "--build-lib", sys.argv[2]], '
                   '"--build-option": ["--bdist-dir", sys.argv[3]]})',
                   str(dist), str(shared_lib), str(stage)]
        subprocess.run(command, cwd=source, env=env, check=True, capture_output=True)
        wheel, = dist.glob('*.whl')
        args = [sys.executable, str(checker), str(wheel)]
        if with_native:
            args.append('--native')
        subprocess.run(args, check=True, capture_output=True)
        with zipfile.ZipFile(wheel) as zf:
            assert not any('/_native_licenses/' in name for name in zf.namelist())
        if with_native:
            # Don't accept a correctly named but stale/non-loadable binary.
            verify = root / 'dev' / 'benchmarks' / 'verify_abi3.py'
            subprocess.run([sys.executable, str(verify), str(wheel)],
                           check=True, capture_output=True)
        for name in stale_names:
            assert (source / 'progiter' / name).read_bytes() == stale_payload
    dist = tmp_path / 'sdist'
    subprocess.run([sys.executable, '-c',
                    'import sys; sys.path.insert(0, "native"); import _progiter_build_backend as b; b.build_sdist(sys.argv[1])',
                    str(dist)],
                   cwd=source, env=dict(os.environ, PROGITER_BUILD_NATIVE='0'),
                   check=True, capture_output=True)
    archive, = dist.glob('*.tar.gz')
    with tarfile.open(archive) as tar:
        names = tar.getnames()
        assert any(name.endswith('/progiter/_native_src/kernel.c') for name in names)
        assert any(name.endswith('/native/rust/Cargo.lock') for name in names)
        assert any(name.endswith('/native/_progiter_build_backend.py') for name in names)
        assert not any(name.endswith('/setup.py') for name in names)
        assert any(name.endswith('/native/rust/src/raw.rs') for name in names)
        assert not any(name.endswith(('.so', '.pyd')) or '/_native_licenses/' in name for name in names)
