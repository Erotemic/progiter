"""Build the maintained no_std ABI3 extension; invoked only on explicit opt-in.

No runtime import depends on these helpers. Linux only until other targets are
qualified. Never edit the Cargo cache or the source checkout; never replace a
working extension with an unvalidated binary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import sysconfig
import tempfile

from _progiter_ffi_prepare import prepare
from _progiter_native_footprint import describe, check_minimal_runtime

ROOT = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_environment():
    # Do not accidentally change the ABI floor, target, or tested release
    # profile via a user's unrelated Rust/PyO3 configuration.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('PYO3_', 'CARGO_PROFILE_', 'PROGITER_'))
           and k not in {'CARGO_BUILD_TARGET', 'CARGO_ENCODED_RUSTFLAGS',
                         'RUSTFLAGS', 'UNSAFE_PYO3_SKIP_VERSION_CHECK'}
           and not (k.startswith('CARGO_TARGET_') and k.endswith('_RUSTFLAGS'))}
    env['PYO3_PYTHON'] = sys.executable
    return env


def check_platform():
    if not sys.platform.startswith('linux'):
        raise RuntimeError('Rust ABI3 qualification currently targets Linux; use PROGITER_BUILD_NATIVE=0 for the portable wheel or =c for the reference build')
    if sys.implementation.name != 'cpython' or sysconfig.get_config_var('Py_GIL_DISABLED'):
        raise RuntimeError('Rust ABI3 requires conventional CPython')
    for tool in ('cargo', 'rustc', 'readelf'):
        if not shutil.which(tool):
            raise RuntimeError(f'Rust ABI3 build requires {tool}; use PROGITER_BUILD_NATIVE=0 for a compiler-free wheel')


def collect_licenses(metadata, destination):
    """Copy actual registry notices; not guessed license text.

    Include build dependencies conservatively too. Final distribution still
    needs a review of the linked toolchain/core/compiler_builtins notices.
    """
    destination.mkdir()
    records = []
    for package in metadata['packages']:
        if package['name'] == 'progiter-native':
            continue
        root = Path(package['manifest_path']).parent
        license_files = sorted(p for p in root.iterdir() if p.is_file() and
                               p.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE', 'COPYRIGHT', 'UNLICENSE')))
        if not license_files:
            raise RuntimeError(f'No license file found in {package["name"]}; review before distributing')
        subdir = destination / f'{package["name"]}-{package["version"]}'
        subdir.mkdir()
        for path in license_files:
            shutil.copy2(path, subdir / path.name)
        records.append({'name': package['name'], 'version': package['version'],
                        'license': package.get('license'),
                        'files': [f'{subdir.name}/{p.name}' for p in license_files]})
    return records


def smoke(binary, env):
    # Load only the new binary, under its actual module init name. Exercise
    # direct iteration without accidentally finding an old in-place package.
    subprocess.run([sys.executable, '-I', '-S', '-B', '-c', '''
import importlib.util, sys
spec = importlib.util.spec_from_file_location('_native', sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
assert m.KERNEL_ABI == 1 and m.PYTHON_ABI == 'cp310-abi3'
assert m.IMPLEMENTATION == 'rust-nostd'
s = m.State(2**63 - 1, 2**63 + 10, False)
assert list(m.Kernel(s, iter([1, 2]), lambda: None)) == [1, 2]
assert s.count == 2**63 + 1
''', str(binary)], check=True, env=env, timeout=30)


def build(output, *, offline=False):
    check_platform()
    output = Path(output).resolve()
    if output.name != '_native.abi3.so':
        raise ValueError(f'expected Linux stable-ABI extension name, got {output.name}')
    output.parent.mkdir(parents=True, exist_ok=True)
    env = build_environment()
    rustc = subprocess.check_output(['rustc', '-Vv'], env=env, text=True)
    host = next(line.split(': ', 1)[1] for line in rustc.splitlines() if line.startswith('host: '))
    # Explicit host target avoids an inherited cargo build.target and makes
    # the generated artifact location deterministic. No cross-compilation yet.
    if '-linux-' not in host:
        raise RuntimeError(f'not a Linux Rust host: {host}')
    with tempfile.TemporaryDirectory(prefix='progiter-native-') as tmp:
        stage = Path(tmp)
        crate = stage / 'rust'
        shutil.copytree(ROOT / 'rust', crate,
                        ignore=shutil.ignore_patterns('vendor', 'target', '__pycache__'))
        expected = json.loads((crate / 'ffi-source-lock.json').read_text())
        ffi = prepare(crate, env, offline, expected=expected,
                      resolver_dir=stage / 'resolver')
        lock = crate / 'Cargo.lock'
        lock_hash = sha(lock)
        common = ['--locked'] + (['--offline'] if offline else [])
        target = stage / 'target'
        command = ['cargo', 'build', '--release', '--target', host,
                   '--target-dir', str(target), *common]
        subprocess.run(command, cwd=crate, env=env, check=True)
        if sha(lock) != lock_hash:
            raise RuntimeError('Cargo changed the committed lockfile')
        binary = target / host / 'release/lib_native.so'
        footprint = describe(binary)
        check_minimal_runtime(footprint)
        smoke(binary, env)
        metadata = json.loads(subprocess.check_output(
            ['cargo', 'metadata', '--format-version', '1', *common],
            cwd=crate, env=env, text=True))
        if any(p['name'] == 'pyo3' for p in metadata['packages']):
            raise RuntimeError('high-level PyO3 is not part of the maintained kernel')
        licenses = stage / 'licenses'
        license_records = collect_licenses(metadata, licenses)
        report = {'implementation': 'rust-nostd', 'python_abi': 'cp310-abi3',
                  'rust_runtime': 'no_std', 'cargo_lock_sha256': lock_hash,
                  'rustc': rustc, 'host': host, 'machine': platform.machine(),
                  'source_sha256': {p.name: sha(p) for p in (crate / 'src').glob('*.rs')},
                  'ffi_source_lock_sha256': sha(crate / 'ffi-source-lock.json'),
                  'ffi_version': ffi['version'], 'minimal_runtime_check': 'passed',
                  'footprint': footprint, 'licenses': license_records}
        # Stage the successfully built, smoke-tested artifact and notices.
        # The wheel builder separately ensures only one native binary is included.
        notices = output.parent / '_native_licenses'
        if notices.exists():
            shutil.rmtree(notices)
        shutil.copytree(licenses, notices)
        (notices / 'build-provenance.json').write_text(json.dumps(report, indent=2) + '\n')
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix='_kernel-', delete=False) as file:
            temp = Path(file.name)
        try:
            shutil.copy2(binary, temp)
            os.replace(temp, output)
        finally:
            temp.unlink(missing_ok=True)
    print(f'Built {output}: {footprint["binary_bytes"]} bytes, cp310-abi3, no_std')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    build(args.output, offline=args.offline)
