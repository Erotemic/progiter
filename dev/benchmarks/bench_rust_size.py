"""Build, audit, test, and compare isolated ABI3 Rust size profiles on Linux.

Never modifies the production extension. Reports include build and binary
identities, actual file/DEFLATE sizes, ELF sections, startup and iteration
measurements. No candidate is selected for production automatically.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys

from build_rust_kernel import IMPLEMENTATIONS, MODERN, PROFILES, ROOT

HERE = Path(__file__).resolve().parent


def candidate_specs(profiles, wrapper=True):
    # The C control is stripped so the Rust symbol stripping comparison is
    # fair. Its original size and sections are captured in the same manifest.
    specs = [('baseline', 'c', ['--strip-c'])]
    if wrapper:
        specs.append(('wrapper', 'rust-ffi', ['--with-pyo3', '--profile', 'release']))
    specs.extend((f'ffi-{profile}', 'rust-ffi', ['--profile', profile])
                 for profile in profiles)
    return specs



def minimal_specs(size_profiles=False):
    # Isolate the changes: binding version/narrowing, panic strategy, then
    # removal of the target standard library at the same profile settings.
    # Build the highest-risk candidate first, so a compiler error does not
    # require building every control before it is discovered.
    specs = [('nostd', 'rust-nostd', ['--profile', 'compact']),
             ('baseline', 'c', ['--strip-c']),
             ('ffi-fat', 'rust-ffi', ['--profile', 'fat']),
             ('modern-fat', 'rust-ffi-modern', ['--profile', 'fat']),
             ('modern-abort', 'rust-ffi-modern', ['--profile', 'compact'])]
    if size_profiles:
        specs.extend((f'nostd-{level}', 'rust-nostd', ['--profile', f'compact-{level}'])
                     for level in ('s', 'z'))
    return specs


def validate_minimal_sweep(report):
    builds = [record['native_identity']['build'] for name, record in report['steady'].items()
              if name != 'baseline']
    if len({b['rust_source_sha256'] for b in builds}) != 1:
        raise ValueError('minimal sweep did not use identical raw kernel source')
    modern = [b for b in builds if b.get('ffi_version') == '0.29.0']
    if len(modern) < 3 or len({b['cargo_lock_sha256'] for b in modern}) != 1:
        raise ValueError('minimal sweep did not reuse the same modern Cargo.lock')
    if any(b['ffi_source']['patched_sha256'] != modern[0]['ffi_source']['patched_sha256']
           for b in modern):
        raise ValueError('minimal sweep did not use identical narrowed FFI source')
    minimal = [b for b in modern if b.get('rust_runtime') == 'no_std']
    if not minimal or any(b.get('minimal_runtime_check') != 'passed' for b in minimal):
        raise ValueError('missing no_std artifact validation')


def summarize(report):
    steady = report['steady']
    baseline = steady['baseline']
    base_build = baseline['native_identity']['build']
    base_footprint = base_build['footprint']
    rows = {}
    for label, record in steady.items():
        build = record['native_identity']['build']
        footprint = build['footprint']
        if build.get('abi3audit') != 'passed':
            raise ValueError(f'{label} does not have a recorded ABI audit')
        selected = record['native_identity']
        binary = Path(selected['loaded_binary']).name
        if selected['binaries'][binary] != footprint['binary_sha256']:
            raise ValueError(f'{label} measured binary does not match footprint')
        if selected.get('python_abi') != 'cp310-abi3':
            raise ValueError(f'{label} did not measure a stable-ABI kernel')
        ratios = {}
        for workload, matrix in record['matrix'].items():
            for mode in ('default', 'homogeneous', 'fixed256'):
                name = 'progiter.auto.' + mode
                value = matrix['summary'][name]['paired_overhead_ns_per_item']['median']
                ref = baseline['matrix'][workload]['summary'][name]['paired_overhead_ns_per_item']['median']
                if ref > 0 and value > 0:
                    ratios[f'{workload}/{mode}'] = value / ref
        extension = report['cold'][f'{label}/auto/extension/0']['summary_ns']['extension_import_ns']['median']
        base_extension = report['cold']['baseline/auto/extension/0']['summary_ns']['extension_import_ns']['median']
        row = dict(implementation=selected['implementation'], profile=build.get('cargo_profile'),
                   binary_bytes=footprint['binary_bytes'], deflate_bytes=footprint['deflate_bytes'],
                   binary_vs_c=footprint['binary_bytes'] / base_footprint['binary_bytes'],
                   deflate_vs_c=footprint['deflate_bytes'] / base_footprint['deflate_bytes'],
                   extension_import_us=extension / 1000, extension_import_vs_c=extension / base_extension,
                   package_import_us=report['cold'][f'{label}/auto/extension/0']['summary_ns']['import_ns']['median'] / 1000,
                   median_overhead_ratio=statistics.median(ratios.values()) if ratios else None,
                   max_overhead_ratio=max(ratios.values()) if ratios else None,
                   compared_cells=len(ratios), overhead_ratios=ratios,
                   sections=footprint.get('elf'), build_seconds=build.get('build_seconds'),
                   rust_runtime=build.get('rust_runtime'), ffi_version=build.get('ffi_version'),
                   minimal_runtime_check=build.get('minimal_runtime_check'),
                   link_map=build.get('link_map'))
        # A provisional screening rule, not a statistical equivalence test.
        row['within_10pct_all_cells'] = (len(ratios) == 3 * len(baseline['matrix'])
                                        and max(ratios.values(), default=float('inf')) <= 1.10)
        rows[label] = row
    return {'schema_version': 1, 'baseline': 'baseline',
            'unstripped_c': base_build.get('unstripped_footprint'), 'variants': rows,
            'steady_order': report.get('steady_order')}


def show(summary):
    print('\nABI3 native size and timing comparison (lower is better)')
    print(f'{"variant":18} {"KiB":>9} {"deflate KiB":>12} {"load us":>10} '
          f'{"median/C":>10} {"worst/C":>10} {"<=10%":>8}')
    for name, row in summary['variants'].items():
        median = row['median_overhead_ratio']
        worst = row['max_overhead_ratio']
        print(f'{name:18} {row["binary_bytes"]/1024:9.1f} {row["deflate_bytes"]/1024:12.1f} '
              f'{row["extension_import_us"]:10.1f} '
              f'{median if median is not None else float("nan"):10.3f} '
              f'{worst if worst is not None else float("nan"):10.3f} '
              f'{"yes" if row["within_10pct_all_cells"] else "no":>8}')
    if summary['unstripped_c']:
        print(f'Unstripped C: {summary["unstripped_c"]["binary_bytes"]/1024:.1f} KiB')
    print('Ratios compare within-checkout paired median overheads, not paired cross-process trials.')
    print('Repeat finalist and C with a different --seed before drawing conclusions about small differences.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, help='new directory outside the source checkout')
    parser.add_argument('--profile', choices=PROFILES, action='append', help='Rust profiles (default: all)')
    parser.add_argument('--no-wrapper', action='store_true', help='omit the historical high-level dependency control')
    parser.add_argument('--minimal-runtime', action='store_true',
                        help='compare 0.27 std, narrowed 0.29 std, and 0.29 no_std builds')
    parser.add_argument('--size-profiles', action='store_true',
                        help='also compare no_std compact-s and compact-z (minimal-runtime only)')
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--python', action='append', dest='pythons',
                        help='also smoke-test each no_std binary with this interpreter (repeatable)')
    parser.add_argument('--items', type=int, default=1_000_000)
    parser.add_argument('--repeat', type=int, default=9)
    parser.add_argument('--cold-repeat', type=int, default=7)
    parser.add_argument('--seed', type=int, default=17)
    parser.add_argument('--quick', action='store_true', help='range/empty only (not final qualification)')
    parser.add_argument('--show', type=Path, help='summarize existing bench_kernel results.json')
    args = parser.parse_args()
    if args.show:
        report = json.loads(args.show.read_text())
        if any(r['native_identity']['implementation'] == 'rust-nostd' for r in report['steady'].values()):
            validate_minimal_sweep(report)
        show(summarize(report))
        return
    if not sys.platform.startswith('linux'):
        parser.error('the stripped-C footprint comparison currently targets Linux')
    if args.output_dir is None:
        parser.error('--output-dir is required')
    if args.items < 16384 or args.repeat < 1 or args.cold_repeat < 1:
        parser.error('require at least 16384 items and positive repetitions')
    if args.minimal_runtime and args.profile:
        parser.error('--minimal-runtime chooses its own controlled profiles')
    if (args.size_profiles or args.pythons) and not args.minimal_runtime:
        parser.error('--size-profiles and --python require --minimal-runtime')
    profiles = args.profile or list(PROFILES)
    if len(set(profiles)) != len(profiles):
        parser.error('profiles must be unique')
    out = args.output_dir.resolve()
    if out.exists() or out.is_relative_to(ROOT):
        parser.error('output directory must be new and outside the repository')
    # The profile sweep is controlled; don't silently override profile settings.
    overrides = sorted(k for k in os.environ if k.startswith('CARGO_PROFILE_'))
    if overrides:
        parser.error(f'unset Cargo profile overrides before comparison: {overrides}')
    env = {k: v for k, v in os.environ.items() if not k.startswith('PROGITER_')}
    out.mkdir(parents=True)
    if args.minimal_runtime:
        specs = minimal_specs(args.size_profiles)
        first = 'nostd'
    else:
        specs = candidate_specs(profiles, not args.no_wrapper)
        first = f'ffi-{profiles[0]}'
    modern_lock = None
    for label, implementation, options in specs:
        root = out / label
        command = [sys.executable, str(HERE / 'build_rust_kernel.py'),
                   '--implementation', implementation, '--output-dir', str(root), '--audit', *options]
        if args.offline and implementation != 'c':
            command.append('--offline')
        if args.minimal_runtime and implementation != 'c':
            command.append('--link-map')
        if implementation in MODERN and modern_lock is not None:
            command.extend(['--lockfile', str(modern_lock)])
        subprocess.run(command, cwd=ROOT, env=env, check=True)
        if implementation in MODERN and modern_lock is None:
            modern_lock = root / 'dev/benchmarks/rust_kernel_core/Cargo.lock'
            # Compact copy for reproducible reruns; not a Cargo build directory.
            (out / 'modern-Cargo.lock').write_bytes(modern_lock.read_bytes())
        debug_env = dict(env, PYTHONMALLOC='debug')
        test_command = [sys.executable, '-m', 'pytest', '-q', '-rs',
                        '-o', 'addopts=', 'tests/test_kernel.py', 'tests/test_native_hardening.py',
                        'tests/test_release_contract.py']
        # Preserve output in compact form; fail before benchmarking a broken candidate.
        with (out / f'{label}-parity.txt').open('w') as log:
            result = subprocess.run(test_command, cwd=root, env=debug_env,
                                    stdout=log, stderr=subprocess.STDOUT)
        print((out / f'{label}-parity.txt').read_text(), end='', flush=True)
        result.check_returncode()
        if implementation == 'rust-nostd' and args.pythons:
            verify_cmd = [sys.executable, str(HERE / 'verify_abi3.py'), str(root),
                          '--expect', 'rust-nostd', '--output', str(out / f'{label}-abi3.json')]
            for executable in args.pythons:
                verify_cmd.extend(['--python', executable])
            subprocess.run(verify_cmd, cwd=ROOT, env=env, check=True)
    expected = {label: IMPLEMENTATIONS[impl] for label, impl, _ in specs}
    command = [sys.executable, str(HERE / 'bench_kernel.py'), '--checkout', str(out / first),
               '--baseline', str(out / 'baseline'), '--expect', f'current={expected[first]}',
               '--expect', 'baseline=c', '--require-native', '--require-abi3', '--cold-no-site',
               '--shuffle-checkouts', '--seed', str(args.seed), '--items', str(args.items),
               '--repeat', str(args.repeat), '--cold-repeat', str(args.cold_repeat),
               '--output', str(out / 'results.json')]
    for label, _, _ in specs:
        if label not in ('baseline', first):
            command.extend(['--variant', f'{label}={out / label}', '--expect', f'{label}={expected[label]}'])
    if not args.quick:
        command.append('--full')
    # Do not time with the debug allocator used for parity tests.
    env.pop('PYTHONMALLOC', None)
    subprocess.run(command, cwd=ROOT, env=env, check=True)
    summary = summarize(json.loads((out / 'results.json').read_text()))
    # bench_kernel labels its primary checkout 'current'. Retain an explicit
    # mapping rather than changing the shared benchmark's report schema.
    summary['current_profile_directory'] = first
    if args.minimal_runtime:
        validate_minimal_sweep(json.loads((out / 'results.json').read_text()))
    (out / 'summary.json').write_text(json.dumps(summary, indent=2, allow_nan=False) + '\n')
    show(summary)


if __name__ == '__main__':
    main()
