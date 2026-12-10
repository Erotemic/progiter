"""Developer footprint tooling tests, not dependent on a Rust toolchain."""
import hashlib
from pathlib import Path
import sys
import zlib

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / 'dev' / 'benchmarks'


@pytest.fixture
def tools(monkeypatch):
    monkeypatch.syspath_prepend(str(BENCH))
    import bench_rust_size
    import build_rust_kernel
    import native_footprint
    import verify_abi3
    return bench_rust_size, build_rust_kernel, native_footprint, verify_abi3


def test_profiles(tools):
    sweep, build, _, _ = tools
    tomllib = pytest.importorskip('tomllib')
    with (BENCH / 'rust_kernel/Cargo.toml').open('rb') as f:
        manifest = tomllib.load(f)
    assert set(build.PROFILES) == set(manifest['profile'])
    assert manifest['features']['raw-kernel'] == ['dep:pyo3-ffi']
    assert manifest['dependencies']['pyo3']['optional']
    assert 'abi3-py310' in manifest['dependencies']['pyo3-ffi']['features']
    args, enabled = build.rust_features('rust-ffi')
    assert '--no-default-features' in args and enabled == ['raw-kernel']
    assert build.rust_features('rust-ffi', True)[1] == ['pyo3-wrapper', 'raw-kernel']
    assert sweep.candidate_specs(['release'], True) == [
        ('baseline', 'c', ['--strip-c']),
        ('wrapper', 'rust-ffi', ['--with-pyo3', '--profile', 'release']),
        ('ffi-release', 'rust-ffi', ['--profile', 'release'])]


def test_footprint(tools, tmp_path):
    _, _, fp, _ = tools
    path = tmp_path / 'example'
    data = b'example' * 100
    path.write_bytes(data)
    result = fp.describe(path)
    assert result['binary_bytes'] == len(data)
    assert result['binary_sha256'] == hashlib.sha256(data).hexdigest()
    assert result['deflate_bytes'] == len(zlib.compress(data, level=9))
    assert result['elf'] is None
    assert fp.elf_sections('''  [ 0] NULL 000000 000000 000000 00 0 0 0
  [ 1] .text PROGBITS 000020 000040 0000a0 00 AX 0 0 16
  [ 2] .bss NOBITS 000100 000100 000010 00 WA 0 0 8''') == {
        '.text': {'type': 'PROGBITS', 'bytes': 160},
        '.bss': {'type': 'NOBITS', 'bytes': 16}}


def test_summary(tools):
    sweep, _, _, _ = tools
    def rec(impl, size, overhead, digest):
        return {'native_identity': {'build': {'abi3audit': 'passed', 'footprint': {
            'binary_bytes': size, 'deflate_bytes': size // 2, 'binary_sha256': digest}},
            'loaded_binary': '/tmp/_native.abi3.so', 'binaries': {'_native.abi3.so': digest},
            'python_abi': 'cp310-abi3', 'implementation': impl},
            'matrix': {'range/empty': {'summary': {'progiter.auto.' + mode:
                {'paired_overhead_ns_per_item': {'median': overhead}}
                for mode in ('default', 'homogeneous', 'fixed256')}}}}
    def cold(ns):
        return {'summary_ns': {'extension_import_ns': {'median': ns}, 'import_ns': {'median': 1000000}}}
    report = {'steady': {'baseline': rec('c', 100, 10, 'c'),
                         'current': rec('rust-ffi', 150, 10.5, 'r')},
              'cold': {'baseline/auto/extension/0': cold(1000), 'current/auto/extension/0': cold(2000)}}
    row = sweep.summarize(report)['variants']['current']
    assert row['within_10pct_all_cells']
    assert row['binary_vs_c'] == 1.5 and row['extension_import_vs_c'] == 2
    assert row['median_overhead_ratio'] == 1.05
    report['steady']['current']['native_identity']['build']['abi3audit'] = 'failed'
    with pytest.raises(ValueError, match='ABI audit'):
        sweep.summarize(report)
    report['steady']['current']['native_identity']['build']['abi3audit'] = 'passed'
    report['steady']['current']['native_identity']['binaries']['_native.abi3.so'] = 'wrong'
    with pytest.raises(ValueError, match='does not match'):
        sweep.summarize(report)


def test_native_checkout_smoke(tools):
    _, _, fp, verify = tools
    native = pytest.importorskip('progiter._native')
    if getattr(native, 'PYTHON_ABI', None) != 'cp310-abi3':
        pytest.skip('stable ABI build needed')
    binary = verify.stable_binary(ROOT / 'progiter')
    size = fp.describe(binary)
    assert size['binary_sha256'] == hashlib.sha256(binary.read_bytes()).hexdigest()
    result = verify.verify(ROOT, [sys.executable, sys.executable], native.IMPLEMENTATION)
    assert {r['binary_sha256'] for r in result['interpreters']} == {size['binary_sha256']}


def test_ambiguous_binary(tools, tmp_path):
    _, _, _, verify = tools
    (tmp_path / '_native.abi3.so').touch()
    (tmp_path / '_native.cpython-313.so').touch()
    with pytest.raises(ValueError, match='single native binary'):
        verify.stable_binary(tmp_path)
