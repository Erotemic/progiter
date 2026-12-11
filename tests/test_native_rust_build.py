"""Maintained Rust build contracts; real Cargo compilation is opt-in."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'native'


@pytest.fixture
def native_tools(monkeypatch):
    monkeypatch.syspath_prepend(str(NATIVE))
    # Avoid importing a generic module named build (the PyPA frontend).
    import importlib.util
    spec = importlib.util.spec_from_file_location('_progiter_build_native', NATIVE / 'build.py')
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    import _progiter_ffi_prepare as prepare
    return build, prepare


def test_production_source_lock():
    root = NATIVE / 'rust'
    evidence = json.loads((root / 'ffi-source-lock.json').read_text())
    assert evidence['ffi_version'] == '0.29.0'
    before, after = evidence['upstream_sha256'], evidence['patched_sha256']
    assert len(before) >= 100 and set(before) == set(after)
    assert sorted(p for p in before if before[p] != after[p]) == [
        'src/ceval.rs', 'src/impl_/mod.rs', 'src/lib.rs', 'src/pystate.rs']
    # Only the name of the root package in the qualified lock was changed.
    qualified = (root / 'Cargo.lock').read_bytes().replace(
        b'name = "progiter-native"', b'name = "progiter-rust-core-probe"', 1)
    assert hashlib.sha256(qualified).hexdigest() == evidence['qualified_lock_sha256']
    # All Rust FFI builds use a single implementation; historical PyO3 is separate.
    for path in (ROOT / 'dev/benchmarks/rust_kernel/src/lib.rs',
                 ROOT / 'dev/benchmarks/rust_kernel_core/src/lib.rs'):
        assert 'native/rust/src/raw.rs' in path.read_text()
        assert (path.parent / '../../../../native/rust/src/raw.rs').resolve() == (root / 'src/raw.rs').resolve()
    assert '#![no_std]' in (root / 'src/lib.rs').read_text()
    assert 'checked_add(1)' in (root / 'src/raw.rs').read_text()
    tomllib = pytest.importorskip('tomllib')
    manifest = tomllib.loads((root / 'Cargo.toml').read_text())
    assert manifest['profile']['release'] == {'opt-level': 3, 'lto': 'fat', 'codegen-units': 1,
                                               'strip': 'symbols', 'panic': 'abort'}
    assert manifest['dependencies']['pyo3-ffi']['version'] == '=0.29.0'
    assert 'pyo3' not in manifest['dependencies']


def test_ffi_integrity_fail_closed(native_tools, monkeypatch, tmp_path):
    _, prep = native_tools
    monkeypatch.syspath_prepend(str(ROOT / 'tests'))
    from test_rust_nostd_tools import fake_upstream
    registry = tmp_path / 'registry'
    fake_upstream(registry)
    (registry / 'Cargo.toml').write_text('[package]\nname="pyo3-ffi"\nversion="0.29.0"\n')
    before = prep.digest_tree(registry)
    patched = tmp_path / 'patched'
    shutil.copytree(registry, patched)
    prep.narrow_bindings(patched)
    after = prep.digest_tree(patched)
    expected = {'registry_source': 'registry+example', 'resolver_pins': {'libc': '0.2.191'},
                'upstream_sha256': before, 'patched_sha256': after}
    def metadata(cmd, cwd, env, text):
        assert '--offline' in cmd
        assert 'libc = "=0.2.191"' in (cwd / 'Cargo.toml').read_text()
        (cwd / 'Cargo.lock').write_text('test lock')
        return json.dumps({'packages': [{'name': 'pyo3-ffi', 'version': '0.29.0',
            'source': 'registry+example', 'manifest_path': str(registry / 'Cargo.toml')}]})
    monkeypatch.setattr(prep.subprocess, 'check_output', metadata)
    for case in ('valid', 'bad-upstream', 'bad-patched', 'bad-registry'):
        crate = tmp_path / case / 'rust'
        crate.mkdir(parents=True)
        lock = dict(expected)
        if case == 'bad-upstream':
            lock['upstream_sha256'] = {}
        elif case == 'bad-patched':
            lock['patched_sha256'] = {}
        elif case == 'bad-registry':
            lock['registry_source'] = 'registry+other'
        if case == 'valid':
            record = prep.prepare(crate, {}, True, expected=lock, resolver_dir=crate.parent / 'resolver')
            assert record['patched_sha256'] == after
        else:
            with pytest.raises(ValueError, match='qualified'):
                prep.prepare(crate, {}, True, expected=lock, resolver_dir=crate.parent / 'resolver')
        assert prep.digest_tree(registry) == before


def test_build_env_and_license_files(native_tools, monkeypatch, tmp_path):
    build, _ = native_tools
    for key in ('PYO3_CONFIG_FILE', 'CARGO_PROFILE_RELEASE_PANIC', 'RUSTFLAGS',
                'CARGO_BUILD_TARGET', 'CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_RUSTFLAGS'):
        monkeypatch.setenv(key, 'wrong')
        assert key not in build.build_environment()
    assert build.build_environment()['PYO3_PYTHON'] == sys.executable
    dep = tmp_path / 'dep'
    dep.mkdir()
    (dep / 'LICENSE-MIT').write_text('fixture, not a real license')
    metadata = {'packages': [{'name': 'example', 'version': '1.2.3',
                             'manifest_path': str(dep / 'Cargo.toml'), 'license': 'MIT'}]}
    records = build.collect_licenses(metadata, tmp_path / 'notices')
    assert records[0]['files'] == ['example-1.2.3/LICENSE-MIT']
    assert (tmp_path / 'notices/example-1.2.3/LICENSE-MIT').read_bytes() == (dep / 'LICENSE-MIT').read_bytes()
    (dep / 'LICENSE-MIT').unlink()
    with pytest.raises(RuntimeError, match='No license file'):
        build.collect_licenses(metadata, tmp_path / 'other-notices')


def mock_native_host(build, monkeypatch, *, platform_name='linux', machine='x86_64',
                     maxsize=2**63 - 1, implementation='cpython', free_threaded=False):
    # Replace the module-local dependencies rather than mutating the actual
    # interpreter/platform. All host inputs must agree even on 32-bit Windows.
    from types import SimpleNamespace
    monkeypatch.setattr(build, 'sys', SimpleNamespace(
        platform=platform_name, maxsize=maxsize,
        implementation=SimpleNamespace(name=implementation)))
    monkeypatch.setattr(build, 'platform', SimpleNamespace(machine=lambda: machine))
    monkeypatch.setattr(build, 'sysconfig', SimpleNamespace(
        get_config_var=lambda key: free_threaded if key == 'Py_GIL_DISABLED' else None))


@pytest.mark.parametrize('platform_name,machine', [
    ('linux', 'x86_64'), ('linux', 'aarch64'),
    ('darwin', 'arm64'), ('win32', 'AMD64'),
])
def test_rust_build_tool_missing(native_tools, monkeypatch, tmp_path, platform_name, machine):
    build, _ = native_tools
    mock_native_host(build, monkeypatch, platform_name=platform_name, machine=machine)
    monkeypatch.setattr(build.shutil, 'which', lambda name: None)
    output = tmp_path / build.platform_spec(platform_name)[1]
    with pytest.raises(RuntimeError, match='requires cargo'):
        build.build(output)
    assert not output.exists()


@pytest.mark.parametrize('host,reason', [
    ({'machine': 'i686'}, 'requires a 64-bit x86 or ARM host'),
    ({'maxsize': 2**31 - 1}, 'requires a 64-bit x86 or ARM host'),
    ({'implementation': 'pypy'}, 'requires conventional CPython'),
    ({'free_threaded': True}, 'requires conventional CPython'),
    ({'platform_name': 'freebsd'}, 'Unsupported Rust ABI3 host'),
])
def test_rust_build_unsupported_host(native_tools, monkeypatch, tmp_path, host, reason):
    build, _ = native_tools
    mock_native_host(build, monkeypatch, **host)

    def unexpected_tool_probe(name):
        pytest.fail(f'Unsupported host should fail before probing {name}')

    monkeypatch.setattr(build.shutil, 'which', unexpected_tool_probe)
    output = tmp_path / '_native.abi3.so'
    with pytest.raises(RuntimeError, match=reason):
        build.build(output)
    assert not output.exists()


def copy_source(source):
    source.mkdir()
    for name in ('pyproject.toml', 'README.rst', 'LICENSE', 'MANIFEST.in'):
        shutil.copy2(ROOT / name, source / name)
    for name in ('progiter', 'native'):
        shutil.copytree(ROOT / name, source / name, ignore=shutil.ignore_patterns(
            '__pycache__', '*.so', '*.pyd', '*.pyc', 'target', 'vendor', '_native_licenses'))


def wheel_switch(tmp_path, *, real):
    source = tmp_path / 'source'
    copy_source(source)
    if not real:
        # A packaging fixture only: exercise build_ext dispatch, tags, staged
        # notices/provenance, and cleanup with an inert payload. Never import
        # or publish this wheel or mistake it for a compiled Rust test.
        (source / 'native/build.py').write_text('''
import argparse, hashlib, json
from pathlib import Path
p = argparse.ArgumentParser(); p.add_argument('--output', type=Path); a = p.parse_args()
a.output.parent.mkdir(parents=True, exist_ok=True)
payload = b'packaging fixture; not executable'
a.output.write_bytes(payload)
n = a.output.parent / '_native_licenses'; n.mkdir(exist_ok=True)
(n / 'LICENSE-fixture').write_text('fixture')
(n / 'build-provenance.json').write_text(json.dumps(dict(implementation='rust-nostd',
    python_abi='cp310-abi3', minimal_runtime_check='passed',
    footprint=dict(binary_sha256=hashlib.sha256(payload).hexdigest()))))
''')
    shared = source / 'build/shared'
    stage = source / 'build/staging'
    checker = ROOT / 'dev/benchmarks/check_wheel.py'
    verifier = ROOT / 'dev/benchmarks/verify_abi3.py'
    variants = ('rust', '0', 'c', 'rust', '0') if real else ('rust', '0', 'rust', '0')
    for i, backend in enumerate(variants):
        # Stale build and source artifacts should never enter either wheel.
        for path in (source / 'progiter', shared / 'progiter', stage / 'progiter'):
            path.mkdir(parents=True, exist_ok=True)
            (path / '_native.cpython-313-x86_64-linux-gnu.so').write_bytes(b'stale')
            notice = path / '_native_licenses'
            notice.mkdir(exist_ok=True)
            (notice / 'STALE').write_bytes(b'stale')
        dist = tmp_path / f'wheel-{i}'
        env = dict(os.environ, PROGITER_BUILD_NATIVE=backend)
        subprocess.run([sys.executable, '-c',
                        'import sys; sys.path.insert(0, "native"); import _progiter_build_backend as b; '
                        'b.build_wheel(sys.argv[1], {"--global-option": ["build", "--build-lib", sys.argv[2]], '
                        '"--build-option": ["--bdist-dir", sys.argv[3]]})',
                        str(dist), str(shared), str(stage)],
                       cwd=source, env=env, check=True, capture_output=True)
        wheel, = dist.glob('*.whl')
        subprocess.run([sys.executable, str(checker), str(wheel)] +
                       (['--native'] if backend != '0' else []), check=True)
        with zipfile.ZipFile(wheel) as zf:
            names = zf.namelist()
            notices = [name for name in names if '/_native_licenses/' in name]
            assert bool(notices) == (backend == 'rust')
            assert not any(name.endswith('/STALE') for name in names)
            if backend == 'rust':
                provenance = json.loads(zf.read('progiter/_native_licenses/build-provenance.json'))
                assert provenance['footprint']['binary_sha256'] == hashlib.sha256(
                    zf.read('progiter/_native.abi3.so')).hexdigest()
        if real and backend != '0':
            subprocess.run([sys.executable, str(verifier), str(wheel), '--expect',
                            'rust-nostd' if backend == 'rust' else 'c'], check=True)
            subprocess.run([sys.executable, '-m', 'abi3audit', '--strict', str(wheel)], check=True)


@pytest.mark.skipif(not sys.platform.startswith('linux'), reason='Linux Rust wheel stage')
def test_rust_wheel_switch_fixture(tmp_path):
    if os.environ.get('PROGITER_TEST_WHEEL_BUILD') != '1':
        pytest.skip('opt in to real setuptools staging tests with PROGITER_TEST_WHEEL_BUILD=1')
    wheel_switch(tmp_path, real=False)


@pytest.mark.skipif(not sys.platform.startswith('linux'), reason='Linux Rust qualification')
def test_rust_wheel_switch_real(tmp_path):
    if os.environ.get('PROGITER_TEST_RUST_BUILD') != '1':
        pytest.skip('opt in to real Rust/C compilation with PROGITER_TEST_RUST_BUILD=1')
    wheel_switch(tmp_path, real=True)


@pytest.mark.parametrize('platform_name, cargo_name, extension, machine, host', [
    ('linux', 'lib_native.so', '_native.abi3.so', 'x86_64', 'x86_64-unknown-linux-gnu'),
    ('linux', 'lib_native.so', '_native.abi3.so', 'aarch64', 'aarch64-unknown-linux-musl'),
    ('darwin', 'lib_native.dylib', '_native.abi3.so', 'arm64', 'aarch64-apple-darwin'),
    ('win32', '_native.dll', '_native.pyd', 'AMD64', 'x86_64-pc-windows-msvc'),
])
def test_native_platform_names(native_tools, platform_name, cargo_name, extension, machine, host):
    build, _ = native_tools
    spec = build.platform_spec(platform_name)
    assert spec[:2] == (cargo_name, extension)
    build.check_host(host, machine, spec[3])
    with pytest.raises(RuntimeError, match='does not match'):
        build.check_host(host, 'i686', spec[3])


def test_platform_runtime_dependencies(native_tools):
    from _progiter_native_footprint import check_platform_runtime
    check_platform_runtime({'macho': {'needed': ['/usr/lib/libSystem.B.dylib'],
                                       'dynamic_imports': ['_PyIter_Next']}}, 'darwin')
    with pytest.raises(ValueError, match='Mach-O dependency'):
        check_platform_runtime({'macho': {'needed': ['/Library/Python.framework/Versions/3.10/Python'],
                                           'dynamic_imports': []}}, 'darwin')
    check_platform_runtime({'pe': {'needed': ['python3.dll', 'kernel32.dll']}}, 'win32')
    for deps in [['python310.dll'], ['python3.dll', 'python313.dll'], ['kernel32.dll']]:
        with pytest.raises(ValueError, match='stable python3.dll'):
            check_platform_runtime({'pe': {'needed': deps}}, 'win32')


def test_pe_import_directory(native_tools):
    import struct
    from _progiter_native_footprint import pe_imports
    image = bytearray(1024)
    image[:2] = b'MZ'
    struct.pack_into('<I', image, 0x3c, 0x80)
    image[0x80:0x84] = b'PE\0\0'
    struct.pack_into('<HHIIIHH', image, 0x84, 0x8664, 1, 0, 0, 0, 240, 0)
    optional = 0x98
    struct.pack_into('<H', image, optional, 0x20b)
    struct.pack_into('<I', image, optional + 108, 16)
    struct.pack_into('<II', image, optional + 120, 0x1000, 40)
    struct.pack_into('<IIII', image, optional + 240 + 8, 512, 0x1000, 512, 512)
    struct.pack_into('<IIIII', image, 512, 0x1100, 0, 0, 0x1080, 0x1100)
    image[640:652] = b'PYTHON3.DLL\0'
    assert pe_imports(image) == ['python3.dll']
    with pytest.raises(ValueError, match='unmapped|truncated'):
        pe_imports(image[:520])
