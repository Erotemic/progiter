"""Paired release comparison of actual ProgIter artifacts, tqdm and Rich.
Run each variant in its own isolated process; import and first use are measured
in separate fresh interpreters. Results are screening data, not statistical
proof of equivalence. Rendering policies are the libraries' actual defaults.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile

HERE = Path(__file__).resolve()
KINDS = ('historical', 'python', 'c', 'rust-nostd', 'tqdm', 'rich')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_digest(root):
    h = hashlib.sha256()
    for p in sorted((root / 'progiter').rglob('*')):
        if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc':
            h.update(p.relative_to(root).as_posix().encode() + b'\0')
            h.update(bytes.fromhex(digest(p)))
    return h.hexdigest()


def source(kind, n):
    if kind == 'range':
        return range(n)
    if kind == 'list':
        return list(range(n))
    if kind == 'generator':
        return (i for i in range(n))
    raise ValueError(kind)


def load(kind, root):
    if kind == 'tqdm':
        from tqdm import tqdm
        return lambda src, n, out: tqdm(src, total=n, file=out, desc='Work', disable=False), importlib.metadata.version('tqdm')
    if kind == 'rich':
        from rich.console import Console
        from rich.progress import track
        return lambda src, n, out: track(src, total=n, description='Work', console=Console(file=out, force_terminal=False, width=80, color_system=None)), importlib.metadata.version('rich')
    sys.path.insert(0, str(root))
    import progiter
    if Path(progiter.__file__).resolve().parent != (root / 'progiter').resolve():
        raise RuntimeError('Imported ProgIter from the wrong artifact')
    return lambda src, n, out: progiter.ProgIter(src, total=n, stream=out, desc='Work'), progiter.__version__


def identity(kind, task, n):
    if kind in ('tqdm', 'rich'):
        return kind
    hot = getattr(task, '_hot', None)
    actual = 'historical' if hot is None else 'python'
    if hot is not None and type(hot).__module__ == 'progiter._native':
        module = sys.modules['progiter._native']
        if module.PYTHON_ABI != 'cp310-abi3':
            raise RuntimeError('Wrong native ABI')
        actual = module.IMPLEMENTATION
    expected = 'python' if kind in ('c', 'rust-nostd') and n < 16384 else kind
    if actual != expected:
        raise RuntimeError(f'Expected {expected}, actually selected {actual}')
    return actual


def parity(factory, kind, src, n):
    out = io.StringIO()
    task = factory(source(src, n), n, out)
    it = iter(task)
    first = next(it)
    selected = identity(kind, task, n)
    if [first, *it] != list(range(n)):
        raise RuntimeError('Iterator changed input values, order or length')
    if kind not in ('rich', 'tqdm') and getattr(task, 'n', n) != n:
        raise RuntimeError('Incorrect final count')
    if kind in ('python', 'c', 'rust-nostd') and task.status != 'completed':
        raise RuntimeError('Incorrect final lifecycle')
    if not out.getvalue():
        raise RuntimeError('Progress was silently disabled')
    return selected


def consume(iterable, body):
    if body == 'empty':
        for _ in iterable:
            pass
        return None
    result = 0
    for item in iterable:
        result += item ^ 0x5a5a
    return result


def trial(factory, src, body, n):
    obj = source(src, n)
    out = io.StringIO()
    start = time.perf_counter_ns()
    result = consume(factory(obj, n, out) if factory else obj, body)
    elapsed = time.perf_counter_ns() - start
    text = out.getvalue()
    return dict(elapsed_ns=elapsed, checksum=result, bytes=len(text.encode('utf-8')),
                lines=text.count('\n'), carriage_returns=text.count('\r'), escapes=text.count('\x1b'))


def distribution(values):
    values = sorted(values)
    return dict(median=statistics.median(values), min=values[0], max=values[-1],
                p90=values[(9 * len(values) + 9) // 10 - 1])


def worker(spec):
    kind, n = spec['kind'], spec['items']
    factory, version = load(kind, Path(spec['root']))
    if 'progiter._native' in sys.modules:
        raise RuntimeError('Native extension was eagerly imported')
    rng = random.Random(spec['seed'])
    matrix = {}
    cells = [(s, b) for s in spec['sources'] for b in spec['bodies']]
    rng.shuffle(cells)
    for src, body in cells:
        selected = parity(factory, kind, src, n)
        rows = []
        for i in range(spec['warmup'] + spec['repeat']):
            order = ['bare', 'wrapped']
            rng.shuffle(order)
            row = {'order': order}
            for name in order:
                row[name] = trial(factory if name == 'wrapped' else None, src, body, n)
            if row['wrapped']['checksum'] != row['bare']['checksum']:
                raise RuntimeError('Workload checksum mismatch')
            if i >= spec['warmup']:
                rows.append(row)
        obj, out = source(src, n), io.StringIO()
        try:
            import tracemalloc
        except ImportError:
            peak = None
        else:
            tracemalloc.start()
            try:
                consume(factory(obj, n, out), body)
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
        summary = {'total_ns_per_item': distribution([r['wrapped']['elapsed_ns'] / n for r in rows]),
                   'bare_ns_per_item': distribution([r['bare']['elapsed_ns'] / n for r in rows]),
                   'paired_overhead_ns_per_item': distribution([(r['wrapped']['elapsed_ns'] - r['bare']['elapsed_ns']) / n for r in rows])}
        for metric in ('bytes', 'lines', 'carriage_returns', 'escapes'):
            summary[metric] = distribution([r['wrapped'][metric] for r in rows])
        matrix[f'{src}/{body}'] = dict(selected=selected, samples=rows, summary=summary, traced_peak_bytes=peak)
    module = sys.modules.get('progiter._native')
    return dict(version=version, loaded_on_import=False,
                native_binary_sha256=digest(Path(module.__file__)) if module else None,
                matrix=matrix, cell_order=[f'{s}/{b}' for s, b in cells])


# Keep the fresh import path separate from the benchmark framework imports.
COLD = r'''
import sys, time
kind, root, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
if root: sys.path.insert(0, root)
t0 = time.perf_counter_ns()
if kind == 'tqdm':
    from tqdm import tqdm
elif kind == 'rich':
    from rich.console import Console
    from rich.progress import track
else:
    from progiter import ProgIter
t1 = time.perf_counter_ns()
assert 'progiter._native' not in sys.modules
import io, json
out, src = io.StringIO(), range(n)
t2 = time.perf_counter_ns()
if kind == 'tqdm':
    task = tqdm(src, total=n, file=out, desc='Work', disable=False)
elif kind == 'rich':
    task = track(src, total=n, description='Work', console=Console(file=out, force_terminal=False, width=80, color_system=None))
else:
    task = ProgIter(src, total=n, stream=out, desc='Work')
t3 = time.perf_counter_ns()
it = iter(task)
first = next(it)
t4 = time.perf_counter_ns()
assert first == 0
hot = getattr(task, '_hot', None)
if kind in ('rich', 'tqdm'):
    selected = kind
elif hot is None:
    selected = 'historical'
elif type(hot).__module__ == 'progiter._native':
    module = sys.modules['progiter._native']
    assert module.PYTHON_ABI == 'cp310-abi3'
    selected = module.IMPLEMENTATION
else:
    selected = 'python'
expected = 'python' if kind in ('c', 'rust-nostd') and n < 16384 else kind
assert selected == expected, (selected, expected)
start = time.perf_counter_ns()
for _ in it: pass
end = time.perf_counter_ns()
print(json.dumps(dict(import_ns=t1-t0, construct_ns=t3-t2, first_next_ns=t4-t3,
                      remaining_ns=end-start, first_use_ns=t4-t2, selected=selected)))
'''


def run_json(command, *, input=None, timeout=1800):
    env = {k: v for k, v in os.environ.items() if not k.startswith(('PROGITER_', 'TQDM_')) and k != 'PYTHONPATH'}
    proc = subprocess.run(command, input=input, text=True, capture_output=True, env=env, timeout=timeout)
    if proc.returncode or proc.stderr:
        raise RuntimeError(f'Benchmark subprocess failed or emitted diagnostics:\n{proc.stderr}\n{proc.stdout[:1000]}')
    return json.loads(proc.stdout)


def parse_artifact(raw):
    left, path = raw.split('=', 1)
    name, kind = left.split(':', 1)
    if not name or kind not in KINDS[:4]:
        raise ValueError('Expected NAME:KIND=PATH (historical/python/c/rust-nostd)')
    return name, kind, Path(path).expanduser().resolve()


def materialize(path, dest, kind):
    if path.is_file() and path.suffix == '.whl':
        from check_wheel import check
        check(path, native=kind in ('c', 'rust-nostd'))
        dest.mkdir()
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if not (dest / info.filename).resolve().is_relative_to(dest.resolve()):
                    raise ValueError('Unsafe wheel member: ' + info.filename)
            z.extractall(dest)
        root, wheel = dest, dict(path=str(path), sha256=digest(path), bytes=path.stat().st_size)
    else:
        root, wheel = path, None
    if not (root / 'progiter' / '__init__.py').is_file():
        raise ValueError('Missing package root: ' + str(root))
    return root, dict(input=str(path), package_sha256=tree_digest(root), wheel=wheel)


def run(args):
    if args.items < 16384 or min(args.repeat, args.cold_repeat) < 1 or args.warmup < 0:
        raise ValueError('Use >=16384 items, positive repeats, nonnegative warmup')
    if args.output.exists():
        raise FileExistsError(args.output)
    specs = [parse_artifact(a) for a in args.artifact] + [(name, name, None) for name in args.competitor]
    if not specs or len({n for n, _, _ in specs}) != len(specs):
        raise ValueError('Supply unique variant names')
    random.Random(args.seed).shuffle(specs)
    report = dict(schema_version=1, environment=dict(python=sys.version, executable=sys.executable,
                   platform=platform.platform(), machine=platform.machine(), processor=platform.processor()),
                  harness_sha256=digest(HERE), items=args.items, repeat=args.repeat, warmup=args.warmup,
                  cold_repeat=args.cold_repeat, seed=args.seed, variant_order=[n for n, _, _ in specs], variants={},
                  scope='actual defaults; StringIO capture; wrapper construction + iteration; source construction excluded; refresh policies differ; memory is traced Python allocation, not RSS')
    with tempfile.TemporaryDirectory(prefix='progiter-release-') as tmp:
        for i, (name, kind, path) in enumerate(specs):
            root, info = ('', {}) if path is None else materialize(path, Path(tmp) / str(i), kind)
            print(f'Benchmarking {name} ({kind})', file=sys.stderr, flush=True)
            spec = dict(kind=kind, root=str(root), items=args.items, repeat=args.repeat, warmup=args.warmup,
                        seed=args.seed, sources=args.source, bodies=args.body)
            result = run_json([sys.executable, '-I', str(HERE), '_worker'], input=json.dumps(spec))
            cold = {}
            for size in (128, 16384, 100000):
                rows = [run_json([sys.executable, '-I', '-c', COLD, kind, str(root), str(size)], timeout=60)
                        for _ in range(args.cold_repeat)]
                cold[str(size)] = dict(samples=rows, summary={key: distribution([r[key] for r in rows])
                                 for key in ('import_ns', 'construct_ns', 'first_next_ns', 'first_use_ns', 'remaining_ns')})
            report['variants'][name] = dict(kind=kind, **info, **result, cold=cold)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    show(report)


def show(report):
    print('variant                 workload             overhead ns/item    output B   peak B')
    for name, row in report['variants'].items():
        for case, cell in sorted(row['matrix'].items()):
            s = cell['summary']
            peak = str(cell['traced_peak_bytes'])
            print(f'{name:23} {case:20} {s["paired_overhead_ns_per_item"]["median"]:16.2f} {s["bytes"]["median"]:11.0f} {peak:>8}')
    print('\nCold import / first use at 16,384 items (median us):')
    for name, row in report['variants'].items():
        s = row['cold']['16384']['summary']
        print(f'{name:23} {s["import_ns"]["median"]/1000:10.1f} {s["first_use_ns"]["median"]/1000:10.1f}')


def main():
    if sys.argv[1:] == ['_worker']:
        print(json.dumps(worker(json.load(sys.stdin))))
        return
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    r = sub.add_parser('run')
    r.add_argument('--artifact', action='append', default=[], help='NAME:KIND=PATH')
    r.add_argument('--competitor', action='append', choices=['tqdm', 'rich'], default=[])
    r.add_argument('--items', type=int, default=1000000)
    r.add_argument('--repeat', type=int, default=9)
    r.add_argument('--warmup', type=int, default=2)
    r.add_argument('--cold-repeat', type=int, default=7)
    r.add_argument('--seed', type=int, default=42)
    r.add_argument('--source', nargs='+', choices=['range', 'list', 'generator'], default=['range', 'list', 'generator'])
    r.add_argument('--body', nargs='+', choices=['empty', 'arithmetic'], default=['empty', 'arithmetic'])
    r.add_argument('--output', type=Path, required=True)
    sub.add_parser('show').add_argument('report', type=Path)
    args = p.parse_args()
    if args.command == 'run':
        run(args)
    else:
        show(json.loads(args.report.read_text(encoding='utf-8')))


if __name__ == '__main__':
    main()
