"""Repeatable empty-loop baseline; run from the checkout root.

    python dev/benchmarks/archive/bench_overhaul.py --items 1000000 --repeat 7

Optional competitors are included only when installed. Refresh policies are
not equivalent, so these results describe workloads, not a universal ranking.
"""
import argparse
import contextlib
import importlib.metadata
import json
import os
import platform
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from progiter import ProgIter, ProgressManager, __version__  # noqa: E402


def consume(iterable):
    for _ in iterable:
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--items', type=int, default=1000000)
    parser.add_argument('--repeat', type=int, default=7)
    args = parser.parse_args()
    if args.items < 1 or args.repeat < 1:
        parser.error('items and repeat must be positive')
    versions = {'progiter': __version__}
    with open(os.devnull, 'w') as stream:
        managers = {}

        def managed(backend):
            manager = ProgressManager(backend=backend, stream=stream)
            managers[backend] = manager
            return manager.progiter(range(args.items))

        cases = {
            'bare': lambda: range(args.items),
            'disabled': lambda: ProgIter(range(args.items), enabled=False),
            'default': lambda: ProgIter(range(args.items), stream=stream),
            'log': lambda: ProgIter(range(args.items), stream=stream, mode='log'),
            'terminal': lambda: ProgIter(range(args.items), stream=stream, mode='terminal', ncols=80),
            'jsonl': lambda: ProgIter(range(args.items), stream=stream, mode='jsonl'),
            'callback': lambda: ProgIter(range(args.items), stream=stream, event_sink=lambda event: None),
            'homogeneous': lambda: ProgIter(range(args.items), stream=stream,
                                            homogeneous=True),
            'manager.plain': lambda: managed('progiter'),
            'manager.disabled': lambda: managed('none'),
        }
        try:
            from tqdm import tqdm
        except ImportError:
            pass
        else:
            versions['tqdm'] = importlib.metadata.version('tqdm')
            cases['tqdm'] = lambda: tqdm(range(args.items), file=stream)
        try:
            from rich.progress import track
            from rich.console import Console
        except ImportError:
            pass
        else:
            versions['rich'] = importlib.metadata.version('rich')
            console = Console(file=stream, force_terminal=False)
            cases['rich.track'] = lambda: track(range(args.items), console=console)
            # Redirect the entire Rich live session as well as task streams.
            # Before M2 the manager ignores stream; stdout capture keeps the
            # benchmark machine-readable.
            cases['manager.rich'] = lambda: managed('rich')
        samples = {name: [] for name in cases}
        order = list(cases)
        rng = random.Random(0)
        with contextlib.redirect_stdout(stream):
            for name in order:
                consume(cases[name]())
            for _ in range(args.repeat):
                rng.shuffle(order)
                for name in order:
                    start = time.perf_counter_ns()
                    consume(cases[name]())
                    samples[name].append((time.perf_counter_ns() - start) / args.items)
    medians = {name: statistics.median(values) for name, values in samples.items()}
    print(json.dumps({
        'python': sys.version, 'platform': platform.platform(),
        'versions': versions, 'items': args.items, 'repeat': args.repeat,
        'samples_ns_per_item': samples, 'median_ns_per_item': medians,
        'overhead_ns_per_item': {name: value - medians['bare']
                                 for name, value in medians.items()},
    }, indent=2))


if __name__ == '__main__':
    main()
