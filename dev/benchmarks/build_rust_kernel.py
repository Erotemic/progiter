"""Build an experimental Rust accelerator in a NEW isolated source directory.

Requires Cargo/Rust and the ability to fetch the pinned PyO3 dependency on
first build. Never modifies the running checkout or its native binary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import time

from native_footprint import describe

ROOT = Path(__file__).resolve().parents[2]
PROFILES = ('release', 'stripped', 'fat', 'compact', 'compact-s', 'compact-z')
MODERN_PROFILES = ('release', 'fat', 'compact', 'compact-s', 'compact-z')
IMPLEMENTATIONS = {'rust': 'rust-pyo3', 'rust-ffi': 'rust-ffi', 'c': 'c',
                   'rust-ffi-modern': 'rust-ffi-modern', 'rust-nostd': 'rust-nostd'}
MODERN = frozenset(('rust-ffi-modern', 'rust-nostd'))


def rust_features(implementation, with_pyo3=False):
    if implementation == 'rust':
        return [], ['pyo3-wrapper']
    if implementation == 'rust-ffi':
        if with_pyo3:
            return ['--features', 'raw-kernel'], ['pyo3-wrapper', 'raw-kernel']
        return ['--no-default-features', '--features', 'raw-kernel'], ['raw-kernel']
    if implementation == 'rust-ffi-modern':
        return [], []
    if implementation == 'rust-nostd':
        return ['--features', 'no-std'], ['no-std']
    raise ValueError(f'not a Rust implementation: {implementation}')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_checkout(source, dest):
    """Copy only source and test inputs, not build outputs or local secrets."""
    dest.mkdir(parents=True, exist_ok=False)
    ignore = shutil.ignore_patterns('__pycache__', '*.pyc', '*.so', '*.pyd', '*.dll',
                                    '*.dylib', 'target', 'vendor', '_native_licenses', '*.egg-info', '.pytest_cache')
    for name in ('progiter', 'tests', 'dev/benchmarks', 'dev/devcheck', 'requirements', 'native'):
        if (source / name).is_dir():
            shutil.copytree(source / name, dest / name, ignore=ignore)
    for name in ('setup.py', 'pyproject.toml', 'pytest.ini', 'MANIFEST.in', 'README.rst',
                 'LICENSE', 'GIT_WELL_ARCHIVE_INFO.txt'):
        if (source / name).is_file():
            shutil.copy2(source / name, dest / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True, help='new isolated checkout')
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--implementation', choices=IMPLEMENTATIONS, default='rust')
    parser.add_argument('--profile', choices=PROFILES, default='release',
                        help='Cargo build profile (Rust only)')
    parser.add_argument('--with-pyo3', action='store_true',
                        help='retain high-level PyO3 in the raw kernel as the historical control')
    parser.add_argument('--strip-c', action='store_true',
                        help='strip nonessential symbols from the isolated C binary (Linux only)')
    parser.add_argument('--audit', action='store_true', help='run strict abi3audit on the binary')
    parser.add_argument('--link-map', action='store_true',
                        help='capture linker map in the isolated checkout (Rust, Linux)')
    parser.add_argument('--offline', action='store_true', help='Cargo offline mode')
    parser.add_argument('--lockfile', type=Path, help='reuse Cargo.lock from an earlier Rust build')
    args = parser.parse_args()
    if sys.implementation.name != 'cpython' or sysconfig.get_config_var('Py_GIL_DISABLED'):
        parser.error('native comparison requires conventional CPython')
    if args.with_pyo3 and args.implementation != 'rust-ffi':
        parser.error('--with-pyo3 requires --implementation rust-ffi')
    if args.implementation == 'c' and args.profile != 'release':
        parser.error('--profile applies only to Rust builds')
    if args.strip_c and (args.implementation != 'c' or not sys.platform.startswith('linux')
                         or not shutil.which('strip')):
        parser.error('--strip-c requires C, Linux, and the strip utility')
    if args.implementation == 'rust' and args.profile.startswith('compact'):
        parser.error('panic-abort compact profiles are for the raw FFI candidate only')
    if args.implementation in MODERN and args.profile not in MODERN_PROFILES:
        parser.error('unsupported profile for modern FFI crate')
    if args.implementation == 'rust-nostd' and not args.profile.startswith('compact'):
        parser.error('rust-nostd requires a compact panic-abort profile')
    if args.implementation == 'rust-nostd' and not sys.platform.startswith('linux'):
        parser.error('rust-nostd is currently an experimental Linux build')
    if args.link_map and (args.implementation == 'c' or not sys.platform.startswith('linux')):
        parser.error('--link-map requires Rust and Linux')
    if args.implementation == 'rust-nostd' and not shutil.which('readelf'):
        parser.error('rust-nostd requires readelf for runtime validation')
    if args.implementation.startswith('rust') and not shutil.which('cargo'):
        parser.error('Cargo is required for the Rust experiment')
    out = args.output_dir.resolve()
    source = args.source.resolve()
    if out.exists():
        parser.error('output directory must not already exist')
    # Recursive copying would be possible if output lives under one of the
    # copied directories. Keep all experiments outside the source checkout.
    if out.is_relative_to(source):
        parser.error('output directory must be outside the source checkout')
    if args.lockfile is not None and not args.lockfile.is_file():
        parser.error('lockfile must exist')
    make_checkout(source, out)
    # Windows stable-ABI extension names have no ABI tag; on Unix use .abi3.so.
    suffix = '.pyd' if sys.platform == 'win32' else '.abi3.so'
    target = out / 'progiter' / ('_native' + suffix)
    env = {k: v for k, v in os.environ.items() if not k.startswith('PROGITER_')}
    manifest = {'python': sys.version, 'executable': sys.executable,
                'implementation': args.implementation, 'binary': target.name,
                'source_checkout': str(source), 'python_abi': 'cp310-abi3'}
    start = time.perf_counter()
    if args.implementation.startswith('rust'):
        modern = args.implementation in MODERN
        crate = out / 'dev/benchmarks' / ('rust_kernel_core' if modern else 'rust_kernel')
        shared_raw = out / 'native/rust/src/raw.rs'
        target_dir = out / 'cargo-target'
        env['PYO3_PYTHON'] = sys.executable
        # Avoid silently inheriting a cross-compilation/ABI configuration.
        for key in ('PYO3_CONFIG_FILE', 'PYO3_CROSS', 'PYO3_CROSS_LIB_DIR',
                    'PYO3_CROSS_PYTHON_VERSION', 'PYO3_CROSS_PYTHON_IMPLEMENTATION',
                    'PYO3_NO_PYTHON', 'PYO3_USE_ABI3_FORWARD_COMPATIBILITY',
                    'PYO3_USE_STABLE_ABI_FORWARD_COMPATIBILITY',
                    'UNSAFE_PYO3_SKIP_VERSION_CHECK', 'PYO3_PRINT_CONFIG', 'CARGO_BUILD_TARGET'):
            env.pop(key, None)
        feature_args, features = rust_features(args.implementation, args.with_pyo3)
        cmd = ['cargo', 'rustc' if args.link_map else 'build', '--profile', args.profile, '--target-dir', str(target_dir), *feature_args]
        if args.offline:
            cmd.append('--offline')
        if modern:
            from prepare_core_bindings import prepare
            manifest['ffi_source'] = prepare(crate, env, args.offline)
        if args.lockfile:
            shutil.copy2(args.lockfile, crate / 'Cargo.lock')
        if not (crate / 'Cargo.lock').is_file():
            # Resolve once in the isolated crate, never mutate the source tree.
            # The sweep reuses this exact lockfile for every modern candidate.
            lock_cmd = ['cargo', 'generate-lockfile']
            if args.offline:
                lock_cmd.append('--offline')
            subprocess.run(lock_cmd, cwd=crate, env=env, check=True)
        cmd.append('--locked')
        if args.link_map:
            cmd.extend(['--', '-C', 'link-arg=-Wl,-Map=' + str(out / 'link-map.txt')])
        subprocess.run(cmd, cwd=crate, env=env, check=True)
        filename = ('_native.dll' if sys.platform == 'win32' else
                    'lib_native.dylib' if sys.platform == 'darwin' else 'lib_native.so')
        shutil.copy2(target_dir / args.profile / filename, target)
        tree_cmd = ['cargo', 'tree', '--edges', 'normal', '--prefix', 'none', '--format', '{p}',
                    '--locked', *feature_args]
        if args.offline:
            tree_cmd.append('--offline')
        tree = subprocess.check_output(tree_cmd, cwd=crate, env=env, text=True).splitlines()
        if (args.implementation == 'rust-ffi' and not args.with_pyo3) or modern:
            if any(line.startswith('pyo3 v') for line in tree):
                raise RuntimeError('lean raw kernel unexpectedly depends on high-level PyO3')
        manifest.update(cargo_features=features, cargo_profile=args.profile,
                        cargo_dependency_tree=tree,
                        cargo_command=cmd,
                        cargo_profile_environment={k: v for k, v in env.items()
                                                   if k.startswith('CARGO_PROFILE_')},
                        cargo_encoded_rustflags=env.get('CARGO_ENCODED_RUSTFLAGS'),
                        cargo=subprocess.check_output(['cargo', '--version'], text=True).strip(),
                        rustc=subprocess.check_output(['rustc', '-Vv'], text=True).strip(),
                        cargo_lock_sha256=sha(crate / 'Cargo.lock'),
                        cargo_toml_sha256=sha(crate / 'Cargo.toml'),
                        rust_source_sha256=sha(shared_raw if args.implementation != 'rust' else crate / 'src/pyo3_kernel.rs'),
                        rust_runtime=('no_std' if args.implementation == 'rust-nostd' else 'std'),
                        ffi_version='0.29.0' if modern else '0.27.2',
                        cargo_lock=str((crate / 'Cargo.lock').relative_to(out)),
                        rust_sources={str(p.relative_to(crate)): sha(p) for p in sorted((crate / 'src').glob('*.rs'))},
                        build_rs_sha256=sha(crate / 'build.rs'),
                        rustflags=env.get('RUSTFLAGS'))
        if args.implementation != 'rust':
            manifest['rust_sources']['native/rust/src/raw.rs'] = sha(shared_raw)
        if args.link_map:
            from native_footprint import describe_link_map
            manifest['link_map'] = describe_link_map(out / 'link-map.txt')
    else:
        env['PROGITER_BUILD_NATIVE'] = 'c'
        subprocess.run([sys.executable, 'setup.py', 'build_ext', '--inplace', '--force'],
                       cwd=out, env=env, check=True)
        candidates = [p for p in (out / 'progiter').glob('_native*')
                      if p.name in {'_native.abi3.so', '_native.pyd'}
                      or (p.name.startswith('_native.abi3-') and p.suffix == '.so')]
        if len(candidates) != 1:
            raise RuntimeError(f'Expected a single stable-ABI binary, got {candidates}')
        target = candidates[0]
        manifest['binary'] = target.name
        manifest.update(c_source_sha256=sha(out / 'progiter/_native_src/kernel.c'),
                        cc=env.get('CC'), cflags=env.get('CFLAGS'), ldflags=env.get('LDFLAGS'))
        if args.strip_c:
            manifest['unstripped_footprint'] = describe(target)
            subprocess.run(['strip', '--strip-unneeded', str(target)], check=True)
        manifest['strip_c'] = args.strip_c
    manifest['build_seconds'] = time.perf_counter() - start
    manifest['footprint'] = footprint = describe(target)
    if args.implementation == 'rust-nostd':
        from native_footprint import check_minimal_runtime
        check_minimal_runtime(footprint, manifest.get('link_map'))
        manifest['minimal_runtime_check'] = 'passed'
    manifest['binary_sha256'] = footprint['binary_sha256']
    manifest['binary_bytes'] = footprint['binary_bytes']
    if args.audit:
        subprocess.run([sys.executable, '-m', 'abi3audit', '--strict',
                        '--assume-minimum-abi3', '3.10', str(target)], check=True)
        manifest['abi3audit'] = 'passed'
    # Verify identity and actual automatic selection, not just importability.
    expected = IMPLEMENTATIONS[args.implementation]
    subprocess.run([sys.executable, '-I', '-c', '''
import sys
sys.path.insert(0, sys.argv[1])
import progiter
assert 'progiter._native' not in sys.modules
p = progiter.ProgIter(range(20000), mode='silent')
it = iter(p)
assert next(it) == 0
assert type(p._hot).__module__ == 'progiter._native'
from progiter import _native
assert _native.KERNEL_ABI == 1 and _native.IMPLEMENTATION == sys.argv[2]
assert _native.PYTHON_ABI == 'cp310-abi3'
assert sum(it) == sum(range(1, 20000)) and p.n == 20000
''', str(out), expected], env=env, cwd=out, check=True)
    (out / 'native-build.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(f'Built {expected} in {out}; run the parity suite before benchmarking.')


if __name__ == '__main__':
    main()
