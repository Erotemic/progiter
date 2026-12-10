"""Deterministic scheduling and ETA benchmark, plus real empty-loop cap sweep.

Compare against an earlier checkout without installing either version:
    python dev/benchmarks/bench_scheduler.py --checkout /path/to/m5
    python dev/benchmarks/bench_scheduler.py --runtime --repeat 7

Simulation uses identical item costs and no sleeping. ETA alternatives are
replayed on the actual statistical samples, not given access to future work.
Runtime and simulated latency are separate experiments.
"""
from __future__ import annotations

import argparse
import inspect
import json
import math
import os
from pathlib import Path
import platform
import random
import statistics
import sys
import time
from io import StringIO


def workloads():
    rng = random.Random(0)
    return {
        'fast': [1e-6] * 20000,
        'steady': [0.01] * 4000,
        'noisy': [0.01 * rng.lognormvariate(-0.5, 1) for _ in range(4000)],
        'accelerating': [0.04 - 0.039 * i / 4000 for i in range(4000)],
        'decelerating': [0.001 + 0.039 * i / 4000 for i in range(4000)],
        'bursty': [0.2 if i % 25 == 0 else 0.001 for i in range(4000)],
        'blocked': [0.01] * 2000 + [20.0] + [0.01] * 2000,
        'abrupt': [1e-6] * 128 + [1.0] * 64 + [1e-6] * 128,
        'multiphase': [1e-6] * 4096 + [1.0] * 64 + [1e-6] * 4096 + [0.1] * 640,
        'slow-fast': [0.05] * 800 + [1e-6] * 10000 + [0.05] * 800,
    }


class Clock:
    def __init__(self):
        self.now = 0.0
        self.count = 0
        self.calls = []

    def __call__(self):
        self.calls.append((self.count, self.now))
        return self.now


def simulate(ProgIter, costs, options):
    clock = Clock()
    samples = []
    displays = []
    estimates = {name: None for name in ('rolling', 'cumulative', 'ema_2s', 'ema_8s', 'ema_32s')}
    errors = {name: [] for name in estimates}
    biases = {name: [] for name in estimates}
    coverage = dict.fromkeys(estimates, 0)
    suffix = [0.0] * (len(costs) + 1)
    for i in range(len(costs) - 1, -1, -1):
        suffix[i] = suffix[i + 1] + costs[i]
    checkpoints = set(range(1, len(costs), max(1, len(costs) // 100)))
    # Evaluate a small set of evenly spaced count checkpoints, with the rate
    # actually available at that opportunity. Compare against known remaining
    # costs only for scoring. Each estimator gets the same sample trace.
    class Observed(ProgIter):
        def _measure_time(self, *args, **kwargs):
            prev = self._curr_measurement
            super()._measure_time(*args, **kwargs)
            curr = self._curr_measurement
            if curr == prev:
                return
            count, dt = curr.idx - prev.idx, curr.time - prev.time
            samples.append((curr.idx, curr.time))
            if count <= 0 or dt <= 0:
                return
            estimates['rolling'] = self._iters_per_second
            estimates['cumulative'] = (curr.idx - self._start_idx) / (curr.time - self._start_time)
            instant = count / dt
            for tau in (2, 8, 32):
                name = f'ema_{tau}s'
                prior = estimates[name]
                alpha = -math.expm1(-dt / tau)
                estimates[name] = instant if prior is None else prior + alpha * (instant - prior)

        def _render_message(self):
            displays.append((self.n, clock.now))
            # Do not benchmark formatting with a fake clock.

    p = Observed(range(len(costs)), timer=clock, stream=StringIO(),
                 time_thresh=2.0, **options)
    for i in p:
        # At entry to the body, i items have actually finished; the wrapper
        # counts the newly yielded item already. Use i for all predictions.
        if i in checkpoints:
            remaining = len(costs) - i
            actual = suffix[i]
            future_rate = remaining / actual
            for name, rate in estimates.items():
                if rate is not None and rate > 0 and math.isfinite(rate):
                    coverage[name] += 1
                    errors[name].append(abs(remaining / rate - actual))
                    biases[name].append(rate - future_rate)
        clock.now += costs[i]
        clock.count = i + 1
    assert p.n == len(costs) and p.status == 'completed'
    gaps = [b[1] - a[1] for a, b in zip(displays, displays[1:])]
    count_gaps = [b[0] - a[0] for a, b in zip(clock.calls, clock.calls[1:])]
    # For each display interval, determine the first cooperative opportunity
    # at or past its 2 s deadline. Any excess beyond that opportunity is
    # scheduling latency rather than time blocked inside one item.
    opportunities = [0.0]
    for dt in costs:
        opportunities.append(opportunities[-1] + dt)
    import bisect
    overshoots = []
    for a, b in zip(displays, displays[1:]):
        idx = bisect.bisect_left(opportunities, a[1] + 2.0)
        if idx < len(opportunities) and opportunities[idx] <= b[1]:
            overshoots.append(b[1] - opportunities[idx])
    phase_latency = None
    if costs[0] < 0.0001 and max(costs) >= 0.1:
        change = next(i for i, dt in enumerate(costs) if dt >= 0.1)
        phase_start = opportunities[change]
        later = [t for n, t in displays if t > phase_start]
        phase_latency = min(later) - phase_start if later else None
    return {
        'items': len(costs), 'duration_s': clock.now,
        'clock_calls': len(clock.calls), 'statistical_samples': len(samples),
        'displays': len(displays), 'max_clock_item_gap': max(count_gaps, default=0),
        'max_display_gap_s': max(gaps, default=0),
        'max_cooperative_overshoot_s': max(overshoots, default=0),
        'first_slow_phase_display_s': phase_latency,
        'eta': {name: {'checkpoints': len(checkpoints), 'covered': coverage[name],
                       'mae_seconds': statistics.mean(e) if e else None,
                       'mean_rate_bias_items_per_second': statistics.mean(biases[name]) if e else None}
                for name, e in errors.items()},
    }


def run_runtime(ProgIter, cases, items, repeat):
    samples = {name: [] for name in cases}
    order = list(cases)
    rng = random.Random(0)
    with open(os.devnull, 'w') as stream:
        for trial in range(repeat + 1):
            rng.shuffle(order)
            for name in order:
                options = cases[name]
                p = range(items) if options is None else ProgIter(range(items), stream=stream, **options)
                start = time.perf_counter_ns()
                for item in p:
                    pass
                ns = (time.perf_counter_ns() - start) / items
                if trial != 0:
                    samples[name].append(ns)
    medians = {name: statistics.median(s) for name, s in samples.items()}
    return {'items': items, 'repeat': repeat, 'samples_ns_per_item': samples,
            'median_ns_per_item': medians,
            'overhead_ns_per_item': {k: v - medians['bare'] for k, v in medians.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--runtime', action='store_true')
    parser.add_argument('--items', type=int, default=1000000)
    parser.add_argument('--repeat', type=int, default=7)
    args = parser.parse_args()
    if any(k.startswith('PROGITER_') for k in os.environ):
        parser.error('Unset PROGITER_* environment variables for comparable runs')
    if min(args.items, args.repeat) < 1:
        parser.error('items and repeat must be positive')
    sys.path.insert(0, str(args.checkout.resolve()))
    from progiter import ProgIter, __version__
    cases = {'auto': {}, 'homogeneous': {'homogeneous': True},
             'per_item': {'homogeneous': False}}
    if 'max_probe_items' in inspect.signature(ProgIter).parameters:
        for cap in (1, 4, 8, 16, 32, 64, 128):
            cases[f'cap_{cap}'] = {'max_probe_items': cap}
    result = {'python': sys.version, 'platform': platform.platform(), 'progiter': __version__,
              'time_thresh': 2.0, 'cases': cases.copy()}
    if args.runtime:
        cases['bare'] = None
        cases['disabled'] = {'enabled': False}
        result['runtime'] = run_runtime(ProgIter, cases, args.items, args.repeat)
    else:
        result['workloads'] = {name: {case: simulate(ProgIter, costs, opts)
                                     for case, opts in cases.items()}
                               for name, costs in workloads().items()}
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
