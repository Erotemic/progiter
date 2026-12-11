"""Test the minimal-runtime developer tooling without needing Rust or network."""
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parents[1] / 'dev/benchmarks'


@pytest.fixture
def tools(monkeypatch):
    monkeypatch.syspath_prepend(str(BENCH))
    import bench_rust_size
    import build_rust_kernel
    import native_footprint
    import prepare_core_bindings
    return bench_rust_size, build_rust_kernel, native_footprint, prepare_core_bindings


def test_minimal_specs(tools):
    sweep, build, _, _ = tools
    specs = sweep.minimal_specs()
    assert specs[0] == ('nostd', 'rust-nostd', ['--profile', 'compact'])
    assert ('modern-abort', 'rust-ffi-modern', ['--profile', 'compact']) in specs
    assert len(specs) == 5
    assert len(sweep.minimal_specs(True)) == 7
    assert build.rust_features('rust-nostd') == (['--features', 'no-std'], ['no-std'])
    assert build.rust_features('rust-ffi-modern') == ([], [])
    tomllib = pytest.importorskip('tomllib')
    manifest = tomllib.loads((BENCH / 'rust_kernel_core/Cargo.toml').read_text())
    assert manifest['dependencies']['pyo3-ffi']['version'] == '=0.29.0'
    assert 'abi3-py310' in manifest['dependencies']['pyo3-ffi']['features']
    assert manifest['profile']['compact']['panic'] == 'abort'
    assert manifest['patch']['crates-io']['pyo3-ffi']['path'] == 'vendor/pyo3-ffi'
    assert set(manifest['profile']) == set(build.MODERN_PROFILES)
    shared = BENCH / 'rust_kernel_core/src/../../../../native/rust/src/raw.rs'
    assert shared.resolve().is_file()
    assert '#![cfg_attr(feature = "no-std", no_std)]' in (BENCH / 'rust_kernel_core/src/lib.rs').read_text()


def fake_upstream(root):
    # Synthetic source containing the exact boundary tokens, with deliberately
    # unrelated declarations before and after. No upstream code is vendored.
    files = {
        'src/lib.rs': '#![no_std]\nextern crate alloc;\n#[cfg(not(any(Py_3_14, target_arch = "wasm32")))]\nextern crate std;\nmod object;\n',
        'src/pystate.rs': 'before\n// The PyGILState_Ensure function will call pthread_exit\nwrapper\npub use self::raw::PyGILState_Ensure;\nafter\n',
        'src/ceval.rs': 'before\n// PyEval_RestoreThread calls take_gil\nwrapper\n// skipped Py_BEGIN_ALLOW_THREADS\nafter\n',
        'src/impl_/mod.rs': 'before\n/// Guard to hang the current thread indefinitely when dropped.\nwrapper\n            std::thread::park(); // Block forever.\n        }\n    }\n}\n',
        'LICENSE': 'unmodified',
    }
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data)
    return files


def test_narrow_bindings(tools, tmp_path):
    _, _, _, patch = tools
    fake_upstream(tmp_path)
    changed = patch.narrow_bindings(tmp_path)
    assert changed == ['src/ceval.rs', 'src/impl_/mod.rs', 'src/lib.rs', 'src/pystate.rs']
    assert (tmp_path / 'src/lib.rs').read_text() == '#![no_std]\nextern crate alloc;\nmod object;\n'
    assert (tmp_path / 'src/pystate.rs').read_text() == 'before\nafter\n'
    assert (tmp_path / 'src/ceval.rs').read_text() == 'before\n// skipped Py_BEGIN_ALLOW_THREADS\nafter\n'
    assert (tmp_path / 'src/impl_/mod.rs').read_text() == 'before\n'
    assert (tmp_path / 'LICENSE').read_text() == 'unmodified'


def test_patch_fail_closed(tools, tmp_path):
    _, _, _, patch = tools
    files = fake_upstream(tmp_path)
    files['src/ceval.rs'] = 'new upstream structure\n'
    (tmp_path / 'src/ceval.rs').write_text(files['src/ceval.rs'])
    with pytest.raises(ValueError, match='upstream FFI source changed'):
        patch.narrow_bindings(tmp_path)
    assert {name: (tmp_path / name).read_text() for name in files} == files


def test_runtime_check(tools, tmp_path):
    _, _, fp, _ = tools
    path = tmp_path / 'map.txt'
    path.write_text('/path/libcore-abc123.rlib\n/path/libcompiler_builtins-deadbeef.rlib\n')
    lm = fp.describe_link_map(path)
    assert lm['rust_archives_seen'] == ['compiler_builtins', 'core']
    artifact = {'elf': {'dynamic_imports': ['PyIter_Next', 'memcpy'], 'needed': ['libc.so.6']}}
    fp.check_minimal_runtime(artifact, lm)
    for name in ('rust_eh_personality', '__rust_alloc', '__rust_realloc'):
        with pytest.raises(ValueError, match='unresolved Rust runtime'):
            fp.check_minimal_runtime({'elf': dict(artifact['elf'], dynamic_imports=[name])})
    with pytest.raises(ValueError, match='unexpected runtime dependency'):
        fp.check_minimal_runtime({'elf': dict(artifact['elf'], needed=['libstd-abc.so'])})
    with pytest.raises(ValueError, match='unexpected runtime dependency'):
        fp.check_minimal_runtime({'elf': dict(artifact['elf'], needed=['libpython3.13.so.1.0'])})
    path.write_text('/path/libstd-abc123.rlib')
    with pytest.raises(ValueError, match='unexpected Rust runtime archives'):
        fp.check_minimal_runtime(artifact, fp.describe_link_map(path))
    with pytest.raises(ValueError, match='requires ELF'):
        fp.check_minimal_runtime({'elf': None})


def test_sweep_evidence(tools):
    import copy
    sweep, _, _, _ = tools
    def record(runtime='std', version='0.29.0'):
        return {'native_identity': {'build': dict(rust_source_sha256='raw',
            cargo_lock_sha256='lock', ffi_version=version, rust_runtime=runtime,
            ffi_source={'patched_sha256': {'src/lib.rs': 'hash'}},
            minimal_runtime_check='passed' if runtime == 'no_std' else None)}}
    report = {'steady': {'baseline': {}, 'current': record('no_std'),
                         'modern-fat': record(), 'modern-abort': record(),
                         'ffi-fat': record(version='0.27.2')}}
    sweep.validate_minimal_sweep(report)
    for field, value, match in [('rust_source_sha256', 'other', 'raw kernel'),
                               ('cargo_lock_sha256', 'other', 'Cargo.lock'),
                               ('ffi_source', {'patched_sha256': {}}, 'narrowed FFI'),
                               ('minimal_runtime_check', None, 'artifact validation')]:
        corrupt = copy.deepcopy(report)
        corrupt['steady']['current']['native_identity']['build'][field] = value
        with pytest.raises(ValueError, match=match):
            sweep.validate_minimal_sweep(corrupt)


def test_prepare_copies_registry_source(tools, tmp_path, monkeypatch):
    import json
    _, _, _, patch = tools
    registry = tmp_path / 'registry/pyo3-ffi-0.29.0'
    original = fake_upstream(registry)
    (registry / 'Cargo.toml').write_text('[package]\nname = "pyo3-ffi"\nversion = "0.29.0"\n')
    crate = tmp_path / 'checkout/dev/benchmarks/rust_kernel_core'
    crate.mkdir(parents=True)
    def metadata(cmd, cwd, env, text):
        assert cmd == ['cargo', 'metadata', '--format-version', '1', '--offline']
        assert cwd == tmp_path / 'checkout/ffi-upstream-resolver'
        (cwd / 'Cargo.lock').write_text('test lock')
        return json.dumps({'packages': [{'name': 'pyo3-ffi', 'version': '0.29.0',
            'source': 'registry+example', 'manifest_path': str(registry / 'Cargo.toml')}]})
    monkeypatch.setattr(patch.subprocess, 'check_output', metadata)
    report = patch.prepare(crate, {}, offline=True)
    assert report['version'] == '0.29.0'
    assert report['changed_files'] == ['src/ceval.rs', 'src/impl_/mod.rs', 'src/lib.rs', 'src/pystate.rs']
    assert 'extern crate std;' not in (crate / 'vendor/pyo3-ffi/src/lib.rs').read_text()
    assert {name: (registry / name).read_text() for name in original} == original
