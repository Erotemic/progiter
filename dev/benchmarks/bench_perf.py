"""Reproducible ProgIter performance matrix (stdlib only; optional competitors).

Run from a checkout, or use --checkout to benchmark another source tree.
Reports record all randomized paired trials, source identity and environment.
The candidate/native implementations are research tools, not public backends.
"""
from __future__ import annotations

import argparse
import contextlib
import dis
import hashlib
import importlib.metadata
import importlib.util
import inspect
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import sysconfig
import time


SCHEMA = 1
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError('must be positive')
    return value


def git(checkout, *args):
    try:
        return subprocess.check_output(['git', '-C', str(checkout), *args],
                                       text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def package_hash(checkout):
    digest = hashlib.sha256()
    for p in sorted((checkout / 'progiter').rglob('*.py')):
        digest.update(p.relative_to(checkout).as_posix().encode() + b'\0')
        digest.update(p.read_bytes() + b'\0')
    return digest.hexdigest()


def read_text(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def metadata(checkout):
    cpuinfo = read_text('/proc/cpuinfo') or ''
    cpu_model = next((line.split(':', 1)[1].strip() for line in cpuinfo.splitlines()
                      if line.startswith('model name') and ':' in line), platform.processor())
    affinity = sorted(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else None
    return {
        'python': sys.version, 'implementation': platform.python_implementation(),
        'executable': sys.executable, 'platform': platform.platform(),
        'machine': platform.machine(), 'cpu_model': cpu_model,
        'logical_cpus': os.cpu_count(), 'cpu_affinity': affinity,
        'cpu_governor': read_text('/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor'),
        'gil_enabled': getattr(sys, '_is_gil_enabled', lambda: True)(),
        'py_debug': sysconfig.get_config_var('Py_DEBUG'),
        'python_cc': sysconfig.get_config_var('CC'),
        'python_cflags': sysconfig.get_config_var('CFLAGS'),
        'progressbar_disable_fastpath': os.environ.get('PROGRESSBAR_DISABLE_FASTPATH'),
        'clock_resolution_s': time.get_clock_info('perf_counter').resolution,
        'checkout': str(checkout), 'git_head': git(checkout, 'rev-parse', 'HEAD'),
        'git_status': git(checkout, 'status', '--porcelain'),
        'archive_info': read_text(checkout / 'GIT_WELL_ARCHIVE_INFO.txt'),
        'package_source_sha256': package_hash(checkout),
        'harness_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }


def consume_empty(iterable):
    for _ in iterable:
        pass


def consume_arithmetic(iterable):
    checksum = 0
    for item in iterable:
        checksum ^= (item * 17 + 11) & 0xffff
    return checksum


def consume_hash(iterable):
    checksum = 0
    for item in iterable:
        checksum ^= hashlib.blake2b(item.to_bytes(8, 'little'), digest_size=8).digest()[0]
    return checksum


BODIES = {'empty': consume_empty, 'arithmetic': consume_arithmetic, 'hash': consume_hash}


def source_factory(name, items):
    if name == 'range':
        return lambda: range(items)
    if name == 'list':
        data = list(range(items))
        return lambda: data
    if name == 'generator':
        return lambda: (i for i in range(items))
    raise ValueError(name)


def distribution(values):
    median = statistics.median(values)
    return {'median': median, 'mad': statistics.median(abs(x - median) for x in values),
            'min': min(values), 'max': max(values)}


def summarize(samples):
    bare = samples['bare']
    return {name: {'ns_per_item': distribution(values),
                   'paired_overhead_ns_per_item': distribution([a - b for a, b in zip(values, bare)])}
            for name, values in samples.items()}


def load_package(checkout):
    sys.path.insert(0, str(checkout))
    from progiter import ProgIter, ProgressManager, __version__
    import progiter
    if Path(progiter.__file__).resolve().parent != (checkout / 'progiter').resolve():
        raise RuntimeError('Imported ProgIter from the wrong checkout: ' + progiter.__file__)
    return ProgIter, ProgressManager, __version__


def load_native(path):
    if path is None:
        return None
    if platform.python_implementation() != 'CPython':
        raise RuntimeError('Native experiment requires CPython')
    if sysconfig.get_config_var('Py_GIL_DISABLED') or not getattr(sys, '_is_gil_enabled', lambda: True)():
        raise RuntimeError('Native experiment is not validated on free-threaded CPython')
    sys.path.insert(0, str(path.resolve()))
    import _progiter_probe
    if Path(_progiter_probe.__file__).resolve().parent != path.resolve():
        raise RuntimeError('Imported the native experiment from the wrong directory')
    return _progiter_probe


def make_cases(ProgIter, ProgressManager, variants, stream, items, full, competitors):
    # Factories receive a fresh source each trial; setup occurs outside timing.
    # Keep manager objects alive through each task; use the explicit backend.
    cases = {'bare': lambda source: source}
    parameters = inspect.signature(ProgIter).parameters
    supports_mode = 'mode' in parameters
    options = {'default': {}, 'disabled': {'enabled': False},
               'homogeneous': {'homogeneous': True},
               'fixed256': {'adjust': False, 'freq': 256}}
    if supports_mode:
        options.update(log={'mode': 'log'}, silent={'mode': 'silent'},
                       jsonl={'mode': 'jsonl'}, terminal={'mode': 'terminal', 'ncols': 80})
    if full:
        options['per_item'] = {'homogeneous': False}
        if 'max_probe_items' in parameters:
            for cap in (4, 16, 64):
                options[f'cap{cap}'] = {'max_probe_items': cap}
        if 'event_sink' in parameters:
            options['callback'] = {'event_sink': lambda event: None}
    for name, opts in options.items():
        cases[f'progiter.{name}'] = lambda source, opts=opts: ProgIter(source, total=items, stream=stream, **opts)
    if full:
        cases['manager.plain'] = lambda source: ProgressManager(backend='progiter', stream=stream)(source, total=items)
    for name, cls in variants.items():
        for policy in ('default', 'homogeneous', 'fixed256'):
            opts = options[policy]
            cases[f'candidate.{name}.{policy}'] = (
                lambda source, cls=cls, opts=opts: cls(source, total=items, stream=stream, **opts))
    versions = {}
    unavailable = {}
    if competitors:
        # Optional adapters are validated by the same preflight as core cases.
        # Unsupported versions are explicit errors, never silently timed as bare loops.
        try:
            from tqdm import tqdm
        except ImportError as exc:
            unavailable['tqdm'] = str(exc)
        else:
            versions['tqdm'] = importlib.metadata.version('tqdm')
            cases['tqdm'] = lambda source: tqdm(source, total=items, file=stream, disable=False, mininterval=2.0)
        try:
            from rich.console import Console
            from rich.progress import track
        except ImportError as exc:
            unavailable['rich'] = str(exc)
        else:
            versions['rich'] = importlib.metadata.version('rich')
            console = Console(file=stream, force_terminal=False)
            cases['rich.track'] = lambda source: track(source, total=items, console=console)
            if full:
                cases['manager.rich'] = lambda source: ProgressManager(backend='rich', stream=stream)(source, total=items)
        try:
            from progressbar import ProgressBar, progressbar
        except ImportError as exc:
            unavailable['progressbar2'] = str(exc)
        else:
            versions['progressbar2'] = importlib.metadata.version('progressbar2')
            # Benchmark the idiomatic shortcut; recent progressbar2 releases
            # select an optimized renderer only through this entry point.
            cases['progressbar2'] = lambda source: progressbar(source, max_value=items, fd=stream)
            if full:
                cases['progressbar2.class'] = lambda source: ProgressBar(max_value=items, fd=stream)(source)
            try:
                versions['speedups'] = importlib.metadata.version('speedups')
            except importlib.metadata.PackageNotFoundError:
                pass
        try:
            from alive_progress import alive_it
        except ImportError as exc:
            unavailable['alive-progress'] = str(exc)
        else:
            versions['alive-progress'] = importlib.metadata.version('alive-progress')
            cases['alive-progress'] = lambda source: alive_it(source, total=items, file=stream,
                                                            force_tty=False, enrich_print=False)
        try:
            import enlighten
        except ImportError as exc:
            unavailable['enlighten'] = str(exc)
        else:
            # Enlighten's manual counter is not a drop-in iterator. Benchmarking
            # it here would conflate a distinct operation with wrapping a source.
            versions['enlighten'] = importlib.metadata.version('enlighten')
            unavailable['enlighten.iterator'] = 'manual-counter API; excluded from iterator matrix'
    return cases, versions, unavailable


def run_matrix(cases, source, consume, items, repeat, warmup, seed):
    expected = consume(source())
    names = list(cases)
    samples = {name: [] for name in names}
    orders = []
    rng = random.Random(seed)
    # Validate all adapters with a real source first. Errors are not hidden.
    for name, create in cases.items():
        wrapped = create(source())
        count = 0
        for index, value in enumerate(wrapped):
            if value != index:
                raise RuntimeError(f'{name} did not preserve source order/content')
            count += 1
        if count != items:
            raise RuntimeError(f'{name} did not preserve source length')
        if (name.startswith(('progiter.', 'candidate.', 'manager.')) and
                name != 'progiter.disabled'):
            if hasattr(wrapped, 'status') and (wrapped.status != 'completed' or wrapped.n != items):
                raise RuntimeError(f'{name} did not complete with the correct count')
    for trial in range(warmup + repeat):
        order = names.copy()
        rng.shuffle(order)
        if trial >= warmup:
            orders.append(order)
        for name in order:
            wrapped = cases[name](source())
            start = time.perf_counter_ns()
            value = consume(wrapped)
            elapsed = time.perf_counter_ns() - start
            if value != expected:
                raise RuntimeError(f'{name}: result changed during benchmark')
            if trial >= warmup:
                samples[name].append(elapsed / items)
    return {'samples_ns_per_item': samples, 'orders': orders, 'summary': summarize(samples)}


def startup(checkout, repeat):
    # Fresh interpreter, but measure only import inside it (not process launch).
    code = ('import sys,time; sys.path.insert(0,sys.argv[1]); '
            't=time.perf_counter_ns(); import progiter; '
            'print(time.perf_counter_ns()-t)')
    values = []
    for _ in range(repeat):
        output = subprocess.check_output([sys.executable, '-I', '-c', code, str(checkout)], text=True)
        values.append(int(output.strip()) / 1e6)
    return {'samples_ms': values, 'summary_ms': distribution(values)}


def bytecode(cls):
    # Adaptive bytecode is a CPython implementation detail. PyPy 3.11
    # exposes the keyword but lacks the adaptive code array.
    kw = {}
    if (platform.python_implementation() == 'CPython' and
            'adaptive' in inspect.signature(dis.get_instructions).parameters):
        kw['adaptive'] = True
    return [{'offset': op.offset, 'op': op.opname, 'arg': op.argrepr}
            for op in dis.get_instructions(cls._iterate, **kw)]


def run(args):
    checkout = args.checkout.resolve()
    if not (checkout / 'progiter' / '__init__.py').is_file():
        raise RuntimeError('checkout must be the root of a ProgIter source tree')
    overrides = sorted(k for k in os.environ if k.startswith('PROGITER_'))
    if overrides:
        raise RuntimeError('Unset benchmark-affecting environment variables: ' + ', '.join(overrides))
    ProgIter, ProgressManager, version = load_package(checkout)
    native = load_native(args.native_dir)
    variants = {}
    if not args.no_candidates:
        from iteration_candidates import candidates
        variants = candidates(ProgIter, native)
    elif native is not None:
        raise RuntimeError('--native-dir requires candidates')
    sources = args.source or (['range', 'list', 'generator'] if args.full else ['range'])
    bodies = args.body or (['empty', 'arithmetic', 'hash'] if args.full else ['empty', 'arithmetic'])
    result = {'schema_version': SCHEMA, 'environment': metadata(checkout),
              'progiter_version': version, 'items': args.items, 'repeat': args.repeat,
              'warmup': args.warmup, 'seed': args.seed, 'matrix': {},
              'native_module': str(Path(native.__file__).resolve()) if native else None,
              'native_sha256': hashlib.sha256(Path(native.__file__).read_bytes()).hexdigest() if native else None,
              'candidate_source_sha256': hashlib.sha256((HERE / 'iteration_candidates.py').read_bytes()).hexdigest(),
              'native_source_sha256': hashlib.sha256((HERE / 'native' / 'probe.c').read_bytes()).hexdigest() if native else None,
              'native_build': json.loads((args.native_dir / 'native_build.json').read_text())
              if native and (args.native_dir / 'native_build.json').is_file() else None,
              'timing_scope': 'iteration through exhaustion; source and wrapper construction excluded; rendering included',
              'refresh_note': 'competitors have different refresh policies; not a controlled latency comparison'}
    with open(os.devnull, 'w') as stream, contextlib.redirect_stdout(stream):
        cases, versions, unavailable = make_cases(ProgIter, ProgressManager, variants, stream,
                                                   args.items, args.full, not args.no_competitors)
        if args.case:
            wanted = set(args.case) | {'bare'}
            missing = wanted - cases.keys()
            if missing:
                raise RuntimeError('Unknown or unavailable benchmark cases: ' + ', '.join(sorted(missing)))
            cases = {name: factory for name, factory in cases.items() if name in wanted}
        result['competitor_versions'] = versions
        result['unavailable_competitors'] = unavailable
        for source_name in sources:
            source = source_factory(source_name, args.items)
            for body in bodies:
                key = f'{source_name}/{body}'
                result['matrix'][key] = run_matrix(cases, source, BODIES[body], args.items,
                                                   args.repeat, args.warmup, args.seed)
    if not args.no_startup:
        result['startup'] = startup(checkout, args.repeat)
    result['bytecode'] = bytecode(ProgIter)
    return result


def show(report):
    if report['schema_version'] != SCHEMA:
        raise ValueError('incompatible report schema')
    env = report['environment']
    print(env['python'])
    print(env['cpu_model'])
    print(f"{report['items']} items, {report['repeat']} repetitions; paired overhead = trial minus bare trial")
    for workload, matrix in report['matrix'].items():
        print(f'\n{workload}')
        print(f'{"case":40} {"ns/item":>10} {"overhead":>10} {"MAD":>10}')
        for case, row in matrix['summary'].items():
            overhead = row['paired_overhead_ns_per_item']
            print(f'{case:40} {row["ns_per_item"]["median"]:10.2f} '
                  f'{overhead["median"]:10.2f} {overhead["mad"]:10.2f}')
    if 'startup' in report:
        print(f'\nFresh interpreter import: {report["startup"]["summary_ms"]["median"]:.3f} ms median')


def compare(before, after):
    if before['schema_version'] != SCHEMA or after['schema_version'] != SCHEMA:
        raise ValueError('incompatible report schema')
    differences = [k for k in ('items', 'repeat', 'warmup', 'seed') if before[k] != after[k]]
    for k in ('python', 'implementation', 'machine', 'cpu_model', 'cpu_affinity', 'gil_enabled'):
        if before['environment'][k] != after['environment'][k]:
            differences.append('environment.' + k)
    if before['environment']['harness_sha256'] != after['environment']['harness_sha256']:
        differences.append('harness_sha256')
    if before['matrix'].keys() != after['matrix'].keys():
        differences.append('workloads')
    if before['competitor_versions'] != after['competitor_versions']:
        differences.append('competitor_versions')
    if differences:
        print('WARNING: unmatched settings: ' + ', '.join(differences))
    print('Workload / case | before ns/item | after ns/item | change ns/item | overhead change ns/item')
    print('--- | ---: | ---: | ---: | ---:')
    for workload in sorted(before['matrix'].keys() & after['matrix'].keys()):
        a = before['matrix'][workload]['summary']
        b = after['matrix'][workload]['summary']
        for case in sorted(a.keys() & b.keys()):
            old, new = a[case]['ns_per_item']['median'], b[case]['ns_per_item']['median']
            overhead = (b[case]['paired_overhead_ns_per_item']['median'] -
                        a[case]['paired_overhead_ns_per_item']['median'])
            print(f'{workload} / {case} | {old:.2f} | {new:.2f} | {new-old:+.2f} | {overhead:+.2f}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('run', help='run a benchmark matrix and write JSON')
    p.add_argument('--checkout', type=Path, default=ROOT)
    p.add_argument('--items', type=positive, default=200_000)
    p.add_argument('--repeat', type=positive, default=7)
    p.add_argument('--warmup', type=positive, default=2)
    p.add_argument('--seed', type=int, default=0)
    p.add_argument('--full', action='store_true', help='add sources, bodies, modes and manager cases')
    p.add_argument('--source', choices=['range', 'list', 'generator'], action='append')
    p.add_argument('--body', choices=list(BODIES), action='append')
    p.add_argument('--case', action='append', help='restrict to a named case; bare is always included')
    p.add_argument('--native-dir', type=Path, help='directory from build_native_probe.py')
    p.add_argument('--no-competitors', action='store_true')
    p.add_argument('--no-candidates', action='store_true')
    p.add_argument('--no-startup', action='store_true')
    p.add_argument('--output', type=Path, help='JSON output path (default stdout)')
    s = commands.add_parser('show', help='print a compact report from JSON')
    s.add_argument('report', type=Path)
    c = commands.add_parser('compare', help='compare common workloads and cases from two reports')
    c.add_argument('before', type=Path)
    c.add_argument('after', type=Path)
    args = parser.parse_args()
    if args.command == 'show':
        show(json.loads(args.report.read_text()))
    elif args.command == 'compare':
        compare(json.loads(args.before.read_text()), json.loads(args.after.read_text()))
    else:
        result = run(args)
        report = json.dumps(result, indent=2, allow_nan=False) + '\n'
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(report)
            print('Wrote ' + str(args.output))
        else:
            print(report, end='')


if __name__ == '__main__':
    main()
