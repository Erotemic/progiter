"""Reproduce M9b integrated-kernel and startup measurements (stdlib only).

The cold measurements use fresh isolated interpreters, not warmed imports.
The steady matrix randomizes paired trials and excludes wrapper construction,
like bench_perf.py. Run with an optional M9a checkout for a reference.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys

import bench_perf as perf

ROOT = Path(__file__).resolve().parents[2]

# Keep the cold worker tiny: importing benchmarking infrastructure before
# timing import would hide part of ProgIter's actual transitive import cost.
COLD = '''
import sys, time
sys.path.insert(0, sys.argv[1])
t0 = time.perf_counter_ns()
import progiter
t1 = time.perf_counter_ns()
loaded_on_import = 'progiter._native' in sys.modules
case = sys.argv[2]
if case == 'extension':
    t2 = time.perf_counter_ns()
    try:
        import progiter._native
    except ModuleNotFoundError as ex:
        if ex.name != 'progiter._native': raise
        available = False
    else:
        available = True
    t3 = time.perf_counter_ns()
    print(repr(dict(import_ns=t1-t0, extension_import_ns=t3-t2 if available else None,
                    loaded_on_import=loaded_on_import, available=available)))
else:
    count = int(sys.argv[3])
    source = (i for i in range(count)) if case == 'unknown' else range(count)
    with open(sys.argv[4], 'w') as stream:
        t2 = time.perf_counter_ns()
        p = progiter.ProgIter(source, stream=stream, mode='silent', enabled=(case != 'disabled'))
        t3 = time.perf_counter_ns()
        it = iter(p)
        first = next(it, None)
        t4 = time.perf_counter_ns()
        hot = getattr(p, '_hot', None)
        kernel = type(hot).__module__ if hot is not None else 'reference'
        loaded_after_first = 'progiter._native' in sys.modules
        t5 = time.perf_counter_ns()
        for _ in it: pass
        t6 = time.perf_counter_ns()
        assert p.n == (0 if case == 'disabled' else count)
        assert p.status == ('created' if case == 'disabled' else 'completed')
    print(repr(dict(import_ns=t1-t0, construct_ns=t3-t2, first_next_ns=t4-t3,
                    remaining_ns=t6-t5, run_ns=t3-t2+t4-t3+t6-t5,
                    kernel=kernel, loaded_on_import=loaded_on_import,
                    loaded_after_first=loaded_after_first)))
'''


def environment(disable=False):
    env = {k: v for k, v in os.environ.items() if not k.startswith('PROGITER_')}
    if disable:
        env['PROGITER_DISABLE_NATIVE'] = '1'
    return env


def cold_sample(checkout, case, count, disable):
    result = subprocess.check_output([sys.executable, '-I', '-c', COLD,
                                      str(checkout), case, str(count), os.devnull],
                                     env=environment(disable), text=True, timeout=30)
    sample = ast.literal_eval(result)
    if sample['loaded_on_import']:
        raise RuntimeError('native extension was loaded during package import')
    return sample


def cold_matrix(checkouts, sizes, repeat, seed):
    cases = []
    for label, checkout in checkouts.items():
        policies = ['reference'] if label == 'baseline' else ['python', 'auto']
        for policy in policies:
            for size in sizes:
                cases.append((label, policy, 'known', size))
            cases.append((label, policy, 'unknown', 1))
            cases.append((label, policy, 'unknown', max(sizes)))
            cases.append((label, policy, 'disabled', max(sizes)))
        if label != 'baseline':
            cases.append((label, 'auto', 'extension', 0))
    result = {'/'.join(map(str, case)): {'samples': []} for case in cases}
    rng = random.Random(seed)
    for _ in range(repeat):
        order = cases.copy()
        rng.shuffle(order)
        for label, policy, kind, count in order:
            sample = cold_sample(checkouts[label], kind, count, policy == 'python')
            result[f'{label}/{policy}/{kind}/{count}']['samples'].append(sample)
    for entry in result.values():
        samples = entry['samples']
        entry['summary_ns'] = {key: perf.distribution([row[key] for row in samples])
                               for key in samples[0] if key.endswith('_ns')
                               and all(row[key] is not None for row in samples)}
    return result


def native_identity(checkout):
    source = checkout / 'progiter/_native_src/kernel.c'
    binaries = sorted(p for p in (checkout / 'progiter').glob('_native*')
                      if p.suffix in {'.so', '.pyd'})
    return {'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest() if source.is_file() else None,
            'binaries': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in binaries}}


def steady(checkout, items, repeat, warmup, seed, full):
    ProgIter, _, version = perf.load_package(checkout)
    result = {'environment': perf.metadata(checkout), 'version': version,
              'native_identity': native_identity(checkout), 'selected': {}, 'matrix': {}}
    integrated = hasattr(ProgIter, '_kernel_compatible')
    policies = ['python', 'auto'] if integrated else ['reference']
    with open(os.devnull, 'w') as stream:
        cases = {'bare': lambda src: src}
        for policy in policies:
            for mode, opts in [('default', {}), ('homogeneous', {'homogeneous': True}),
                               ('fixed256', {'adjust': False, 'freq': 256})]:
                def create(src, opts=opts, policy=policy):
                    if policy == 'python':
                        os.environ['PROGITER_DISABLE_NATIVE'] = '1'
                    else:
                        os.environ.pop('PROGITER_DISABLE_NATIVE', None)
                    return ProgIter(src, stream=stream, total=items, **opts)
                name = f'progiter.{policy}.{mode}'
                cases[name] = create
                # Verify which implementation actually runs outside the timer.
                task = create(range(items))
                it = iter(task)
                next(it)
                state = getattr(task, '_hot', None)
                result['selected'][name] = type(state).__module__ if state is not None else 'reference'
                it.close()
        for source in (['range', 'list', 'generator'] if full else ['range']):
            for body in (['empty', 'arithmetic'] if full else ['empty']):
                result['matrix'][f'{source}/{body}'] = perf.run_matrix(
                    cases, perf.source_factory(source, items), perf.BODIES[body],
                    items, repeat, warmup, seed)
    return result


def show(report):
    print('Warm iteration: median paired overhead (ns/item)')
    for label, result in report['steady'].items():
        print('\n' + label + ': ' + result['environment']['cpu_model'])
        for workload, matrix in result['matrix'].items():
            print(workload)
            for name, row in matrix['summary'].items():
                d = row['paired_overhead_ns_per_item']
                selected = result['selected'].get(name, '')
                print(f'  {name:31} {d["median"]:8.2f}  MAD {d["mad"]:6.2f}  {selected}')
    print('\nCold interpreter: medians in microseconds (package import, constructor, first next, run)')
    for name, row in report['cold'].items():
        d = row['summary_ns']
        metrics = ' '.join(f'{d[k]["median"]/1000:9.2f}' if k in d else '        -'
                           for k in ('import_ns', 'construct_ns', 'first_next_ns', 'run_ns'))
        extra = row['samples'][0].get('kernel', '')
        if 'extension_import_ns' in d:
            extra = f'extension load {d["extension_import_ns"]["median"]/1000:.2f} us'
        print(f'{name:35} {metrics}  {extra}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkout', type=Path, default=ROOT)
    p.add_argument('--baseline', type=Path, help='optional unchanged M9a checkout')
    p.add_argument('--items', type=perf.positive, default=1_000_000)
    p.add_argument('--repeat', type=perf.positive, default=9)
    p.add_argument('--warmup', type=perf.positive, default=2)
    p.add_argument('--cold-repeat', type=perf.positive, default=7)
    p.add_argument('--size', type=perf.positive, action='append', help='cold known length (repeatable)')
    p.add_argument('--seed', type=int, default=0)
    p.add_argument('--full', action='store_true')
    p.add_argument('--output', type=Path)
    p.add_argument('--show', type=Path, help='display an existing report')
    p.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.show:
        show(json.loads(a.show.read_text()))
        return
    if a.worker:
        print(json.dumps(steady(a.checkout.resolve(), a.items, a.repeat, a.warmup, a.seed, a.full)))
        return
    if a.items < 16384:
        p.error('--items must be >= 16384 to exercise the cold native threshold')
    checkouts = {'current': a.checkout.resolve()}
    if a.baseline:
        checkouts['baseline'] = a.baseline.resolve()
    for root in checkouts.values():
        if not (root / 'progiter/__init__.py').is_file():
            p.error(f'not a ProgIter checkout: {root}')
    report = {'schema_version': 1, 'items': a.items, 'repeat': a.repeat, 'warmup': a.warmup,
              'cold_repeat': a.cold_repeat, 'seed': a.seed, 'steady': {},
              'harness_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    for label, checkout in checkouts.items():
        command = [sys.executable, str(Path(__file__).resolve()), '--worker', '--checkout', str(checkout),
                   '--items', str(a.items), '--repeat', str(a.repeat), '--warmup', str(a.warmup),
                   '--seed', str(a.seed)]
        if a.full:
            command.append('--full')
        report['steady'][label] = json.loads(subprocess.check_output(command, env=environment(), text=True))
    report['cold'] = cold_matrix(checkouts, a.size or [1, 100, 4096, 16383, 16384, 100000], a.cold_repeat, a.seed)
    if a.output:
        a.output.parent.mkdir(parents=True, exist_ok=True)
        a.output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
        print('Wrote ' + str(a.output))
    show(report)


if __name__ == '__main__':
    main()
