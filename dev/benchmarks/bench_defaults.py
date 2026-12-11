"""Interleaved, first-use loop comparison with real redirected files or PTYs.

Unlike bench_release.py, this uses idiomatic default constructors, no forced
reporting, and separate raw stdout/stderr. One fresh worker per paired trial;
imports and optional warm-up pairs are excluded; construction is included.
This is the default-service track, not a matched-observation comparison.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import importlib.metadata as metadata
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve()
# Workers use -I to prevent checkout/PYTHONPATH contamination.
sys.path.insert(0, str(HERE.parent))
import bench_release as common

COMPETITORS = ('tqdm', 'rich', 'progressbar2', 'progressbar2-fast',
               'alive-progress', 'click', 'progress', 'fastprogress')
ARTIFACT_KINDS = common.KINDS[:4]
# Outside timed sections; retain the prefix in raw captures, but do not
# count imports or warm-up output as measured reporting.
CAPTURE_MARKER = b"\x1ePROGITER_BENCH_TIMED_CAPTURE\x1f"


def load(kind, root):
    """Return a factory of (context, task) and the distribution version.

    Click's context manager is part of its documented API and is timed.
    Other adapters do not add a per-item Python wrapper.
    """
    if kind in ARTIFACT_KINDS:
        sys.path.insert(0, str(root))
        import progiter
        if Path(progiter.__file__).resolve().parent != (root / 'progiter').resolve():
            raise RuntimeError('Wrong ProgIter artifact')
        return lambda src: (nullcontext(), progiter.ProgIter(src)), progiter.__version__
    if kind == 'tqdm':
        from tqdm import tqdm
        factory = tqdm
    elif kind == 'rich':
        from rich.progress import track
        factory = track
    elif kind in ('progressbar2', 'progressbar2-fast'):
        import progressbar
        import progressbar.bar
        if metadata.version('progressbar2') != '4.7.1':
            raise RuntimeError('Progressbar2 adapter qualified against source of 4.7.1; pin that release')
        accelerator = progressbar.bar._FastBarIterator
        if kind == 'progressbar2':
            try:
                metadata.version('speedups')
            except metadata.PackageNotFoundError:
                pass
            else:
                raise RuntimeError('Pure Progressbar2 needs an environment without speedups')
            if accelerator is not None:
                raise RuntimeError('Pure Progressbar2 unexpectedly loaded native iterator')
        elif accelerator is None:
            raise RuntimeError('Accelerated Progressbar2 did not load native iterator')
        factory = progressbar.progressbar
    elif kind == 'alive-progress':
        from alive_progress import alive_it
        factory = alive_it
    elif kind == 'click':
        import click
        return lambda src: (click.progressbar(src), None), metadata.version(kind)
    elif kind == 'progress':
        from progress.bar import Bar
        factory = lambda src: Bar().iter(src)
    elif kind == 'fastprogress':
        from fastprogress.fastprogress import progress_bar
        factory = progress_bar
    else:
        raise ValueError(kind)
    dist = 'progressbar2' if kind.startswith('progressbar2') else kind
    return lambda src: (nullcontext(), factory(src)), metadata.version(dist)


def selection(kind, task, iterator, n):
    if kind in ARTIFACT_KINDS:
        return common.identity(kind, task, n)
    if kind in ('progressbar2', 'progressbar2-fast'):
        from types import GeneratorType
        from progressbar.bar import _FastBarIterator
        if kind == 'progressbar2-fast':
            if _FastBarIterator is None or type(iterator) is not _FastBarIterator:
                raise RuntimeError('Requested native Progressbar2 but actual iterator is not FastBarIterator')
        elif type(iterator) is not GeneratorType:
            raise RuntimeError('Unexpected pure Progressbar2 iterator type')
    return f'{type(iterator).__module__}.{type(iterator).__qualname__}'


def trial(factory, kind, src, body, n):
    obj = common.source(src, n)
    start_cpu = time.process_time_ns()
    start = time.perf_counter_ns()
    scope, task = (nullcontext(), obj) if factory is None else factory(obj)
    with scope as entered:
        if task is None:
            task = entered
        iterator = iter(task)
        first = next(iterator)
        # The native state is restored after exhaustion, so inspect it here.
        # Exclude selection/validation from the timed interval symmetrically.
        check_start = time.perf_counter_ns()
        check_cpu = time.process_time_ns()
        if first != 0:
            raise RuntimeError('First item changed')
        selected = selection(kind, task, iterator, n) if factory is not None else None
        excluded_cpu = time.process_time_ns() - check_cpu
        excluded_wall = time.perf_counter_ns() - check_start
        if body == 'empty':
            for _ in iterator:
                pass
            result = None
        else:
            result = first ^ 0x5a5a
            for item in iterator:
                result += item ^ 0x5a5a
    elapsed = time.perf_counter_ns() - start - excluded_wall
    cpu = time.process_time_ns() - start_cpu - excluded_cpu
    if factory is not None and kind in ('python', 'c', 'rust-nostd'):
        if task.status != 'completed' or task.n != n:
            raise RuntimeError('Incorrect ProgIter lifecycle or count')
    return dict(wall_ns=elapsed, cpu_ns=cpu, checksum=result, selected=selected)


def worker(spec):
    kind, n = spec['kind'], spec['items']
    # Record the exact worker Python build, including the venv identity.
    if sys.version != spec['python'] or sys.implementation.name != spec['implementation']:
        raise RuntimeError('Competitor interpreter differs from controller Python build')
    factory, version = load(kind, Path(spec['root']))
    if 'progiter._native' in sys.modules:
        raise RuntimeError('Eager ProgIter native import')
    for _ in range(spec['warmup']):
        for factory_ in (None, factory):
            trial(factory_, kind, spec['source'], spec['body'], n)
    sys.stdout.flush()
    sys.stderr.flush()
    for fd in (1, 2):
        os.write(fd, CAPTURE_MARKER)
    threads_before = threading.active_count()
    rows = {}
    for name in spec['order']:
        rows[name] = trial(factory if name == 'wrapped' else None, kind,
                           spec['source'], spec['body'], n)
    if rows['bare']['checksum'] != rows['wrapped']['checksum']:
        raise RuntimeError('Workload checksum mismatch')
    # Exact parity is a separate run, not part of the timed pair. Do not
    # consume a second rendering task into the measured output streams.
    # The controller executes this in a distinct worker before timing.
    module = sys.modules.get('progiter._native')
    accelerator = None
    if kind == 'progressbar2-fast':
        from progressbar.bar import _FastBarIterator
        extension = sys.modules[_FastBarIterator.__module__]
        binary = Path(extension.__file__)
        if binary.suffix not in {'.so', '.pyd'}:
            raise RuntimeError('Expected a compiled speedups module')
        accelerator = dict(version=metadata.version('speedups'), binary_sha256=common.digest(binary))
    return dict(version=version, executable=sys.executable, python=sys.version,
                accelerator=accelerator, threads_before=threads_before,
                threads_after=threading.active_count(),
                implementation=sys.implementation.name, rows=rows,
                native_binary_sha256=common.digest(Path(module.__file__)) if module else None,
                dependencies=sorted((d.metadata['Name'], d.version) for d in metadata.distributions()),
                stdout_tty=sys.stdout.isatty(), stderr_tty=sys.stderr.isatty())


def parity_worker(spec):
    kind, n = spec['kind'], spec['items']
    if sys.version != spec['python'] or sys.implementation.name != spec['implementation']:
        raise RuntimeError('Competitor interpreter differs from controller Python build')
    factory, version = load(kind, Path(spec['root']))
    scope, task = factory(common.source(spec['source'], n))
    with scope as entered:
        if task is None:
            task = entered
        iterator = iter(task)
        if next(iterator) != 0:
            raise RuntimeError('First item changed')
        selected = selection(kind, task, iterator, n)
        count = 1
        for expected, actual in enumerate(iterator, 1):
            if expected != actual:
                raise RuntimeError(f'Iterator changed item {expected}')
            count += 1
        if count != n:
            raise RuntimeError(f'Expected {n} items, got {count}')
    if kind in ('python', 'c', 'rust-nostd') and (task.status != 'completed' or task.n != n):
        raise RuntimeError('Incorrect ProgIter lifecycle or count')
    return dict(version=version, selected=selected, count=count)


def clean_env():
    # Remove behavior overrides; record chosen terminal policy in report.
    prefixes = ('PROGITER_', 'TQDM_', 'PROGRESSBAR_', 'RICH_', 'ALIVE_')
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(prefixes) and k not in {'PYTHONPATH', 'NO_COLOR', 'FORCE_COLOR', 'CLICOLOR', 'CLICOLOR_FORCE', 'JUPYTER_COLUMNS'}}
    env.update(TERM='xterm-256color', COLUMNS='80', LINES='24', PYTHONIOENCODING='utf-8')
    return env


def execute(executable, spec, directory, sink, *, parity=False, timeout=180):
    """Drain both real PTYs in the controller, not in the timed worker."""
    directory.mkdir(parents=True)
    spec_path, result_path = directory / 'spec.json', directory / 'result.json'
    spec_path.write_text(json.dumps(spec), encoding='utf-8')
    command = [str(executable), '-I', str(HERE), '_parity' if parity else '_worker',
               str(spec_path), str(result_path)]
    paths = [directory / f'{name}.bin' for name in ('stdout', 'stderr')]
    with paths[0].open('wb') as out, paths[1].open('wb') as err:
        if sink == 'file':
            proc = subprocess.run(command, stdout=out, stderr=err, env=clean_env(), timeout=timeout)
            returncode = proc.returncode
        elif sink == 'pty':
            import errno
            import fcntl
            import pty
            import struct
            import termios
            pairs = [pty.openpty(), pty.openpty()]
            errors = []

            def drain(master, target):
                try:
                    while True:
                        try:
                            data = os.read(master, 65536)
                        except OSError as error:
                            if error.errno == errno.EIO:
                                break
                            raise
                        if not data:
                            break
                        target.write(data)
                except Exception as error:
                    errors.append(error)
                finally:
                    os.close(master)

            for _, slave in pairs:
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
            try:
                process = subprocess.Popen(command, stdout=pairs[0][1], stderr=pairs[1][1], env=clean_env())
            except BaseException:
                for pair in pairs:
                    for fd in pair:
                        os.close(fd)
                raise
            for _, slave in pairs:
                os.close(slave)
            readers = [threading.Thread(target=drain, args=(master, target))
                       for (master, _), target in zip(pairs, (out, err))]
            for reader in readers:
                reader.start()
            try:
                returncode = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
            finally:
                for reader in readers:
                    reader.join()
            if errors:
                raise RuntimeError(f'PTY drain failed: {errors}')
        else:
            raise ValueError(sink)
    if returncode != 0 or not result_path.is_file():
        raise RuntimeError(f'Benchmark failed ({returncode}); inspect {directory}')
    result = json.loads(result_path.read_text(encoding='utf-8'))
    result['capture'] = {name: output_metrics(path, timed=not parity) for name, path in zip(('stdout', 'stderr'), paths)}
    return result


def output_metrics(path, *, timed=False):
    result = dict(bytes=0, lines=0, carriage_returns=0, escapes=0,
                  non_whitespace_bytes=0, prefix_bytes=0)
    digest = hashlib.sha256()
    seeking = timed
    tail = b''
    with path.open('rb') as file:
        while chunk := file.read(65536):
            digest.update(chunk)
            if seeking:
                chunk = tail + chunk
                pos = chunk.find(CAPTURE_MARKER)
                if pos < 0:
                    keep = len(CAPTURE_MARKER) - 1
                    result['prefix_bytes'] += max(0, len(chunk) - keep)
                    tail = chunk[-keep:]
                    continue
                result['prefix_bytes'] += pos
                chunk = chunk[pos + len(CAPTURE_MARKER):]
                seeking = False
            result['bytes'] += len(chunk)
            result['lines'] += chunk.count(b'\n')
            result['carriage_returns'] += chunk.count(b'\r')
            result['escapes'] += chunk.count(b'\x1b')
            result['non_whitespace_bytes'] += len(chunk.translate(None, b' \t\r\n\v\f'))
    if seeking:
        raise RuntimeError(f'Missing timed capture boundary: {path}')
    result['raw_sha256'] = digest.hexdigest()
    return result


def run(args):
    if args.items < 16384 or args.rounds < 1 or args.warmup < 0:
        raise ValueError('Use at least 16384 known items, one round, nonnegative warmup')
    specs = [common.parse_artifact(raw) for raw in args.artifact]
    specs += [(name, name, None) for name in args.competitor]
    names = [name for name, _, _ in specs]
    if (not names or len(set(names)) != len(names) or
            any(not name.replace('-', '').replace('_', '').isalnum() for name in names)):
        raise ValueError('Supply unique alphanumeric variant names (hyphen/underscore permitted)')
    interpreters = {}
    for raw in args.competitor_python:
        name, path = raw.split('=', 1)
        if name not in args.competitor or name in interpreters:
            raise ValueError('Specify a unique selected competitor for each interpreter')
        # Do not resolve the executable symlink: that loses venv identity.
        interpreters[name] = str(Path(path).expanduser().absolute())
    if {'progressbar2', 'progressbar2-fast'}.issubset(names):
        if interpreters.get('progressbar2', sys.executable) == interpreters.get('progressbar2-fast', sys.executable):
            raise ValueError('Pure and accelerated Progressbar2 require separate Python environments')
    args.output.mkdir(parents=True, exist_ok=False)
    rng = random.Random(args.seed)
    report = dict(schema_version=1, scope='default constructors; fresh worker per paired trial; import excluded; warm-up excluded; not matched service',
                  python=sys.version, platform=platform.platform(), items=args.items, seed=args.seed,
                  sinks=args.sink, sources=args.source, bodies=args.body, rounds=args.rounds, warmup=args.warmup,
                  machine=platform.machine(), processor=platform.processor(), cpu_count=os.cpu_count(),
                  affinity=sorted(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else None,
                  load_start=os.getloadavg() if hasattr(os, 'getloadavg') else None,
                  harness_sha256=common.digest(HERE), helper_sha256=common.digest(common.HERE),
                  order=[], variants={})
    with tempfile.TemporaryDirectory(prefix='progiter-defaults-') as tmp:
        work = []
        for i, (name, kind, path) in enumerate(specs):
            root, info = ('', {}) if path is None else common.materialize(path, Path(tmp) / str(i), kind)
            spec = dict(kind=kind, root=str(root), items=args.items, python=sys.version,
                        implementation=sys.implementation.name, warmup=args.warmup)
            executable = interpreters.get(name, sys.executable)
            report['variants'][name] = dict(kind=kind, **info, executable=executable, cells={})
            for sink in args.sink:
                for src in args.source:
                    cell_spec = dict(spec, source=src)
                    # Parity for each actual output environment/source, with
                    # separate capture. No timed comparison until it passes.
                    execute(executable, cell_spec, args.output / 'parity' / name / sink / src,
                            sink, parity=True)
                    for body in args.body:
                        work.append((name, executable, sink, src, body, dict(cell_spec, body=body)))
        for i in range(args.rounds):
            rng.shuffle(work)
            for name, executable, sink, src, body, spec in work:
                order = ['bare', 'wrapped']
                rng.shuffle(order)
                key = f'{sink}/{src}/{body}'
                print(f'Round {i + 1}/{args.rounds}: {name} {key}', file=sys.stderr, flush=True)
                directory = args.output / 'trials' / str(i) / name / sink / src / body
                row = execute(executable, dict(spec, order=order), directory, sink)
                if row['stdout_tty'] != (sink == 'pty') or row['stderr_tty'] != (sink == 'pty'):
                    raise RuntimeError('Unexpected stream type')
                row.update(order=order, round=i, capture_path=str(directory.relative_to(args.output)))
                report['order'].append([i, name, key])
                cell = report['variants'][name]['cells'].setdefault(key, [])
                cell.append(row)
    report['load_end'] = os.getloadavg() if hasattr(os, 'getloadavg') else None
    (args.output / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    show(report)


def show(report):
    print('variant                 workload                     wall overhead ns/item  CPU overhead ns/item   capture B')
    n = report['items']
    for name, variant in report['variants'].items():
        for key, rows in sorted(variant['cells'].items()):
            wall = common.distribution([(r['rows']['wrapped']['wall_ns'] - r['rows']['bare']['wall_ns']) / n for r in rows])
            cpu = common.distribution([(r['rows']['wrapped']['cpu_ns'] - r['rows']['bare']['cpu_ns']) / n for r in rows])
            output = common.distribution([sum(c['bytes'] for c in r['capture'].values()) for r in rows])
            print(f'{name:23} {key:28} {wall["median"]:21.2f} {cpu["median"]:21.2f} {output["median"]:11.0f}')


def main():
    if len(sys.argv) == 4 and sys.argv[1] in ('_worker', '_parity'):
        spec = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
        result = worker(spec) if sys.argv[1] == '_worker' else parity_worker(spec)
        Path(sys.argv[3]).write_text(json.dumps(result), encoding='utf-8')
        return
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    r = sub.add_parser('run')
    r.add_argument('--artifact', action='append', default=[], help='NAME:KIND=PATH')
    r.add_argument('--competitor', action='append', choices=COMPETITORS, default=[])
    r.add_argument('--competitor-python', action='append', default=[], metavar='NAME=PYTHON')
    r.add_argument('--sink', nargs='+', choices=('file', 'pty'), default=['file', 'pty'] if os.name == 'posix' else ['file'])
    r.add_argument('--source', nargs='+', choices=('range', 'list'), default=['range'])
    r.add_argument('--body', nargs='+', choices=('empty', 'arithmetic'), default=['empty', 'arithmetic'])
    r.add_argument('--items', type=int, default=1000000)
    r.add_argument('--rounds', type=int, default=9)
    r.add_argument('--warmup', type=int, default=1, help='Untimed bare/wrapped pairs per worker; zero measures first use')
    r.add_argument('--seed', type=int, default=42)
    r.add_argument('--output', type=Path, required=True, help='New directory for report and raw captures')
    sub.add_parser('show').add_argument('report', type=Path)
    args = p.parse_args()
    if args.command == 'run':
        run(args)
    else:
        show(json.loads(args.report.read_text(encoding='utf-8')))


if __name__ == '__main__':
    main()
