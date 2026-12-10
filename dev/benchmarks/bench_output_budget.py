"""Deterministic progress-output budgets under identical simulated workloads.

Run from the checkout root:
    python dev/benchmarks/bench_output_budget.py
    python dev/benchmarks/bench_output_budget.py --tokenizer cl100k_base

Token counts are optional and require tiktoken. Bytes and records are always
measured; bytes are not treated as token counts. This is a reporting-policy
comparison, not a runtime benchmark or an ETA accuracy evaluation.
"""
from __future__ import annotations

import argparse
from io import StringIO
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from progiter import ProgIter, ProgressManager  # noqa: E402
from progiter._log import globally_disabled  # noqa: E402


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def simulate(workload, mode, *, compact=False):
    stream = StringIO()
    clock = Clock()
    options = dict(stream=stream, timer=clock, time_thresh=2, mode=mode,
                   min_interval=10, max_interval=60)
    if workload == 'fanout':
        with ProgressManager(backend='progiter', **options) as pm:
            with pm(total=100, desc='parent') as parent:
                for i in range(100):
                    with pm(total=10, desc=f'child {i}', parent=parent, log_compact=compact) as child:
                        for _ in range(10):
                            clock.now += 0.01
                            child.update()
                    parent.update()
    else:
        total = None if workload == 'unknown' else 1200
        p = ProgIter(total=total, desc=workload, log_compact=compact, **options)
        with p:
            for i in range(1200):
                if workload == 'fast':
                    dt = 0.0001
                elif workload == 'variable':
                    dt = 0.01 if i < 600 else 0.5
                else:
                    dt = 0.5
                clock.now += dt
                p.update()
                if workload == 'idle' and i == 599:
                    # Cooperative observation calls, no background thread.
                    for _ in range(180):
                        clock.now += 1
                        p.update(0)
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tokenizer', help='Optional tiktoken encoding name')
    parser.add_argument('--compact', action='store_true',
                        help='Include opt-in compact text log mode (children only for fanout)')
    args = parser.parse_args()
    if globally_disabled():
        parser.error('Unset PROGITER_DISABLE to measure output budgets')
    tokenizer = None
    if args.tokenizer:
        try:
            import tiktoken
        except ImportError:
            parser.error('--tokenizer requires tiktoken')
        tokenizer = tiktoken.get_encoding(args.tokenizer)
    results = {}
    for workload in ('fast', 'steady', 'unknown', 'variable', 'idle', 'fanout'):
        results[workload] = {}
        modes = ['legacy', 'log', 'jsonl'] + (['log_compact'] if args.compact else [])
        for mode in modes:
            compact = mode == 'log_compact'
            text = simulate(workload, 'log' if compact else mode, compact=compact)
            counts = dict(bytes_utf8=len(text.encode('utf8')),
                          records=len([s for s in re.split(r'[\r\n]+', text) if s]),
                          carriage_returns=text.count('\r'), newlines=text.count('\n'))
            if tokenizer is not None:
                counts['tokens'] = len(tokenizer.encode(text, disallowed_special=()))
            results[workload][mode] = counts
    print(json.dumps({'time_thresh': 2, 'log_min_interval': 10,
                      'log_max_interval': 60, 'tokenizer': args.tokenizer,
                      'results': results}, indent=2))


if __name__ == '__main__':
    main()
