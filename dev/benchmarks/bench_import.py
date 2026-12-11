"""Measure import costs in fresh interpreters, without site startup/preimports."""
from __future__ import annotations

import argparse
import json
import hashlib
import os
import platform
from pathlib import Path
import random
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
WORKER = '''
import sys, time
sys.path.insert(0, sys.argv[1])
before = set(sys.modules)
t0 = time.perf_counter_ns()
import progiter
t1 = time.perf_counter_ns()
mods = set(sys.modules) - before
from progiter import ProgIter
t2 = time.perf_counter_ns()
p = ProgIter(range(1), mode='silent'); list(p)
t3 = time.perf_counter_ns()
from progiter import ProgressManager
t4 = time.perf_counter_ns()
assert 'progiter._native' not in sys.modules
print(t1-t0, t2-t1, t3-t2, t4-t3)
print(' '.join(sorted(mods)))
'''


def measure(checkout, prime=False):
    flags = ['-I', '-S'] + ([] if prime else ['-B'])
    env = {k: v for k, v in os.environ.items() if not k.startswith('PROGITER_')}
    raw = subprocess.check_output([sys.executable, *flags, '-c', WORKER,
                                   str(checkout)], env=env, text=True, timeout=30).splitlines()
    return dict(zip(('import_ns', 'class_access_ns', 'small_run_ns', 'manager_access_ns'),
                    map(int, raw[0].split())), modules=raw[1].split())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkout', type=Path, default=ROOT)
    p.add_argument('--baseline', type=Path)
    p.add_argument('--repeat', type=int, default=25)
    p.add_argument('--output', type=Path)
    a = p.parse_args()
    if a.repeat < 1:
        p.error('--repeat must be positive')
    roots = {'current': a.checkout.resolve()}
    if a.baseline:
        roots['baseline'] = a.baseline.resolve()
    rows = {name: [] for name in roots}
    rng = random.Random(0)
    # Warm filesystem caches once, but each measured process starts fresh.
    for checkout in roots.values():
        measure(checkout, prime=True)
    for _ in range(a.repeat):
        order = list(roots)
        rng.shuffle(order)
        for name in order:
            rows[name].append(measure(roots[name]))
    report = {'schema_version': 1, 'python': sys.version, 'repeat': a.repeat,
              'flags': '-I -S -B (primed bytecode and filesystem caches)', 'platform': platform.platform(), 'checkouts': {k: str(v) for k, v in roots.items()}, 'results': {}}
    for name, samples in rows.items():
        summary = {key: {'median_ns': statistics.median(row[key] for row in samples),
                         'mad_ns': statistics.median(abs(row[key] - statistics.median(r[key] for r in samples)) for row in samples)}
                   for key in samples[0] if key.endswith('_ns')}
        digest = hashlib.sha256()
        for file in sorted((roots[name] / 'progiter').rglob('*.py')):
            digest.update(file.relative_to(roots[name]).as_posix().encode() + b'\0')
            digest.update(file.read_bytes() + b'\0')
        report['results'][name] = {'summary': summary, 'samples': samples,
                                   'package_source_sha256': digest.hexdigest()}
        print(name, ', '.join(f'{key}: {value["median_ns"]/1e6:.3f} ms' for key, value in summary.items()))
    if a.output:
        a.output.parent.mkdir(parents=True, exist_ok=True)
        a.output.write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
