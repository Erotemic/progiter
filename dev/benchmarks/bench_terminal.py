"""Compare formatting cost and record width-adaptive terminal examples.

Run: python dev/benchmarks/bench_terminal.py --repeat 7 --frames 5000

The benchmark times format_message_parts() on an already sampled task, not
terminal I/O, scheduling, or per-item iteration. Fixed widths avoid measuring
system calls for terminal-size detection. Examples use a deterministic clock.
"""
import argparse
from io import StringIO
import json
from pathlib import Path
import platform
import statistics
import sys
import timeit

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from progiter import ProgIter  # noqa: E402
from progiter._terminal import cell_width  # noqa: E402


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def make(mode, width, *, byte=False):
    clock = Clock()
    total = 1024**3 if byte else 10000
    p = ProgIter(total=total, desc='Transfer' if byte else 'Processing images',
                 unit='byte' if byte else 'image', mode=mode, ncols=width,
                 timer=clock, stream=StringIO(), time_thresh=0)
    p.begin()
    clock.now = 40.0
    p.update(512 * 1024**2 if byte else 4000)
    return p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeat', type=int, default=7)
    parser.add_argument('--frames', type=int, default=5000)
    args = parser.parse_args()
    if args.repeat < 1 or args.frames < 1:
        parser.error('repeat and frames must be positive')
    cases = [('legacy', 80)] + [('terminal', w) for w in [40, 60, 80, 100, 120]]
    rows = []
    for mode, width in cases:
        p = make(mode, width)
        msg = p.format_message_parts()[1]
        samples = [t / args.frames * 1e6 for t in timeit.repeat(
            p.format_message_parts, repeat=args.repeat, number=args.frames)]
        row = {'mode': mode, 'ncols': width, 'sample': msg,
               'estimated_cells': cell_width(msg),
               'samples_us_per_frame': samples,
               'median_us_per_frame': statistics.median(samples)}
        p.close()
        row['final'] = p.format_message_parts()[1]
        rows.append(row)
    p = make('terminal', 100, byte=True)
    byte_sample = p.format_message_parts()[1]
    p.close()
    print(json.dumps({'python': sys.version, 'platform': platform.platform(),
                      'repeat': args.repeat, 'frames': args.frames,
                      'cases': rows, 'byte_example': byte_sample}, indent=2))


if __name__ == '__main__':
    main()
